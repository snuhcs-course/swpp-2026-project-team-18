# Partly AI-generated (Claude)
"""학습 대 고정 버퍼 기준선 평가(AT-21). 계획과 기준은 `docs/iter5/learning-baseline-eval.md` 다.

세트는 `apps/prediction/eval/learning_baseline_mornings.json` 이다. 사용자마다 습관(참값을 만든 규칙),
신고한 준비 시간, 경로, τ, 일정 시작 시각이 있고, 아침마다 그날 결정 시점의 카카오 원값과 **참** 준비·이동
시간(분)이 있다. 기준도 같은 파일의 `thresholds` 에 있다 — 세트·기준·명령이 한 커밋에 들어가야 "미리
정한 기준" 이 된다(S-3 과 같은 규칙, `apps/reports/evaluation.py`).

## 두 팔

- **학습(지금 서버)**. 운영 코드를 그대로 지난다. 아침 전날 20:00 에 일정을 만들고
  `services.compute_and_store` 로 계획한다. 경로 조회만 그 아침의 카카오 원값을 돌려주게 바꿔 끼운다
  (`kakao_replay`, 외부 API 를 부르지 않는다). 23:17 에 `manage.py train_models` 가 그날까지의 아침으로
  이동 보정·안전 버퍼를 배우고 다음 날 계획을 다시 섞는다(`refresh`). 아침에는 울린 알람에 바로 일어나
  참 준비만큼 뒤 집을 나서고 참 이동만큼 뒤 도착한 기록(알람 울림·끄기, GPS 출발·도착)을 남긴다. 그 기록이
  다음 밤 학습과 다음 계획의 GPS 준비 표본이 된다.
- **기준선(학습 없음)**. 카카오 원값 + 신고한 준비 + 고정 버퍼다. 1단계 알람(`planning/services.py`
  머리말)과 같다. 같은 아침에 같은 참 준비·이동을 넣어 여유를 잰다. 계산은 `estimators.compute_alarm_math`
  에 변동성 없는 두 점을 넣어 한다 — 관측이 없을 때 지금 서버가 내는 알람과 같은 식이다.

아침 k 는 그 사용자의 k 보다 앞선 아침(과 그날까지의 다른 사용자 아침)으로만 계획된다. 학습이 다음 날
계획보다 늦게 도는 일은 없다.

## DB 를 쓰는가

학습·알람 코드는 모델을 읽고 쓴다. 이동 보정은 `TripObservation`·`PlanRevision` 에서, 버퍼는 리포트의
도착 기록에서, 준비는 알람 끄기 → GPS 출발에서 배운다. 그 코드를 다시 짜지 않고 그대로 부르려고 **메모리
SQLite 에서만** 돈다(`sandbox`). 다른 DB 면 시작하지 않는다. 운영 DB 에서 돌면 실제 사용자의 관측이
전역 보정에 섞이고, 되돌린다 해도 전역 보정 행을 지우고 잠근다. 메모리 DB 안에서도 한 트랜잭션 안에서
돌고, 끝나면(실패해도) 항상 되돌린다.

시각은 `django.utils.timezone.now` 를 재생 시계로 바꿔 끼운다(`replay_clock`). 학습·버퍼·리포트가
"지금" 을 기준으로 고르므로, 실제 시각을 쓰면 실행한 날에 따라 결과가 달라진다.
"""

from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from io import StringIO
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone as dj_tz

SET_PATH = Path(__file__).resolve().parent / "eval" / "learning_baseline_mornings.json"

KST = ZoneInfo("Asia/Seoul")
# 아침 전날 저녁에 일정을 만들고 계획한다.
PLAN_AT = time(20, 0)
# 밤 학습 시각. `.github/workflows/train-models.yml` 의 매일 23:17(KST)과 같다.
TRAIN_AT = time(23, 17)
# 마지막 아침 다음 날 저녁에 도착 기록을 읽는다.
READ_AT = time(21, 0)
# 가입 시각. 첫 아침 전날 정오다.
JOIN_AT = time(12, 0)

