"""알람 계산.

    알람 시각 = 일정 시작 − 안전 버퍼 − (준비 + 이동)의 τ 분위수

## 1단계에서 2단계로

전에는 점추정치를 그대로 뺐다.

    알람 = 시작 − 10분 − 이동(카카오) − 준비(온보딩 값)

지금은 준비·이동을 **분포**로 만들고 합성한 뒤 τ 분위수를 쓴다. τ 는
사용자가 고르는 확신도다(0.5~0.999). 태그가 기본값을 주고 일정별로
덮을 수 있다.

**합성 후에 분위수를 구한다.** 준비의 90% 분위수와 이동의 90% 분위수를
따로 구해 더하면 둘이 동시에 나쁜 경우를 가정하게 되어 결합 확신도가
99% 가 된다. 그만큼 알람이 이르고 사용자는 잠을 잃는다.

## 관측이 없으면 1단계와 똑같이 동작한다

분산의 출처가 없으면 `sd=0` 이 되어 τ 분위수가 평균과 같아진다. 즉

    블록 없음 + 경로 보정 없음  →  전과 동일한 알람, 확률은 null

이게 의도다. 변동성을 모르는데 τ 를 반영하면 없는 근거로 사용자의 잠을
빼앗는다. 분산은 사용자가 신고한 블록 범위나 관측된 경로 보정에서만 나온다.
근거는 `estimators.py` 상단에 정리했다.

| 항목 | 출처 | 변동성 |
| --- | --- | --- |
| 이동 시간 | 카카오 경로 API 실측 조회 | `RouteCorrection` 이 있을 때만 |
| 준비 시간 | 루틴 블록 범위 + 블록 관측 | 블록이 있을 때만 |
| 안전 버퍼 | 고정 5분(`buffers.DEFAULT_MINUTES`) | 없음(확정값) |
| 정시 도착 확률 | 위 둘 모두 변동성이 있을 때 | — |
"""

from __future__ import annotations

import logging
import math
from datetime import timedelta

from django.db import transaction
from django.db.models import Avg, Count, StdDev

from apps.events.models import Event
# `clients` 는 경로 조회(`alarm_chain.LookupRoute`)가 쓴다. 테스트가 `services.clients` 를 바꿔 끼운다.
from apps.routing import alternatives, clients  # noqa: F401
from apps.routing.models import BICYCLE, CAR, WALK, travel_kind, walk_factor_for

from . import alarm_control, buffers, estimators, history, prep_observations
from .models import AlarmPlan, PlanRevision

logger = logging.getLogger(__name__)

# 문 앞에서 실제 출발까지의 여유. back-spec 4.5 door_buffer_minutes.
# 조정 기록이 없는 사용자의 값이다. 지각 이력으로 사용자마다 바뀐다(`buffers`).
DEFAULT_BUFFER_MINUTES = buffers.DEFAULT_MINUTES

# 프로필에 준비시간이 없을 때 쓰는 값. 온보딩(S1)에서 사용자가 답하면 대체된다.
FALLBACK_PREP_MINUTES = 30


def _block_observation_stats(user_id: int) -> dict[int, tuple[float, float, int]]:
    """블록별 관측 통계를 한 번에 가져온다.

    `{block_id: (평균, 표준편차, 표본수)}`. 블록마다 쿼리를 날리면 N+1 이다.

    SQLite 에는 `STDDEV` 가 없어서 `StdDev` 집계가 실패할 수 있다. 그 경우
    평균과 표본수만 쓰고 표준편차는 None 으로 둔다 — `block_distribution` 이
    신고 범위의 폭으로 대체한다.
    """
    from apps.routines.models import BlockObservation

    # 안 간 일정의 기록, 출발 뒤에 찍힌 기록, 신고 범위에서 크게 벗어난 기록은 뺀다
    # (`prep_observations.usable_block_observations`).
    qs = prep_observations.usable_block_observations(
        BlockObservation.objects.filter(user_id=user_id)
    ).values("block_id")
    try:
        rows = list(
            qs.annotate(
                avg=Avg("duration_minutes"),
                sd=StdDev("duration_minutes"),
                n=Count("id"),
            )
        )
    except Exception:  # noqa: BLE001 - 백엔드가 STDDEV 를 지원하지 않는 경우
        logger.info("StdDev 집계를 쓸 수 없다. 평균과 표본수만 사용한다.")
        rows = [
            {**r, "sd": None}
            for r in qs.annotate(avg=Avg("duration_minutes"), n=Count("id"))
        ]

    return {
        r["block_id"]: (r["avg"], r["sd"], r["n"])
        for r in rows
        if r["avg"] is not None
    }


