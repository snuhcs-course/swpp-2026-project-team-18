"""준비 시간·이동 시간 분포 추정. front-spec.md 4.2 의 3~4단계.

## 확신도를 말할 수 있는 조건

이 파일의 가장 중요한 결정이다. **변동성을 모르면 확률을 말하지 않는다.**

| 성분 | 변동성의 출처 | 없을 때 |
| --- | --- | --- |
| 준비 | 사용자가 신고한 블록 범위(min~max) + 블록 관측 | sd=0 (점추정) |
| 이동 | `RouteCorrection` (관측된 예측 대비 실제) | sd=0 (점추정) |

`sd=0` 이면 τ 를 올려도 값이 변하지 않는다. 그게 정직한 동작이다.

~~확률은 두 성분 모두 변동성이 있을 때만 계산한다.~~ (11-20 바뀜) **한쪽이라도
변동성을 알면 확률을 낸다.** 준비만 변동성이 있으면 이동의 불확실성을 0 으로
치므로 확신도를 조금 과대 보고한다. 대신 홈 · 알람 상세 · 시트 · 휠이 모두 같은
숫자를 보인다(BE-H3c). 과대 보고는 `confidence_basis`(`travel_variance_unknown`
등)로 남고, 그 차이로 생기는 지각은 버퍼 학습이 본다. 식은 `on_time.py` 에 있다.

## 블록 범위를 분포로 바꾸는 규칙

사용자가 "샤워 12~18분" 이라고 답하면 그것은 **사용자가 신고한 변동성**이다.
없는 값을 만들어내는 것이 아니다. 범위를 약 95% 구간으로 보고

    mean = (min + max) / 2
    sd   = (max - min) / 4

로 둔다. 정규분포의 ±2σ 가 95% 를 덮으므로 범위 폭이 4σ 다. 관측이 쌓이면
`blend` 가 실측 쪽으로 끌어당긴다.

범위가 한 점이면(min == max) sd=0 이다. 사용자가 "정확히 10분" 이라고
말한 것이므로 변동성을 붙이지 않는다.

## 임계경로

병렬 블록은 합이 아니라 max 로 들어간다. 세탁기를 돌리며 샤워하면 총
시간은 둘 중 긴 쪽이다. 선행 블록이 있는 병렬 블록은 그 시점부터 시작하므로
`선행까지의 누적 + 자기 소요` 가 끝나는 시각이다.

    총 준비 = max( 직렬 블록의 합,  각 병렬 블록의 완료 시점 )
"""

from __future__ import annotations

import logging
import random
import statistics
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property

from django.db.models import QuerySet
from django.utils import timezone as dj_tz

from apps.routines.models import RoutineBlock, event_day

from . import distributions as dist
from .prep_observations import within_expected

logger = logging.getLogger(__name__)

# 사용자가 신고한 범위를 몇 σ 로 볼지. 4 는 범위를 95% 구간으로 보는 것이다.
RANGE_TO_SD_DIVISOR = 4.0

# 블록 관측이 이만큼 쌓이면 개인 실측이 신고 범위를 대체하기 시작한다.
# back-spec 6.1 S2 의 k.
BLOCK_SHRINKAGE_K = 5

# GPS 출발 기준 준비 시간이 이만큼 모이면 블록·온보딩 값과 50:50 이 된다.
# 블록의 k(5)보다 작다 — 사람이 누른 기록보다 GPS 출발을 더 믿는다
# (`prep_observations` 의 신뢰 순서).
GPS_PREP_SHRINKAGE_K = 3

# 몬테카를로 시드. 같은 입력이 같은 알람을 내도록 고정한다. 알람 시각이
# 재계산마다 1~2분씩 흔들리면 사용자가 신뢰를 잃는다.
MONTE_CARLO_SEED = 20260915

# 이동 보정 표본이 이만큼 모이면 경로 전용 값을 주로 믿는다.
ROUTE_SHRINKAGE_K = 5

# 준비 시간이 **해당되지 않는** 일정의 `prep_source`.
#
# 0분과 다르다. 0분은 "준비를 순식간에 한다" 로 읽히고, 이 값은 "준비 단계가
# 없다" 는 뜻이다. 화면이 준비 항목을 그리지 않는 근거로 쓴다.
#
# 이름과 달리 집에서 출발해도 사용자가 준비를 뺀 일정(`Event.include_prep` false)도
# 이 값이다. 앱이 이 값 하나로 준비 항목을 숨기므로 값을 나누지 않는다.
PREP_SOURCE_NOT_FROM_HOME = "not_from_home"