# 합성 계정의 메일 도메인. `.invalid` 는 실제로 쓰일 수 없는 도메인이다(RFC 2606).
EMAIL_DOMAIN = "at21.invalid"
# GPS fix 의 정확도(m)와 기준점까지 거리(m). 학습이 버리지 않는 평범한 값이다(150m 초과를 버린다).
GPS_ACCURACY_M = 12.0
GPS_DISTANCE_M = 30.0
# 메모리 DB 가 비었는지(마이그레이션 전인지) 볼 표.
_SENTINEL_TABLE = "observations_trip"


def load_set(path: Path | str = SET_PATH) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def declared_prep_minutes(declared: dict) -> float:
    """사용자가 정한 준비 시간(분). 온보딩 값, 또는 블록 신고 범위의 가운데다."""
    if declared["input"] == "onboarding":
        return float(declared["minutes"])
    return (declared["min"] + declared["max"]) / 2.0


# ---------------------------------------------------------------------------
# 격리: 메모리 DB · 되돌리기 · 재생 시계 · 카카오 바꿔 끼우기
# ---------------------------------------------------------------------------


class SandboxError(RuntimeError):
    """메모리 SQLite 가 아닌 DB 에서 시작하려 했다."""


def ensure_sandbox_database() -> None:
    """메모리 SQLite 가 아니면 멈춘다. `config.settings.test` 가 그 DB 다."""
    if connection.vendor != "sqlite" or not connection.is_in_memory_db():
        raise SandboxError(
            "이 평가는 메모리 SQLite 에서만 돈다(실제 DB 에 쓰지 않는다). "
            "--settings=config.settings.test 로 실행할 것."
        )


@contextmanager
def sandbox():
    """메모리 DB 를 확인하고, 비었으면 스키마를 만든 뒤, 끝나면 항상 되돌리는 트랜잭션."""
    ensure_sandbox_database()
    if _SENTINEL_TABLE not in connection.introspection.table_names():
        # `manage.py` 로 바로 실행하면 메모리 DB 가 비어 있다. 같은 연결에만 있는 DB 라 프로세스가
        # 끝나면 사라진다. pytest 안에서는 이미 만들어져 있어 이 줄을 지나지 않는다.
        call_command("migrate", verbosity=0, interactive=False)
    with transaction.atomic():
        try:
            yield
        finally:
            transaction.set_rollback(True)


class ReplayClock:
    """재생 중의 "지금". `set` 으로 옮긴다. Django 처럼 UTC aware 시각을 돌려준다."""

    def __init__(self):
        self._at: datetime | None = None

    def set(self, at: datetime) -> None:
        self._at = at

    def now(self) -> datetime:
        if self._at is None:
            raise RuntimeError("재생 시계를 아직 맞추지 않았다")
        return self._at.astimezone(dt_timezone.utc)


@contextmanager
def replay_clock():
    """`django.utils.timezone.now` 를 재생 시계로 바꾼다. 나가면 원래 함수로 돌아온다.

    운영 코드는 `from django.utils import timezone` 뒤 `timezone.now()` 로 부르고, `auto_now` 필드도
    같은 모듈 속성을 읽는다. 그래서 모듈 속성 하나만 바꾸면 된다.
    """
    clock = ReplayClock()
    with mock.patch.object(dj_tz, "now", clock.now):
        yield clock


@contextmanager
def kakao_replay():
    """경로 조회가 그 아침의 카카오 원값을 돌려주게 한다. 외부 API 를 부르지 않는다.

    `compute_and_store` 는 일정에 고른 경로가 있으면 `resolve_route`, 없으면 `best_route` 를 부른다.
    재생은 부르기 직전에 `slot["route"]` 에 그 아침의 응답을 넣는다.
    """
    from apps.routing import clients

    slot: dict = {"route": None}

    def answer(*_args, **_kwargs):
        if slot["route"] is None:
            raise RuntimeError("재생할 경로 응답이 없다")
        return dict(slot["route"]), False

    with mock.patch.object(clients, "resolve_route", answer), mock.patch.object(
        clients, "best_route", answer
    ):
        yield slot