def _blank_fields(event: Event) -> dict:
    """계산 결과가 없는 계획의 필드. 계산 실패·계산 불가 상태가 이것에서 시작한다."""
    return {
        "user": event.user,
        "alarm_at": None,
        "depart_by": None,
        "arrive_at": None,
        "last_depart_at": None,
        "prep_minutes": None,
        "travel_minutes": None,
        "buffer_minutes": None,
        "buffer_source": "",
        "tau_used": None,
        "on_time_probability": None,
        "on_time_probability_precise": None,
        "confidence_basis": "",
        "prep_source": "",
        "prep_breakdown": [],
        "total_quantile_minutes": None,
        "travel_mode": "",
        "travel_source": "",
        "travel_sample_count": 0,
        "route_summary": "",
        "route_key": "",
        "route_detail": "",
        # 경로를 못 구한 상태에서도 명시적으로 비운다. 이전 계산의 폴리라인이
        # 남아 있으면 지도가 **지금 계획과 다른 경로**를 그린다.
        "route_path": [],
        "route_distance_m": None,
        # 더 빠른 대안도 같은 이유로 비운다. 낡은 대안이 남으면 지도가 이미
        # 사라진 노선을 "지금 더 빠름" 으로 알린다.
        **alternatives.blank_plan_fields(),
    }


# Partly AI-generated (Claude)
def mark_failed(event: Event, *, trigger: str = "") -> AlarmPlan:
    """계산 도중 예상하지 못한 오류가 났을 때. 일정은 두고 계획만 `route_failed` 로 남긴다.

    일정 추가가 알람 계산 오류 때문에 통째로 실패하면 사용자가 입력한 일정이 사라진다(11-04
    피드백). 계획이 실패 상태면 앱은 일정을 보여 주고 "다시 계산" 을 받을 수 있다.
    """
    defaults = _blank_fields(event)
    defaults["status"] = AlarmPlan.Status.ROUTE_FAILED
    return _upsert(event, defaults, trigger=trigger)


@transaction.atomic
def compute_and_store(event: Event, *, trigger: str = "") -> AlarmPlan:
    """일정 하나의 알람 계획을 계산해 저장한다.

    이미 계획이 있으면 갱신한다. 일정 1건 = 계획 1건이다.
    카카오 경로 API 를 부르므로 목록 조회마다 호출하지 않는다. 일정 생성·수정
    시점과 명시적 재계산 요청에서만 부른다.

    `trigger` 는 부른 곳(`PlanRevision.Trigger`)이다. 계획 이력에 "왜 다시 계산했나" 로
    남는다. 비워도 된다(관리 명령·테스트). (Partly AI-generated (Claude))

    단계(목적지 → 출발지 → 거리 → 경로 조회 → 버퍼 → 분포 → 시각 → 경로 칸 → 저장)와
    멈추는 상태는 `alarm_chain.COMPUTE_CHAIN` 에 있다(Chain of Responsibility).
    """
    # alarm_chain 이 이 모듈의 도우미를 쓴다. 맨 위에서 import 하면 순환한다.
    from . import alarm_chain

    return alarm_chain.run(
        alarm_chain.COMPUTE_CHAIN, alarm_chain.PlanContext(event, trigger=trigger)
    )