# 준비 단계가 없고 이동에도 변동성이 없을 때의 `confidence_basis`.
#
# `travel_variance_unknown` 을 재사용할 수 없다 — 그 값의 화면 문구는 "준비
# 시간은 분포가 있지만" 으로 시작하는데, 여기서는 준비 시간이 아예 없다.
BASIS_TRAVEL_ONLY = "travel_only"


@dataclass
class PrepEstimate:
    """준비 시간 추정 결과."""

    distribution: dist.Distribution
    # 계산에 쓴 블록 수. 0 이면 온보딩 값으로 떨어진 것이다.
    block_count: int = 0
    # 변동성의 근거. 화면이 "실측" / "신고값" / "고정값" 을 구분해 표시한다.
    source: str = "fixed"
    # 블록별 내역. 근거 카드와 "무엇을 버릴까" 판단에 쓴다.
    breakdown: list[dict] = field(default_factory=list)

    @property
    def has_variance(self) -> bool:
        return self.distribution.quantile(0.99) > self.distribution.quantile(0.5) + 1e-9


@dataclass
class TravelEstimate:
    """이동 시간 추정 결과."""

    distribution: dist.Distribution
    # 카카오가 준 원래 점추정치(분). 보정 전 값이다.
    raw_minutes: float = 0.0
    # 경로(또는 전역) 보정 계수. 시간대·걷는 속도는 따로 곱한다(아래 둘).
    factor: float = 1.0
    source: str = "kakao"
    sample_count: int = 0
    # 계획한 출발 시각의 시간대 계수. 기록이 없으면 1.0 이다.
    time_factor: float = 1.0
    # 사용자의 걷는 속도 계수와, 그 계수를 곱한 걷는 분(원값 기준).
    walk_factor: float = 1.0
    walk_minutes: float = 0.0

    @property
    def has_variance(self) -> bool:
        return self.distribution.quantile(0.99) > self.distribution.quantile(0.5) + 1e-9


# ---------------------------------------------------------------------------
# 준비 시간
# ---------------------------------------------------------------------------


def block_distribution(
    block: RoutineBlock,
    observation_mean: float | None = None,
    observation_sd: float | None = None,
    observation_count: int = 0,
) -> dist.Distribution:
    """블록 하나의 소요 시간 분포.

    신고 범위를 사전값으로 두고, 관측이 있으면 shrinkage 로 섞는다.
    관측 5회에서 개인:신고 = 50:50 이 된다(back-spec 6.1 S2).
    """
    lo = float(block.default_min_minutes)
    hi = float(block.default_max_minutes)
    if hi < lo:
        # DB 제약이 막지만 방어한다. 뒤집힌 범위로 음수 sd 를 만들면
        # Normal 이 예외를 던져 알람 계산 전체가 실패한다.
        logger.warning("블록 %s 의 범위가 뒤집혔다: %s~%s", block.pk, lo, hi)
        lo, hi = hi, lo

    declared = dist.Normal(
        mean_min=(lo + hi) / 2.0,
        sd_min=(hi - lo) / RANGE_TO_SD_DIVISOR,
    )

    if observation_count <= 0 or observation_mean is None:
        return declared

    # 관측 표준편차가 없거나 표본이 1건이면 신고 범위의 폭을 쓴다.
    # 표본 1건으로 sd 를 계산하면 0 이 나오고, 그러면 "한 번 재봤으니
    # 변동성이 없다" 는 잘못된 결론이 된다.
    obs_sd = observation_sd if (observation_sd and observation_count >= 2) else declared.sd_min
    observed = dist.Normal(mean_min=float(observation_mean), sd_min=float(obs_sd))
    return dist.blend(observed, declared, observation_count, k=BLOCK_SHRINKAGE_K)


def _selected_blocks(event, blocks: QuerySet[RoutineBlock] | None = None) -> list[RoutineBlock]:
    """이 일정에 포함되는 블록 목록.

    `EventBlockSelection` 에 행이 있으면 그 값을, 없으면 `included_by_default` 와 블록의 요일
    (`RoutineBlock.included_on`, 12-01)을 따른다.
    """
    if blocks is None:
        blocks = RoutineBlock.objects.filter(user_id=event.user_id).order_by("order", "id")
    blocks = list(blocks)
    if not blocks:
        return []

    overrides = {
        sel.block_id: sel.checked for sel in event.block_selections.all()
    }
    day = event_day(event)
    return [b for b in blocks if overrides.get(b.pk, b.included_on(day))]