def kakao_route(user_case: dict, minutes: int) -> dict:
    """카카오 경로 응답 모양(`routing.clients`)의 최소 필드. 걷는 분은 구간에서 읽힌다."""
    from apps.routing.models import WALK, travel_kind

    route = user_case["route"]
    if travel_kind(route["key"], route["mode"]) == WALK:
        segments = [{"kind": "walk", "seconds": minutes * 60, "label": "도보"}]
        source = "kakao_walk"
    else:
        walk = int(route["walk_minutes"])
        first = walk // 2
        segments = [
            {"kind": "walk", "seconds": first * 60, "label": "도보"},
            {"kind": route["vehicle"], "seconds": (minutes - walk) * 60, "label": route["mode"]},
            {"kind": "walk", "seconds": (walk - first) * 60, "label": "도보"},
        ]
        source = "kakao_transit"
    return {
        "key": route["key"],
        "mode": route["mode"],
        "minutes": minutes,
        "source": source,
        "summary": f"{route['mode']} · {minutes}분",
        "detail": "",
        "path": [],
        "segments": segments,
    }


# ---------------------------------------------------------------------------
# 재생
# ---------------------------------------------------------------------------


@dataclass
class MorningResult:
    """아침 하나. 학습 팔은 운영 코드가 낸 값, 기준선은 `baseline_total_zero` 에서 버퍼만 더한다."""

    id: str
    user: str
    #: 이 사용자의 앞선 아침 수. 계획이 쓸 수 있던 그 사용자 기록의 수다
    previous: int
    date: str
    start_at: str
    tau: float
    kakao_minutes: int
    declared_prep_minutes: float
    true_prep_minutes: float
    true_travel_minutes: float
    # --- 학습 팔(결정 시점 계획) ---
    alarm_at: str
    buffer_minutes: int
    planned_prep_minutes: int
    planned_travel_minutes: int
    #: 계획의 정시 확률(%, 소수 한 자리). 변동성을 모르면 None
    on_time_probability: float | None
    #: 준비·이동 분포의 평균(분). MAE 는 이 점추정으로 잰다
    prep_estimate: float
    travel_estimate: float
    prep_source: str
    travel_source: str
    travel_sample_count: int
    #: GPS 준비 표본(알람 끄기 → 출발) 수와 그중 0.5~1.5배 안이라 쓴 수
    gps_prep_samples: int
    gps_prep_samples_used: int
    #: 결정 시점 이력의 trigger(create · learning)
    decided_by: str
    #: 일정 시작 − 실제 도착(분). 리포트(`collect_outcomes`)가 읽은 값이다. 음수면 지각
    slack: float | None = None
    # --- 기준선 ---
    #: 버퍼 0분일 때 "일정 시작 − 알람"(분). 버퍼 b 의 알람은 여기에 b 를 더한 만큼 이르다
    baseline_total_zero: int = 0


def _at(day: date, clock_time: time) -> datetime:
    return datetime.combine(day, clock_time, tzinfo=KST)


def _calendar(users: list[dict]) -> dict[date, list[tuple[int, int, dict]]]:
    """날짜 → 그날의 `(사용자 순번, 그 사용자의 몇 번째 아침, 아침)`. 사용자 순서를 지킨다."""
    days: dict[date, list[tuple[int, int, dict]]] = defaultdict(list)
    for ui, user_case in enumerate(users):
        for k, morning in enumerate(user_case["mornings"]):
            days[date.fromisoformat(morning["date"])].append((ui, k, morning))
    return dict(days)


def _account(index: int, user_case: dict):
    """합성 사용자 하나. 집 · 목적지 · τ · 신고한 준비(온보딩 값 또는 루틴 블록 하나)."""
    from apps.events.models import Place
    from apps.routines.models import RoutineBlock

    user = get_user_model().objects.create_user(
        email=f"{user_case['id']}@{EMAIL_DOMAIN}", password=None, nickname=f"평가{index + 1}"
    )
    profile = user.profile
    # 사용자마다 다른 집. 목적지와 2km 넘게 떨어져 있다(도착 반경 50m 검증을 지난다).
    profile.home_lat, profile.home_lng, profile.home_label = 37.4842 + 0.004 * index, 126.9297, "집"
    profile.default_tau = user_case["tau"]
    declared = user_case["declared_prep"]
    profile.onboarding_prep_min = declared["minutes"] if declared["input"] == "onboarding" else None
    profile.save()
    if declared["input"] == "block":
        RoutineBlock.objects.create(
            user=user, name=declared["name"], order=0,
            default_min_minutes=declared["min"], default_max_minutes=declared["max"],
        )
    place = Place.objects.create(
        name=f"평가 목적지 {index + 1}", lat=37.4601, lng=126.9520 + 0.003 * index
    )
    return user, place