def _keep_previous_plan(event: Event, trigger: str) -> AlarmPlan | None:
    """다시 계산의 경로 조회가 실패하면 직전 계획을 돌려준다. 없으면 None.

    다시 계산은 일정을 바꾸지 않는다. 출발지·목적지·경로가 그대로이니 직전
    계획은 여전히 맞는 계획이다. 실패한 조회는 카카오 장애나 쿼터 소진 같은
    일시적 사정일 뿐인데, 이걸 `ROUTE_FAILED` 로 덮으면 `alarm_at` 이 비고
    앱이 등록해 둔 알람을 취소한다. 기기의 경로 갱신 워커가 15분마다 이걸
    부르므로 아침에 한 번만 실패해도 알람이 사라진다.

    생성·수정·가져오기·블록·프로필 변경은 입력 자체가 바뀌었으므로 직전
    계획이 더는 맞지 않는다. 그때는 지금처럼 비운다.

    계획을 건드리지 않으므로 `computed_at` 도 그대로다 — 화면의 "N분 전 계산"
    이 실제로 계산한 시각을 계속 가리킨다. 이력도 남기지 않는다.
    """
    if trigger != PlanRevision.Trigger.RECOMPUTE:
        return None
    plan = AlarmPlan.objects.filter(event=event).first()
    if plan is None or plan.status != AlarmPlan.Status.OK or plan.alarm_at is None:
        return None
    logger.warning("일정 %s 다시 계산의 경로 조회 실패. 직전 계획을 유지한다", event.pk)
    return plan


# Partly AI-generated (Claude)
def last_depart_at(event: Event, travel: estimators.TravelEstimate):
    """버퍼 없이 이동 예상만 남긴 마지막 출발 시각(`AlarmPlan.last_depart_at`).

    이동 예상은 분포의 평균이다. 카카오 원값에 경로·시간대·걷는 속도 보정을 곱한 값으로, 지금
    출발하면 언제 닿나(`live_switch`)와 같은 기준이다. 분은 올린다 — 이 시각에 나가도 늦지 않아야 한다.
    """
    minutes = math.ceil(round(travel.distribution.mean, 6))
    return event.start_at - timedelta(minutes=max(0, minutes))


# Partly AI-generated (Claude)
def alarm_fields(
    event: Event,
    prep: estimators.PrepEstimate | None,
    travel: estimators.TravelEstimate,
    *,
    route_source: str,
    buffer: buffers.Buffer | None = None,
) -> dict:
    """분포에서 알람 시각과 그 근거 필드를 만든다. 경로 필드(경로선·요약·대안)는 넣지 않는다.

    도착 예정은 일정 시작에서 버퍼를 뺀 시각이다. 출발 시각은 거기서 이동 시간을 뺀
    값이고, 알람은 거기서 준비 시간을 뺀 값이다. 버퍼는 사용자의 지금 버퍼다
    (`buffers.current`). 여러 일정을 한 번에 계산하면 미리 구해 넘긴다.
    """
    tau = event.effective_tau
    if buffer is None:
        buffer = buffers.current(event.user_id)
    math_ = estimators.compute_alarm_math(prep, travel, buffer.minutes, tau)

    arrive_at = event.start_at - timedelta(minutes=math_.buffer_minutes)
    depart_by = arrive_at - timedelta(minutes=math_.travel_minutes)
    alarm_at = depart_by - timedelta(minutes=math_.prep_minutes)
    return {
        "status": AlarmPlan.Status.OK,
        "alarm_at": alarm_at,
        "depart_by": depart_by,
        "arrive_at": arrive_at,
        "last_depart_at": last_depart_at(event, travel),
        "prep_minutes": math_.prep_minutes,
        "travel_minutes": math_.travel_minutes,
        "buffer_minutes": math_.buffer_minutes,
        "buffer_source": buffer.source,
        "tau_used": tau,
        "on_time_probability": math_.on_time_probability,
        "on_time_probability_precise": math_.on_time_probability_precise,
        "confidence_basis": math_.confidence_basis,
        "prep_source": math_.prep_source,
        "prep_breakdown": math_.prep_breakdown,
        "total_quantile_minutes": round(math_.total_minutes - math_.buffer_minutes, 2),
        "travel_sample_count": travel.sample_count,
        # 보정이 적용됐으면 그 사실을 남긴다. 나중에 실측과 비교할 때
        # "카카오 원값" 과 "보정값" 을 구분해야 한다.
        "travel_source": (
            f"{route_source}+{travel.source}" if travel.source != "kakao" else route_source
        )[:30],
    }