def _parallel_finish(
    block: RoutineBlock,
    own: dist.Distribution,
    serial_prefix: dict[int, dist.Distribution],
    rng: random.Random,
) -> dist.Distribution:
    """병렬 블록의 완료 시점 분포.

    선행 블록이 **직렬 사슬 안에 있으면** 그 시점 뒤에 시작한다. 그렇지
    않으면(선행이 없거나, 선행도 병렬이거나, 이 일정에서 제외됐으면) 아침
    시작과 동시에 시작한다고 본다.

    병렬→병렬 사슬은 따라가지 않는다. 편집기에서 만들 수 없는 조합이고,
    만들어져도 이 근사는 완료 시점을 **과소평가하지 않는다** — 직렬 누적이
    시작 시점의 하한이므로 알람이 늦어지는 방향으로 틀리지 않는다.
    """
    pre_id = block.precondition_id
    if pre_id is not None and pre_id in serial_prefix:
        return dist.convolve(serial_prefix[pre_id], own, rng=rng)
    return own


def estimate_prep(
    event,
    profile,
    fallback_minutes: int,
    observations: dict[int, tuple[float, float, int]] | None = None,
    gps_samples: list[float] | None = None,
    *,
    blocks: list[RoutineBlock] | None = None,
) -> PrepEstimate:
    """준비 시간 분포를 만든다.

    `observations` 는 `{block_id: (평균, 표준편차, 표본수)}` 다. 호출부가
    한 번에 조회해 넘긴다 — 블록마다 쿼리를 날리면 N+1 이 된다.

    `gps_samples` 는 GPS 출발 기준 실제 준비 시간(분) 목록이다
    (`prep_observations.gps_prep_samples`). 있으면 블록·온보딩 추정을 사전값으로
    두고 그쪽으로 끌어당긴다.

    `blocks` 는 이 일정에 **이미 고른** 블록 목록이다. 비우면 DB 에서 고른다(`_selected_blocks`).
    알람 기준선 평가(`prediction.baseline_eval`)가 DB 없이 같은 추정기를 부를 때 넘긴다.

    어느 출처로 만들지는 [PREP_SOURCES] 의 순서(GPS → 블록 기록 → 신고 범위 → 온보딩 →
    고정값)로 정한다. 출처마다의 규칙은 아래 `PrepSource` 클래스들에 있다.
    (Partly AI-generated (Claude))
    """
    inputs = PrepInputs(
        event=event,
        profile=profile,
        fallback_minutes=fallback_minutes,
        observations=observations or {},
        gps_samples=gps_samples or [],
        given_blocks=blocks,
    )
    return _first_estimate(PREP_SOURCES, inputs)


def _spread(d: dist.Distribution) -> float:
    """분포의 대략적인 표준편차. 16~84% 분위 폭의 절반이다.

    블렌드·컨볼루션 결과는 정규분포가 아니라서 `sd_min` 이 없다.
    """
    return max(0.0, (d.quantile(0.8413) - d.quantile(0.1587)) / 2.0)


def _blend_gps_samples(prior: PrepEstimate, samples: list[float]) -> PrepEstimate:
    """GPS 출발 기준 실제 준비 시간으로 사전 추정을 갱신한다. `samples` 는 이미 거른 표본(1건 이상)이다.

    섞는 방식은 블록 관측과 같은 shrinkage 다(`dist.blend`). k 만 작다.

    표본이 1건이면 표준편차를 만들 수 없다. 그때는 사전 추정의 폭을 쓴다 — 한
    번 재봤다고 "변동성이 없다" 고 하면 안 된다. 2건 이상이면 실제 흩어짐을 쓴다.
    온보딩 값 하나뿐이라 변동성이 없던 사용자도 이렇게 변동성이 생긴다.

    블록 내역은 총시간 비율로 늘이거나 줄인다. 블록 기록은 "어디에 시간을
    썼나" 의 비율로만 남고, 총량은 GPS 쪽을 따른다.
    """
    n = len(samples)
    mean = statistics.fmean(samples)
    sd = statistics.stdev(samples) if n >= 2 else _spread(prior.distribution)
    observed = dist.Normal(mean_min=mean, sd_min=sd)
    blended = dist.blend(observed, prior.distribution, n, k=GPS_PREP_SHRINKAGE_K)

    prior_mean = prior.distribution.mean
    scale = blended.mean / prior_mean if prior_mean > 0 else 1.0
    breakdown = [
        {**row, "minutes": round(row["minutes"] * scale, 1)} for row in prior.breakdown
    ]
    return PrepEstimate(
        distribution=blended,
        block_count=prior.block_count,
        # 앱·리포트가 아는 값을 쓴다. 새 값을 만들면 구버전 앱이 "기본값" 으로 읽는다.
        source="observed",
        breakdown=breakdown,
    )