def baseline_total_zero(declared_prep: float, kakao_minutes: int, tau: float) -> int:
    """기준선의 "일정 시작 − 알람"(버퍼 0분). 신고한 준비 + 카카오 원값을 변동성 없이 넣는다.

    `compute_alarm_math` 는 버퍼를 분 수에 그대로 더하므로 버퍼 b 의 값은 이 값 + b 다.
    """
    from apps.planning import distributions as dist
    from apps.planning import estimators

    prep = estimators.PrepEstimate(
        distribution=dist.Normal(float(declared_prep), 0.0), source="declared_point"
    )
    travel = estimators.TravelEstimate(
        distribution=dist.Normal(float(kakao_minutes), 0.0), raw_minutes=float(kakao_minutes)
    )
    return estimators.compute_alarm_math(prep, travel, 0, tau).total_minutes


def replay(doc: dict) -> list[MorningResult]:
    """세트의 아침을 날짜 순으로 운영 코드에 흘린다. 반드시 `sandbox()` 안에서 부른다."""
    from apps.events.models import Event
    from apps.observations.models import AlarmLog, TripObservation
    from apps.planning import alarm_control, history, prep_observations, services
    from apps.planning.models import AlarmPlan, PlanRevision
    from apps.reports.services import collect_outcomes

    ensure_sandbox_database()
    if not transaction.get_connection().in_atomic_block:
        raise SandboxError("재생은 되돌릴 트랜잭션(`sandbox`) 안에서만 돈다")

    users = doc["users"]
    calendar = _calendar(users)
    if not calendar:
        return []
    first, last = min(calendar), max(calendar)
    results: dict[str, MorningResult] = {}
    events: dict[str, Event] = {}

    with replay_clock() as clock, kakao_replay() as kakao:
        clock.set(_at(first - timedelta(days=1), JOIN_AT))
        accounts = [_account(i, u) for i, u in enumerate(users)]

        day = first - timedelta(days=1)
        while day < last:
            tomorrow = day + timedelta(days=1)
            mornings = calendar.get(tomorrow, [])

            # 1) 전날 20:00 — 일정을 만들고 계획한다(경로 조회 = 그 아침의 카카오 원값).
            clock.set(_at(day, PLAN_AT))
            for ui, _k, morning in mornings:
                user, place = accounts[ui]
                case = users[ui]
                hour, minute = (int(x) for x in case["start_time"].split(":"))
                event = Event.objects.create(
                    user=user, place=place, title="평가 아침",
                    start_at=_at(tomorrow, time(hour, minute)), route_key=case["route"]["key"],
                )
                kakao["route"] = kakao_route(case, morning["kakao_minutes"])
                services.compute_and_store(event, trigger=PlanRevision.Trigger.CREATE)
                events[morning["id"]] = event

            # 2) 23:17 — 매일 도는 밤 학습. 학습 뒤 앞으로 7일 계획을 다시 섞는다(경로 조회 없음).
            clock.set(_at(day, TRAIN_AT))
            call_command("train_models", stdout=StringIO(), verbosity=0)

            # 3) 결정 시점의 계획과 그 분포를 읽고, 아침에 일어날 일을 시각 순으로 쌓는다.
            actions = []
            for order, (ui, k, morning) in enumerate(mornings):
                user, place = accounts[ui]
                case = users[ui]
                event = events[morning["id"]]
                route = kakao_route(case, morning["kakao_minutes"])
                plan = AlarmPlan.objects.get(event=event)
                # 알람 계산과 같은 재료로 분포를 다시 만든다(같은 DB 상태 · 같은 시드라 같은 분포다).
                prep, travel = services.estimate_components(event, route)
                samples = services.prep_inputs(user.pk)[1]
                declared = declared_prep_minutes(case["declared_prep"])
                decided = history.decision_revision(event.pk)
                alarm_at = alarm_control.effective_alarm_at(plan, event.start_at)
                results[morning["id"]] = MorningResult(
                    id=morning["id"],
                    user=case["id"],
                    previous=k,
                    date=morning["date"],
                    start_at=dj_tz.localtime(event.start_at, KST).isoformat(),
                    tau=plan.tau_used,
                    kakao_minutes=morning["kakao_minutes"],
                    declared_prep_minutes=declared,
                    true_prep_minutes=morning["true_prep_minutes"],
                    true_travel_minutes=morning["true_travel_minutes"],
                    alarm_at=dj_tz.localtime(alarm_at, KST).isoformat(),
                    buffer_minutes=plan.buffer_minutes,
                    planned_prep_minutes=plan.prep_minutes,
                    planned_travel_minutes=plan.travel_minutes,
                    on_time_probability=plan.on_time_probability_precise,
                    prep_estimate=round(prep.distribution.mean, 2),
                    travel_estimate=round(travel.distribution.mean, 2),
                    prep_source=plan.prep_source,
                    travel_source=plan.travel_source,
                    travel_sample_count=plan.travel_sample_count,
                    gps_prep_samples=len(samples),
                    gps_prep_samples_used=len(prep_observations.within_expected(samples, declared)),
                    decided_by=decided.trigger if decided is not None else "",
                    baseline_total_zero=baseline_total_zero(
                        declared, morning["kakao_minutes"], plan.tau_used
                    ),
                )
                actions.extend(
                    _morning_actions(order, user, event, place, alarm_at, morning, AlarmLog,
                                     TripObservation)
                )

            # 4) 아침 — 울림·끄기·출발·도착을 시각 순으로 남긴다(시계가 거꾸로 가지 않게).
            for at, _order, _step, write in sorted(actions, key=lambda a: a[:3]):
                clock.set(at)
                write()
            day = tomorrow

        # 5) 마지막 아침 다음 날 저녁 — 리포트·버퍼와 같은 정의로 여유를 읽는다.
        clock.set(_at(last + timedelta(days=1), READ_AT))
        slack_by_event = {}
        for user, _place in accounts:
            for outcome in collect_outcomes(user, since=_at(first - timedelta(days=1), JOIN_AT)):
                slack_by_event[outcome.event.pk] = outcome.slack_minutes
    for morning_id, event in events.items():
        results[morning_id].slack = slack_by_event.get(event.pk)

    order = [m["id"] for u in users for m in u["mornings"]]
    return [results[i] for i in order]