def prep_inputs(user_id: int) -> tuple[dict, list[float]]:
    """준비 시간 추정의 사용자별 재료(블록 관측 통계, GPS 준비 표본).

    일정마다 같은 값이다. 여러 일정을 한 번에 다시 계산할 때 한 번만 읽는다.
    """
    return _block_observation_stats(user_id), prep_observations.gps_prep_samples(user_id)


def estimate_components(
    event: Event,
    route: dict,
    *,
    inputs: tuple[dict, list[float]] | None = None,
    buffer_minutes: int | None = None,
    walk_factor: float | None = None,
) -> tuple[estimators.PrepEstimate | None, estimators.TravelEstimate]:
    """Shared preparation/travel model for stored plans and risk previews.

    ``route["minutes"]`` must be the upstream raw estimate, never the corrected
    or quantile-allocated ``AlarmPlan.travel_minutes``. ``inputs`` is
    ``prep_inputs(event.user_id)``; pass it when computing many events of one user.

    걷는 분은 ``route["walk_minutes"]`` 가 있으면 그것(이력에서 다시 계산할 때), 없으면
    경로 응답의 구간에서 구한다(`walk_raw_minutes`). ``buffer_minutes``·``walk_factor`` 를
    비우면 사용자의 지금 값을 읽는다. 여러 일정을 한 번에 계산하면 미리 구해 넘긴다.
    """
    profile = event.user.profile
    # **준비 단계가 없는 일정은 준비 시간을 넣지 않는다.**
    #
    # 준비 시간은 씻고 옷을 입고 나서는 시간이다. 이미 밖에 있는 사람이 다음
    # 일정으로 갈 때는 그 항목이 없다. 기본은 출발지를 따로 골랐으면 빼고, 사용자가
    # 일정마다 넣거나 뺄 수 있다(친구 집에서 자고 출발하는 아침). 규칙은
    # `Event.prep_applies` 다.
    #
    # `None` 을 넘긴다. 0분으로 만들어 넘기면 정시 도착 확률이 영영 안 나오고
    # 화면이 "준비 시간 0분" 을 그린다 — `compute_alarm_math` 의 설명 참고.
    if not event.prep_applies:
        prep = None
    else:
        observations, gps_samples = inputs or prep_inputs(event.user_id)
        prep = estimators.estimate_prep(
            event,
            profile,
            fallback_minutes=FALLBACK_PREP_MINUTES,
            observations=observations,
            gps_samples=gps_samples,
        )
    if buffer_minutes is None:
        buffer_minutes = buffers.current(event.user_id).minutes
    if walk_factor is None:
        walk_factor = walk_factor_for(event.user_id)
    raw = float(route["minutes"])
    if "walk_minutes" in route:
        walk = route["walk_minutes"]
        if walk is None and travel_kind(route.get("key"), route.get("mode")) == WALK:
            walk = raw
    else:
        walk = walk_raw_minutes(route)
    travel = estimators.estimate_travel(
        minutes=raw,
        route_key=route.get("key", "") or "",
        mode=route.get("mode", "") or "",
        # 시간대 계수는 **계획한 출발 시각**으로 고른다. 학습도 결정 시점 계획의 출발 시각을
        # 쓴다(`prediction.learning`). 출발 시각은 이 계산의 결과라 아직 모르므로
        # 시작 − 버퍼 − 카카오 원값으로 근사한다. 구간이 몇 시간 단위라 이 정도면 맞는다.
        depart_at=event.start_at - timedelta(minutes=buffer_minutes + raw),
        walk_minutes=float(walk or 0.0),
        walk_factor=walk_factor,
    )

    return prep, travel