def _combine_blocks(
    blocks: list[RoutineBlock], observations: dict[int, tuple[float, float, int]]
) -> PrepEstimate:
    """블록 분포(신고 범위 + 블록 기록)를 임계경로로 합친다. 모듈 설명의 "임계경로" 참고."""
    rng = random.Random(MONTE_CARLO_SEED)

    dists: dict[int, dist.Distribution] = {}
    breakdown: list[dict] = []
    has_observed = False
    for b in blocks:
        mean, sd, n = observations.get(b.pk, (None, None, 0))
        if n > 0:
            has_observed = True
        d = block_distribution(b, mean, sd, n)
        dists[b.pk] = d
        breakdown.append(
            {
                "block_id": b.pk,
                "name": b.name,
                "minutes": round(d.mean, 1),
                "declared_min": b.default_min_minutes,
                "declared_max": b.default_max_minutes,
                "parallelizable": b.parallelizable,
                "drop_cost": b.drop_cost,
                "observation_count": n,
                "source": "observed" if n > 0 else "declared",
            }
        )

    serial = [b for b in blocks if not b.parallelizable]
    parallel = [b for b in blocks if b.parallelizable]

    # 직렬 누적. serial_prefix[block_id] = 이 블록까지 끝난 시점의 분포.
    serial_total: dist.Distribution = dist.Normal(0.0, 0.0)
    serial_prefix: dict[int, dist.Distribution] = {}
    for b in serial:
        serial_total = dist.convolve(serial_total, dists[b.pk], rng=rng)
        serial_prefix[b.pk] = serial_total

    total = serial_total
    for b in parallel:
        finish = _parallel_finish(b, dists[b.pk], serial_prefix, rng)
        total = dist.max_of(total, finish, rng=rng)

    # 블록 범위가 전부 한 점이면 sd=0 이다. 그건 사용자가 변동성이 없다고
    # 말한 것이므로 그대로 둔다.
    declared_variance = any(
        b.default_max_minutes > b.default_min_minutes for b in blocks
    )
    if has_observed:
        source = "observed"
    elif declared_variance:
        source = "declared_range"
    else:
        source = "declared_point"

    return PrepEstimate(
        distribution=total,
        block_count=len(blocks),
        source=source,
        breakdown=breakdown,
    )


# ---------------------------------------------------------------------------
# 준비 시간 출처 (Strategy). docs/iter5/server-refactoring.md
# ---------------------------------------------------------------------------
#
# 출처 하나가 클래스 하나다. 모두 `estimate(inputs)` 하나만 가지며, 그 출처로 만들 재료가
# 없으면 None 을 돌려 다음 출처로 넘긴다. 믿는 순서는 [PREP_SOURCES] 의 순서가 정한다.


@dataclass
class PrepInputs:
    """준비 시간 추정 한 번의 재료. 출처들이 함께 읽는다. `estimate_prep` 이 만든다.

    블록 목록·블록 조합·사전값은 한 번만 만들고 기억한다. GPS 출처가 사전값을 쓰고,
    거기서 답하지 않으면 다음 출처가 같은 값을 다시 고르기 때문이다.
    """

    event: object
    profile: object
    fallback_minutes: int
    # `{block_id: (평균, 표준편차, 표본수)}`. 없으면 빈 dict.
    observations: dict[int, tuple[float, float, int]]
    # GPS 출발 기준 준비 시간(분), 최근 것부터. 거르기 전 값이다.
    gps_samples: list[float]
    # 호출자가 이미 고른 블록. None 이면 DB 에서 고른다(`_selected_blocks`).
    given_blocks: list[RoutineBlock] | None = None
    _combined: dict[bool, PrepEstimate] = field(default_factory=dict, repr=False)

    @cached_property
    def blocks(self) -> list[RoutineBlock]:
        if self.given_blocks is not None:
            return list(self.given_blocks)
        return _selected_blocks(self.event)

    def combined(self, *, with_records: bool) -> PrepEstimate:
        """블록 조합. `with_records` 가 거짓이면 블록 기록 없이 신고 범위만 쓴다."""
        if with_records not in self._combined:
            self._combined[with_records] = _combine_blocks(
                self.blocks, self.observations if with_records else {}
            )
        return self._combined[with_records]

    @cached_property
    def prior(self) -> PrepEstimate:
        """GPS 를 섞기 전의 추정. GPS 출처의 사전값이다."""
        return _first_estimate(PRIOR_SOURCES, self)

    @cached_property
    def declared(self) -> PrepEstimate:
        """사용자가 **정한** 값(블록 신고 범위·온보딩)만으로 만든 추정. GPS 아침을 거르는 기준이다."""
        if self.prior.source != "observed":
            return self.prior
        return _first_estimate(DECLARED_SOURCES, self)