def _morning_actions(order, user, event, place, alarm_at, morning, AlarmLog, TripObservation):
    """아침 하나의 기록. 울리면 바로 끄고, 참 준비 뒤 집을 나서고, 참 이동 뒤 도착한다."""
    profile = user.profile
    depart = alarm_at + timedelta(minutes=morning["true_prep_minutes"])
    arrive = depart + timedelta(minutes=morning["true_travel_minutes"])
    tag = f"at21-{event.pk}"

    def log(kind):
        return lambda: AlarmLog.objects.create(
            user=user, event=event, kind=kind, occurred_at=alarm_at, alarm_at=alarm_at,
            client_uuid=f"{tag}-{kind}",
        )

    def trip(kind, at, lat, lng):
        return lambda: TripObservation.objects.create(
            user=user, event=event, kind=kind, detector=TripObservation.Detector.GPS,
            observed_at=at, lat=lat, lng=lng, accuracy_m=GPS_ACCURACY_M,
            distance_m=GPS_DISTANCE_M, client_uuid=f"{tag}-{kind}",
        )

    return [
        (alarm_at, order, 0, log(AlarmLog.Kind.FIRED)),
        (alarm_at, order, 1, log(AlarmLog.Kind.DISMISSED)),
        (depart, order, 2, trip(TripObservation.Kind.DEPART, depart, profile.home_lat,
                                profile.home_lng)),
        (arrive, order, 3, trip(TripObservation.Kind.ARRIVE, arrive, place.lat, place.lng)),
    ]