# Partly AI-generated (Claude)
def walk_raw_minutes(route: dict) -> int | None:
    """경로 원값 중 걷는 분. 도보 경로는 원값 전체, 대중교통은 도보 구간 합(집→정류장,
    환승, 정류장→목적지), 자동차·자전거는 0. 대중교통인데 구간이 없으면 None(모른다).
    """
    kind = travel_kind(route.get("key"), route.get("mode"))
    if kind == WALK:
        return _raw_minutes(route)
    if kind in (CAR, BICYCLE):
        return 0
    segments = route.get("segments")
    if not segments:
        return None
    seconds = sum(
        int(seg.get("seconds") or 0) for seg in segments if seg.get("kind") == "walk"
    )
    return int(round(seconds / 60))


# Partly AI-generated (Claude)
def _raw_minutes(route: dict) -> int | None:
    """경로 응답의 분을 이력용 정수로. 읽을 수 없으면 None(이력만 비고 계산은 그대로다)."""
    try:
        minutes = int(round(float(route.get("minutes"))))
    except (TypeError, ValueError):
        return None
    return minutes if minutes >= 0 else None


# 경로 응답의 `alternative` → 계획 칸. 만드는 규칙은 `routing.alternatives.plan_fields` 에 있다.
_alternative_fields = alternatives.plan_fields


def _upsert(
    event: Event,
    defaults: dict,
    *,
    trigger: str = "",
    route_minutes_raw: int | None = None,
    walk_minutes_raw: int | None = None,
    components: tuple | None = None,
) -> AlarmPlan:
    # Partly AI-generated (Claude) — 재계산 전 값. 추천 알람이 얼마나·왜 움직였는지 본다(H2-3).
    before = alarm_control.snapshot_for(event)
    plan, _created = AlarmPlan.objects.update_or_create(event=event, defaults=defaults)
    # Partly AI-generated (Claude)
    # 같은 트랜잭션에서 이력을 남긴다(db-schema.md A2). 계획은 덮어쓰지만 이력은 쌓인다 —
    # 결정 시점의 계획을 나중에 고를 수 있게 한다. 이력 쓰기가 실패해도 계획은 남는다.
    history.record_revision(
        event, plan, trigger=trigger, route_minutes_raw=route_minutes_raw,
        walk_minutes_raw=walk_minutes_raw,
    )
    # 직접 정한 시각은 두고 확률만 새로 구하고, 확인한 추천 알람이 5분 넘게 움직였으면 묻는다
    # (`alarm_control`). `components` 는 이 계산의 분포 재료(계산 불가 상태면 None)다.
    alarm_control.after_compute(event, plan, before, trigger=trigger, components=components)
    return plan


def recompute_for_user(user, only_future: bool = True, *, trigger: str = "") -> int:
    """사용자의 모든 일정 계획을 다시 계산한다.

    집 위치를 새로 설정했을 때 쓴다. 그때까지 `NO_HOME` 이던 계획들이 한꺼번에
    계산 가능해진다.

    **쿼터 주의** — 일정 수만큼 카카오 경로 API 를 부른다. 무료 쿼터가 일
    1,000건이므로 일정이 많으면 한 번에 다 쓰지 않게 상한을 둔다.
    """
    from django.utils import timezone
    from apps.events.recurrence import in_window

    qs = Event.objects.filter(user=user).select_related("place", "tag", "user__profile", "recurrence")
    if only_future:
        qs = qs.filter(start_at__gte=timezone.now())

    count = 0
    for event in qs[:50]:
        if not in_window(event):
            continue
        compute_and_store(event, trigger=trigger)
        count += 1
    return count