class PrepSource:
    """준비 시간 출처 하나(Strategy). 재료가 없으면 None 을 돌려 다음 출처로 넘긴다."""

    name = ""

    def estimate(self, inputs: PrepInputs) -> PrepEstimate | None:
        raise NotImplementedError


class GpsPrepSource(PrepSource):
    """GPS 출발 기준 실제 준비 시간. 나머지 출처로 만든 사전값(`inputs.prior`)을 실측 쪽으로 끌어당긴다."""

    name = "gps"

    def estimate(self, inputs: PrepInputs) -> PrepEstimate | None:
        if not inputs.gps_samples:
            return None
        # 정한 준비 시간에서 크게 벗어난 아침은 뺀다. 기준은 사용자가 **정한** 값(블록 신고 범위·
        # 온보딩)이다. 블록 기록을 섞은 값을 기준으로 쓰면 잘못 누른 기록이 기준까지 끌어올려 걸러야
        # 할 아침이 통과한다(사용자 10-29 "55분 세팅한 거에서 지나치게 벗어난 건 학습에서 제외").
        # GPS 를 섞은 값도 기준이 아니다 — 걸러진 표본이 다시 기준을 움직인다.
        samples = within_expected(inputs.gps_samples, inputs.declared.distribution.mean)
        if not samples:
            return None
        return _blend_gps_samples(inputs.prior, samples)


class BlockRecordSource(PrepSource):
    """고른 블록 중 하나라도 블록 기록(아침에 누른 기록)이 있으면, 신고 범위에 기록을 섞는다."""

    name = "block_records"

    def estimate(self, inputs: PrepInputs) -> PrepEstimate | None:
        if not any(
            inputs.observations.get(b.pk, (None, None, 0))[2] > 0 for b in inputs.blocks
        ):
            return None
        return inputs.combined(with_records=True)


class DeclaredRangeSource(PrepSource):
    """블록이 있으면 블록마다 신고 범위(min~max)를 분포로 본다(`block_distribution`)."""

    name = "declared_range"

    def estimate(self, inputs: PrepInputs) -> PrepEstimate | None:
        if not inputs.blocks:
            return None
        return inputs.combined(with_records=False)


class OnboardingSource(PrepSource):
    """온보딩에서 답한 준비 시간 하나. 값 하나라 sd=0 이다 — τ 를 올려도 준비 시간이 변하지 않는다."""

    name = "onboarding"

    def estimate(self, inputs: PrepInputs) -> PrepEstimate | None:
        minutes = inputs.profile.onboarding_prep_min
        if not minutes:
            return None
        return PrepEstimate(
            distribution=dist.Normal(float(minutes), 0.0), block_count=0, source="onboarding",
            breakdown=[],
        )


class FixedDefaultSource(PrepSource):
    """아무 재료도 없을 때의 고정값(`fallback_minutes`). 늘 답한다."""

    name = "fixed"

    def estimate(self, inputs: PrepInputs) -> PrepEstimate | None:
        return PrepEstimate(
            distribution=dist.Normal(float(inputs.fallback_minutes), 0.0), block_count=0,
            source="fixed", breakdown=[],
        )


# 믿는 순서. 앞의 출처가 답하면 뒤는 보지 않는다. 온보딩은 신고 범위 뒤라 블록이 없을 때만 쓰인다.
PRIOR_SOURCES: tuple[PrepSource, ...] = (
    BlockRecordSource(), DeclaredRangeSource(), OnboardingSource(), FixedDefaultSource(),
)
PREP_SOURCES: tuple[PrepSource, ...] = (GpsPrepSource(), *PRIOR_SOURCES)
# GPS 아침을 거르는 기준(`PrepInputs.declared`). 사용자가 정한 값만 본다.
DECLARED_SOURCES: tuple[PrepSource, ...] = PRIOR_SOURCES[1:]