# ---------------------------------------------------------------------------
# 지표
# ---------------------------------------------------------------------------


def baseline_slack(result: MorningResult, buffer_minutes: int) -> float:
    """기준선 알람(버퍼 `buffer_minutes`)으로 같은 아침을 보냈을 때의 여유(분). 리포트처럼 0.1분 단위."""
    total = result.baseline_total_zero + buffer_minutes
    return round(total - result.true_prep_minutes - result.true_travel_minutes, 1)


def slack_left(slack: float | None) -> float:
    """일정 시작 전에 남은 분. 늦었으면 0."""
    return max(0.0, slack or 0.0)


def _mae(pairs) -> float | None:
    pairs = list(pairs)
    if not pairs:
        return None
    return round(statistics.fmean(abs(a - b) for a, b in pairs), 3)


def _rate(flags) -> float | None:
    flags = list(flags)
    return round(sum(flags) / len(flags), 4) if flags else None


def _reduction(new: float | None, old: float | None) -> float | None:
    if new is None or not old:
        return None
    return round(1 - new / old, 4)


def on_time_rate(slacks) -> float | None:
    """정시율. 리포트와 같은 정의(여유 ≥ 0)."""
    return _rate(s is not None and s >= 0 for s in slacks)


def matched_buffer(results: list[MorningResult], target_rate: float | None,
                   max_minutes: int) -> int | None:
    """기준선 정시율이 `target_rate` 에 처음 닿는 가장 작은 버퍼(분). 0~`max_minutes` 에 없으면 None."""
    if target_rate is None or not results:
        return None
    for minutes in range(0, max_minutes + 1):
        rate = on_time_rate(baseline_slack(r, minutes) for r in results)
        if rate is not None and rate >= target_rate:
            return minutes
    return None


def sign_test_p(positive: int, negative: int) -> float | None:
    """한쪽 정확 부호 검정. 차이가 0 인 아침은 뺀다. P(X ≥ positive), X ~ B(n, 1/2)."""
    n = positive + negative
    if n == 0:
        return None
    return sum(math.comb(n, i) for i in range(positive, n + 1)) / 2**n


def _arm(results: list[MorningResult], slacks: list[float | None]) -> dict:
    left = [slack_left(s) for s in slacks]
    late = [-s for s in slacks if s is not None and s < 0]
    return {
        "mornings": len(results),
        "on_time_rate": on_time_rate(slacks),
        "slack_total": round(sum(left), 1),
        "slack_mean": round(statistics.fmean(left), 2) if left else None,
        "late_count": len(late),
        "late_minutes_mean": round(statistics.fmean(late), 2) if late else None,
    }


def _summary(results: list[MorningResult], fixed: int, matched: int | None) -> dict:
    """한 묶음(전체·개인 계획·사용자 하나)의 지표."""
    learning = _arm(results, [r.slack for r in results])
    raw = _mae((r.kakao_minutes, r.true_travel_minutes) for r in results)
    corrected = _mae((r.travel_estimate, r.true_travel_minutes) for r in results)
    promised = [
        (r.on_time_probability / 100 if r.on_time_probability is not None else r.tau)
        for r in results
    ]
    out = {
        "mornings": len(results),
        "prep_mae_learning": _mae((r.prep_estimate, r.true_prep_minutes) for r in results),
        "prep_mae_declared": _mae((r.declared_prep_minutes, r.true_prep_minutes) for r in results),
        "travel_mae_raw_kakao": raw,
        "travel_mae_corrected": corrected,
        "travel_mae_reduction": _reduction(corrected, raw),
        "learning": learning,
        "promised_probability_mean": round(statistics.fmean(promised), 4) if promised else None,
        "baseline_fixed": {"buffer_minutes": fixed,
                           **_arm(results, [baseline_slack(r, fixed) for r in results])},
    }
    if matched is not None:
        out["baseline_matched"] = {"buffer_minutes": matched,
                                   **_arm(results, [baseline_slack(r, matched) for r in results])}
    return out