def _first_estimate(sources: tuple[PrepSource, ...], inputs: PrepInputs) -> PrepEstimate:
    """순서대로 물어 처음 답한 출처의 추정. 마지막 출처(`FixedDefaultSource`)가 늘 답한다."""
    for source in sources:
        estimate = source.estimate(inputs)
        if estimate is not None:
            return estimate
    raise AssertionError("준비 시간 출처가 하나도 답하지 않았다")


# ---------------------------------------------------------------------------
# 이동 시간
# ---------------------------------------------------------------------------


def route_signature(route_key: str) -> str:
    """경로 key 에서 보정 조회용 시그니처를 만든다.

    `route_key` 는 `transit:2호선>5513` 처럼 수단과 노선을 담는다. 시간
    버킷은 들어 있지 않으므로 그대로 쓴다.
    """
    return (route_key or "").strip()[:120]


def _local(when: datetime | None) -> datetime | None:
    if when is not None and dj_tz.is_aware(when):
        return dj_tz.localtime(when)
    return when


def _weekday_type(when: datetime | None) -> str:
    from apps.routing.models import RouteCorrection

    return (
        RouteCorrection.WeekdayType.WEEKEND
        if when and when.weekday() >= 5
        else RouteCorrection.WeekdayType.WEEKDAY
    )


def _lookup_correction(signature: str, mode: str, when: datetime | None):
    """시간대를 나누지 않은 보정을 (경로별, 전역) 쌍으로 돌려준다. 구체적인 것부터 찾는다."""
    from apps.routing.models import GLOBAL_SIGNATURE, RouteCorrection

    weekday = _weekday_type(_local(when))

    def pick(sig: str):
        qs = RouteCorrection.objects.filter(route_signature=sig, hour_bucket=-1)
        # 수단·요일이 맞는 것 → 수단만 맞는 것 → 아무거나. 시간대는 따로 곱한다(`_time_factor`).
        for flt in (
            {"mode": mode, "weekday_type": weekday},
            {"mode": mode, "weekday_type": RouteCorrection.WeekdayType.ANY},
            {"weekday_type": RouteCorrection.WeekdayType.ANY},
        ):
            found = qs.filter(**flt).first()
            if found is not None:
                return found
        return None

    specific = pick(signature) if signature else None
    global_ = pick(GLOBAL_SIGNATURE)
    return specific, global_


def _time_factor(kind: str, when: datetime | None) -> tuple[float, int]:
    """계획한 출발 시각의 시간대 계수와 그 표본 수. 기록이 없으면 (1.0, 0).

    전역·이동 종류별 행(`mode` = walk·transit 등 종류, `hour_bucket` = 구간 시작 시)이다. 1.0 에서 시작해 표본 수만큼 기록
    쪽으로 옮긴다(`RouteCorrection.time_factor`).
    """
    from apps.routing.models import GLOBAL_SIGNATURE, RouteCorrection, time_bucket

    when = _local(when)
    if when is None or not kind:
        return 1.0, 0
    row = RouteCorrection.objects.filter(
        route_signature=GLOBAL_SIGNATURE,
        mode=kind,
        hour_bucket=time_bucket(when.hour),
        weekday_type=_weekday_type(when),
    ).first()
    if row is None:
        return 1.0, 0
    return row.time_factor, row.sample_count


def walk_adjusted_minutes(raw: float, walk_minutes: float, walk_factor: float) -> float:
    """걷는 속도를 반영한 예측(분). 걷는 분에만 계수를 곱한다.

    도보 경로는 `walk_minutes == raw` 라 원값 전체에 곱하는 것과 같다. 학습
    (`prediction.learning`)도 같은 식으로 예측을 고친 뒤 비율을 내므로 걷는 속도가 경로
    보정에 두 번 들어가지 않는다.
    """
    walk = min(max(float(walk_minutes or 0.0), 0.0), float(raw))
    return float(raw) + walk * (walk_factor - 1.0)


def estimate_travel(
    minutes: float,
    route_key: str,
    mode: str,
    depart_at: datetime | None,
    *,
    walk_minutes: float = 0.0,
    walk_factor: float = 1.0,
    corrections: tuple | None = None,
    time_factor_value: float | None = None,
) -> TravelEstimate:
    """이동 시간 분포를 만든다.

    카카오 점추정치에 세 가지를 곱한다.

        예측 = (원값 + 걷는 분 × (걷는 속도 − 1)) × 시간대 계수 × 경로 보정

    걷는 속도와 시간대 계수는 기록이 없으면 1.0 이다. 경로 보정이 아예 없으면 sd=0 으로
    두어 τ 가 이동 시간을 움직이지 않게 한다 — 변동성을 모르는데 움직이면 거짓이다.

    `depart_at` 은 계획한 출발 시각이다. 시간대 계수와 요일을 고르는 데 쓴다.

    `corrections`(`(경로 보정, 전역 보정)`, 없으면 None)와 `time_factor_value`(1.0 에서 옮긴 시간대
    계수)를 넘기면 `RouteCorrection` 을 읽지 않고 그 값을 쓴다. 알람 기준선 평가
    (`prediction.baseline_eval`)가 그날까지의 기록으로 학습한 값을 DB 없이 넣는 자리다. 비우면
    지금처럼 DB 에서 찾는다. (Partly AI-generated (Claude))
    """
    from apps.routing.models import MAX_FACTOR, MIN_FACTOR, travel_kind

    raw = float(minutes)
    walk = min(max(float(walk_minutes or 0.0), 0.0), raw)
    predicted = walk_adjusted_minutes(raw, walk, walk_factor)
    signature = route_signature(route_key)
    if corrections is None:
        specific, global_ = _lookup_correction(signature, mode or "", depart_at)
    else:
        specific, global_ = corrections

    if specific is None and global_ is None:
        return TravelEstimate(
            distribution=dist.Normal(predicted, 0.0),
            raw_minutes=raw,
            factor=1.0,
            source="kakao",
            sample_count=0,
            walk_factor=walk_factor,
            walk_minutes=walk,
        )

    # 경로 전용이 있으면 전역과 shrinkage 로 섞는다. 표본 3건짜리 경로 값을
    # 그대로 믿으면 우연히 막혔던 하루가 알람을 크게 앞당긴다.
    if specific is not None and global_ is not None:
        n = specific.sample_count
        w = n / (n + ROUTE_SHRINKAGE_K)
        factor = w * specific.factor + (1 - w) * global_.factor
        # 표준편차는 분산으로 섞는다.
        var = w * specific.sd_minutes**2 + (1 - w) * global_.sd_minutes**2
        sd = var**0.5
        count = n + global_.sample_count
        source = "observed_route"
    elif specific is not None:
        factor, sd, count = specific.factor, specific.sd_minutes, specific.sample_count
        source = "observed_route"
    else:
        factor, sd, count = global_.factor, global_.sd_minutes, global_.sample_count
        source = "observed_global"

    if time_factor_value is None:
        time_factor, _time_n = _time_factor(travel_kind(route_key, mode or ""), depart_at)
    else:
        time_factor = time_factor_value
    # 곱한 결과가 학습 범위를 넘지 않게 한다. 범위 밖은 데이터 오류로 보는 기준이다.
    total = min(max(factor * time_factor, MIN_FACTOR), MAX_FACTOR)

    return TravelEstimate(
        distribution=dist.Normal(predicted * total, sd),
        raw_minutes=raw,
        factor=factor,
        source=source,
        sample_count=count,
        time_factor=time_factor,
        walk_factor=walk_factor,
        walk_minutes=walk,
    )


# ---------------------------------------------------------------------------
# 합성
# ---------------------------------------------------------------------------


@dataclass
class AlarmMath:
    """알람 계산 결과. 분 단위 값과 확률을 담는다."""

    prep_minutes: int
    travel_minutes: int
    buffer_minutes: int
    total_minutes: int
    tau_used: float
    # 정수 퍼센트(1~99, `on_time.whole`). 한쪽이라도 변동성이 있으면 채운다(`on_time.can_tell`).
    on_time_probability: int | None
    prep_source: str
    travel_source: str
    confidence_basis: str
    prep_breakdown: list[dict]
    # 소수 한 자리 퍼센트(0.1~99.9, `on_time.precise_of`). `on_time_probability` 와 같은 값이다.
    on_time_probability_precise: float | None = None


def total_distribution(prep: PrepEstimate | None, travel: TravelEstimate) -> dist.Distribution:
    """Same deterministic convolution for alarm calculation and model previews."""
    return (
        travel.distribution
        if prep is None
        else dist.convolve(
            prep.distribution, travel.distribution,
            rng=random.Random(MONTE_CARLO_SEED),
        )
    )