def personal(results: list[MorningResult], doc: dict) -> list[MorningResult]:
    """개인 계획: 그 사용자의 앞선 아침이 `window.min_previous_mornings` 이상인 아침."""
    need = doc["window"]["min_previous_mornings"]
    return [r for r in results if r.previous >= need]


def metrics(results: list[MorningResult], doc: dict) -> dict:
    """기준표의 지표와 보고용 묶음. 판정 키(`thresholds`)는 맨 위에 둔다."""
    base = doc["baseline"]
    fixed = base["fixed_buffer_minutes"]
    window = personal(results, doc)

    learning_rate = on_time_rate(r.slack for r in window)
    matched = matched_buffer(window, learning_rate, base["match_search_max_minutes"])
    learning_left = [slack_left(r.slack) for r in window]
    if matched is not None:
        matched_left = [slack_left(baseline_slack(r, matched)) for r in window]
        diffs = [b - a for a, b in zip(learning_left, matched_left)]
        positive = sum(1 for d in diffs if d > 0)
        negative = sum(1 for d in diffs if d < 0)
        ties = len(diffs) - positive - negative
        p_value = sign_test_p(positive, negative)
        slack_reduction = _reduction(sum(learning_left), sum(matched_left))
    else:
        positive = negative = ties = 0
        p_value = slack_reduction = None

    every = _summary(results, fixed, matched_buffer(
        results, on_time_rate(r.slack for r in results), base["match_search_max_minutes"]))
    in_window = _summary(window, fixed, matched)
    users = {}
    for user_case in doc["users"]:
        mine = [r for r in results if r.user == user_case["id"]]
        mine_window = [r for r in window if r.user == user_case["id"]]
        users[user_case["id"]] = {
            "all": _summary(mine, fixed, matched),
            "personal": _summary(mine_window, fixed, matched) if mine_window else None,
            "final_buffer_minutes": mine[-1].buffer_minutes if mine else None,
        }

    return {
        # 판정하는 값(`thresholds` 의 키)
        "prep_mae_global": every["prep_mae_learning"],
        "prep_mae_personal": in_window["prep_mae_learning"],
        "travel_mae_reduction": in_window["travel_mae_reduction"],
        "slack_reduction_at_matched_rate": slack_reduction,
        "slack_sign_test_p": None if p_value is None else round(p_value, 6),
        # 판정의 재료
        "mornings": len(results),
        "users": len(doc["users"]),
        "personal_mornings": len(window),
        "matched_buffer_minutes": matched,
        "sign_test": {"baseline_more_slack": positive, "personal_more_slack": negative,
                      "ties": ties},
        "all_mornings": every,
        "personal_plans": in_window,
        "per_user": users,
    }


def baseline_curve(results: list[MorningResult], doc: dict, max_minutes: int = 40) -> list[dict]:
    """버퍼 0~`max_minutes` 분의 기준선 정시율과 남은 여유(전체·개인 계획)."""
    window = personal(results, doc)
    rows = []
    for minutes in range(0, max_minutes + 1):
        rows.append({
            "buffer_minutes": minutes,
            "personal_on_time_rate": on_time_rate(baseline_slack(r, minutes) for r in window),
            "personal_slack_total": round(
                sum(slack_left(baseline_slack(r, minutes)) for r in window), 1),
            "all_on_time_rate": on_time_rate(baseline_slack(r, minutes) for r in results),
            "all_slack_total": round(
                sum(slack_left(baseline_slack(r, minutes)) for r in results), 1),
        })
    return rows


def result_rows(results: list[MorningResult], doc: dict, matched: int | None) -> list[dict]:
    """아침별 표. 기준선 두 버퍼(고정·맞춘 값)의 여유를 함께 적는다."""
    fixed = doc["baseline"]["fixed_buffer_minutes"]
    need = doc["window"]["min_previous_mornings"]
    rows = []
    for r in results:
        row = asdict(r)
        row["personal"] = r.previous >= need
        row["baseline_fixed_slack"] = baseline_slack(r, fixed)
        row["baseline_matched_slack"] = baseline_slack(r, matched) if matched is not None else None
        rows.append(row)
    return rows