def compute_alarm_math(
    prep: PrepEstimate | None,
    travel: TravelEstimate,
    buffer_minutes: int,
    tau: float,
) -> AlarmMath:
    """준비·이동 분포를 합성해 알람에 필요한 분 수와 확률을 낸다.

    합성한 분포의 τ 분위수를 쓴다. **준비의 τ 분위수와 이동의 τ 분위수를
    따로 구해 더하면 안 된다** — 그러면 둘이 동시에 최악인 경우를 가정하게
    되어 실제보다 훨씬 이른 알람이 나온다. 예를 들어 τ=0.9 두 개를 더하면
    결합 확신도는 0.9 가 아니라 0.99 에 가깝다.

    확률은 `P(준비 + 이동 <= 확보한 시간)` 이다. 확보한 시간은
    τ 분위수 + 버퍼이므로 확률은 τ 보다 크다 — 버퍼가 확신도를 더 사준다.

    ## `prep=None` — 준비 단계가 없는 일정

    집에서 출발하지 않는 일정은 준비 시간이 **해당되지 않는다**(`Event.origin_*`
    가 있는 경우). 그때는 준비를 0 으로 만들어 넘기지 말고 아예 빼야 한다.

    `PrepEstimate(distribution=Normal(0, 0))` 을 넘기면 세 가지가 조용히 깨진다.

    1. `has_variance` 가 False 가 되어 `on_time_probability` 가 **항상** None 이
       된다. 이동에 변동성이 있어도 확률을 못 낸다
    2. `confidence_basis` 가 `prep_variance_unknown` 이 된다. "준비 변동성을
       모른다" 가 아니라 "준비 단계가 없다" 인데 화면은 전자로 설명한다
    3. `prep_source`·`prep_breakdown` 이 그대로 남아, 화면이 "샤워 14분" 을
       보여주면서 준비 시간은 0분이 된다

    빼고 나면 총 소요가 이동뿐이므로 **이동 변동성만으로 확률을 낼 수 있다.**
    지금까지는 준비 분산이 없으면 확률을 못 냈으니 이쪽이 오히려 낫다.
    """
    total_dist = total_distribution(prep, travel)

    from . import on_time

    q = total_dist.quantile(tau)

    # 준비가 없으면 이동 변동성만 본다. 없는 성분의 변동성을 따지지 않는다.
    enough_variance = travel.has_variance and (prep is None or prep.has_variance)
    # Partly AI-generated (Claude) — BE-P100/H3c. 확률은 실제 알람 시각(분 단위로 반올림한 τ 분위수
    # + 버퍼) 기준이고, 한쪽 변동성만 알아도 낸다. 휠 표 · 직접 정한 시각과 같은 식이다(`on_time`).
    if on_time.can_tell(prep, travel):
        precise = on_time.precise_of(total_dist, int(round(q)) + buffer_minutes)
    else:
        precise = None
    probability = on_time.whole(precise)
    if enough_variance:
        basis = "observed"
    else:
        if prep is None:
            basis = BASIS_TRAVEL_ONLY
        elif not prep.has_variance and not travel.has_variance:
            basis = "point_estimate"
        elif not travel.has_variance:
            basis = "travel_variance_unknown"
        else:
            basis = "prep_variance_unknown"

    # 분 단위로 쪼개 표시한다. 합성 분위수를 준비·이동 비율로 나눈다 —
    # 합성 후의 τ 분위수는 각 성분의 τ 분위수 합이 아니므로, 내역은 비율로
    # 안분해야 합계가 맞는다.
    if prep is None:
        prep_min = 0
    else:
        prep_mean = prep.distribution.mean
        travel_mean = travel.distribution.mean
        denom = prep_mean + travel_mean
        prep_part = q * (prep_mean / denom) if denom > 0 else q / 2
        prep_min = int(round(prep_part))

    # 반올림 오차를 이동 쪽에 흡수시켜 합계가 정확히 맞게 한다.
    total_min = int(round(q)) + buffer_minutes
    travel_min = max(0, total_min - buffer_minutes - prep_min)

    return AlarmMath(
        prep_minutes=prep_min,
        travel_minutes=travel_min,
        buffer_minutes=buffer_minutes,
        total_minutes=total_min,
        tau_used=tau,
        on_time_probability=probability,
        on_time_probability_precise=precise,
        prep_source=PREP_SOURCE_NOT_FROM_HOME if prep is None else prep.source,
        travel_source=travel.source,
        confidence_basis=basis,
        prep_breakdown=[] if prep is None else prep.breakdown,
    )
