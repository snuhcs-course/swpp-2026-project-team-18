# Partly AI-generated (Claude)
"""S-6 베타 종합(AT-31, Beta Testing Plan O1–O4). 이미 있는 서버 기록만 읽는다.

S-4(`telemetry`)와 같은 규칙을 쓴다. 날짜는 **KST 발생일**이고 종료일을 포함한다. 출력은
테스터 번호(`--users` 에 적은 순서대로 T1, T2…)·ISO 주·고정된 지표 이름·숫자뿐이다.
사용자 id·이메일·닉네임·좌표·장소 이름·일정 제목은 출력하지 않고, 좌표 열은 조회하지도 않는다.

## 단위

    알람        (일정, 등록된 알람 시각 `alarm_at`) 한 쌍. 날짜는 `alarm_at` 의 KST 날짜
    아침(이동)  알람을 끈(`dismissed`) 일정 하나. 날짜는 처음 끈 알람의 `alarm_at` 날짜
    활동일      인증 요청(`ApiRequestLog`)이 한 번이라도 있는 KST 날짜

앱은 미룬 알람의 기록에도 **처음 울리기로 한 시각**을 `alarm_at` 으로 보낸다
(`AlarmLogQueue.alarmLogOf`). 그래서 미룬 뒤 다시 울린 `fired` 는 같은 알람의 두 번째
울림이고, 울림 지연은 첫 `fired` 로만 잰다.

## 예측은 결정 시점 값이다

준비·이동·버퍼·τ·카카오 원값은 `PlanRevision` 에서 읽는다. 어느 이력이 결정인지는 학습·버퍼
조정과 같은 규칙(`planning.history.decision_revisions`: 그 일정의 첫 울림 전 마지막 이력)을
그대로 쓴다. 지금 `AlarmPlan` 이나 지금 학습값으로 다시 계산하지 않는다.

정의·임계값·제외 규칙은 docs/iter5/beta-summary.md 에 같은 이름으로 적었다. 바꾸면 둘 다
바꾼다. 베타 계획 1.0 의 임계값을 여기서 바꾸지 않는다(바꾸면 계획 8절에 기록한다).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from fractions import Fraction
from math import ceil, inf
import statistics
from types import SimpleNamespace

from django.db.models import BooleanField, ExpressionWrapper, Min, Q

from apps.common.cohort import production_users
from apps.common.models import ApiRequestLog
from apps.common.telemetry import KST, percentile
from apps.events.models import Event
from apps.observations import selection
from apps.observations.models import AlarmLog, TripObservation, TripReroute
from apps.planning import buffers, history
from apps.planning.estimators import PREP_SOURCE_NOT_FROM_HOME
from apps.planning.models import AlarmPlan, PlanRevision
from apps.planning.prep_observations import (
    GPS_PREP_MAX_ACCURACY_M,
    GPS_PREP_MAX_MINUTES,
    GPS_PREP_MIN_MINUTES,
)
from apps.prediction.learning import MIN_TRAVEL_MINUTES
from apps.reports.services import MIN_BUCKET_SAMPLES, bucket_for

FIELDS = (
    "tester", "week", "objective", "metric", "group", "value", "n",
    "promised_tau", "threshold", "status",
)
ALL = "all"

# 판정 칸(`status`)의 값. 빈칸은 임계값 없이 보고만 하는 행이다.
PASS = "pass"
FAIL = "fail"
# 놓친 알람이 1건 이상: 앱 탓인지(강제 종료·전원 꺼짐 제외) 팀이 한 건씩 분류한 뒤 판정한다.
REVIEW = "review"
INSUFFICIENT = "insufficient"
NOT_MEASURED = "not_measured"

# --- O1 알람 신뢰성 ---------------------------------------------------------
# 계획 3.2: 알람 시각 뒤 60초 안에 `fired` 가 없으면 놓친 알람이다(늦게 울린 것도 포함).
FIRE_GRACE = timedelta(seconds=60)
# N2: 울림 지연 p95 ≤ 5초. 밀리초 정수로 비교해 부동소수 오차로 경계가 넘어가지 않게 한다.
RING_DELAY_P95_LIMIT_MS = 5000
# 같은 날 다른 일정 알람이 앞서 있는지 볼 때 기간 앞뒤로 더 읽는 범위.
ALARM_CONTEXT = timedelta(days=1)

# --- O2 혼자 첫 알람까지 ----------------------------------------------------
SETUP_MEDIAN_LIMIT_MIN = 10
SETUP_WINDOW = timedelta(hours=24)
SETUP_SHARE_MIN = 0.8

# --- O3 실제 사용 -----------------------------------------------------------
# "5일 중 중앙값 4일 이상" · "5일 중 3일 이상". 기간 길이가 달라도 같은 비율로 올림한다.
ACTIVE_DAYS_SHARE = Fraction(4, 5)
ALARM_MORNINGS_SHARE = Fraction(3, 5)
# 끈 알람 뒤 출발·도착이 일정 시작 + 2시간 안에 있으면 완료한 이동이다.
TRIP_DEADLINE_AFTER_START = timedelta(hours=2)
TRIP_COMPLETION_MIN = 0.7
# 마지막 이틀 중 하루라도 활동했으면 끝까지 남은 테스터다.
RETENTION_LAST_DAYS = 2
RETENTION_SHARE_MIN = 0.6

# --- O4 학습 정확도 ---------------------------------------------------------
# 최소 표본: 완료한 이동이 이보다 적은 지표는 pass/fail 대신 insufficient 다(계획 1, O4).
MIN_COMPLETED_TRIPS = 12
PREP_MAE_LIMIT_MIN = 12  # N13, 전역 모델 기준. 개인 7분은 판정하지 않는다
TRAVEL_REDUCTION_MIN = 0.2  # N14
CALIBRATION_GAP_LIMIT = 0.1  # N15, 버킷 표본 MIN_BUCKET_SAMPLES(3) 이상만
# 계획 4.4 실패 분석의 "큰 오차".
LARGE_ERROR_MINUTES = 10
# 수동 도착이 목적지에서 이만큼 넘게 떨어졌으면(거리 − 오차) 도착으로 보지 않는다.
# 앱의 도착 반경(`TripGeofence.DEFAULT_ARRIVAL_RADIUS_M`)과 같다. 거리를 안 보낸 기록은 판단하지 않는다.
MANUAL_ARRIVAL_AWAY_M = 100.0
# 울린 알람이 결정 시점 추천 알람과 이만큼 넘게 다르면 τ 약속을 채점하지 않는다.
ALARM_MATCH_TOLERANCE = timedelta(seconds=60)
# 수면 프록시의 비교 기준 버퍼. 조정 기록이 없는 사용자의 고정 버퍼다.
FIXED_BUFFER_MINUTES = buffers.DEFAULT_MINUTES

# --- 제외 사유(출력의 `group` 칸) -------------------------------------------
SKIPPED = "skipped"  # "안 감" 표시한 일정
EVENT_DELETED = "event_deleted"  # 일정이 지워져 관측과 이을 수 없다
NO_DECISION_PLAN = "no_decision_plan"  # 결정 시점 이력이 없거나 계산 실패 상태
START_CHANGED = "start_changed_after_decision"  # 결정 뒤 일정 시작을 고쳤다
MANUAL_ARRIVAL_AWAY = "manual_arrival_away"  # 목적지에서 떨어진 곳에서 누른 "도착했어요"
NO_TAU = "no_tau"
ALARM_NOT_RECOMMENDED = "alarm_not_recommended"  # 직접 정한 시각·지키던 시각 등으로 울렸다
NOT_FROM_HOME = "not_from_home"  # 집에서 준비하고 나선 아침이 아니다
NO_GPS_DEPARTURE = "no_gps_departure"
NOT_GPS = "not_gps"  # 출발이나 도착이 GPS 판정이 아니다
LOW_ACCURACY = "low_accuracy"  # fix 오차 150m 초과
NO_DISMISSAL_BEFORE_DEPARTURE = "no_dismissal_before_departure"
OUT_OF_RANGE = "out_of_range"  # 준비 1분 미만·6시간 초과, 이동 1분 미만
REROUTED = "rerouted"  # 경로를 바꿨다(이동 중·출발 전 모두)
NO_RAW_KAKAO = "no_raw_kakao"  # 결정 시점 카카오 원값이 없다

# 지표마다 사유를 이 순서로 검사하고 처음 걸린 하나만 센다.
TRIP_EXCLUSIONS = (EVENT_DELETED, SKIPPED)
ON_TIME_EXCLUSIONS = (NO_DECISION_PLAN, START_CHANGED, MANUAL_ARRIVAL_AWAY)
CALIBRATION_EXCLUSIONS = (NO_TAU, ALARM_NOT_RECOMMENDED)  # 정시율 제외에 더해서
PREP_EXCLUSIONS = (
    NO_DECISION_PLAN, NOT_FROM_HOME, NO_GPS_DEPARTURE, LOW_ACCURACY,
    NO_DISMISSAL_BEFORE_DEPARTURE, OUT_OF_RANGE,
)
TRAVEL_EXCLUSIONS = (NO_DECISION_PLAN, NOT_GPS, LOW_ACCURACY, REROUTED, NO_RAW_KAKAO, OUT_OF_RANGE)
PROXY_EXCLUSIONS = (NO_DECISION_PLAN, NO_RAW_KAKAO)

# --- 알람 하나의 결과 ---------------------------------------------------------
RANG = "rang"  # 울렸다(늦게 울린 것 포함, `late`)
MISSED = "missed"  # 시각까지 등록돼 있었는데 울린 기록이 없다
MOVED = "moved"  # 시각 전에 같은 일정의 다른 시각으로 다시 등록됐다
CANCELLED = "cancelled"  # 시각 전에 스위치 끔·"안 감"·계산 실패로 풀렸다
SUPERSEDED = "superseded"  # 하루 첫 알람 규칙으로 같은 날 더 이른 알람에 밀렸다
UNVERIFIABLE = "unverifiable"  # 일정이 지워져 등록 이력을 확인할 수 없다

_RANG_KINDS = (
    AlarmLog.Kind.FIRED, AlarmLog.Kind.SNOOZED, AlarmLog.Kind.DISMISSED, AlarmLog.Kind.SILENCED,
)
_SWITCH_KINDS = (AlarmLog.Kind.ENABLED, AlarmLog.Kind.DISABLED, AlarmLog.Kind.AUTO)


@dataclass
class Alarm:
    day: date
    status: str
    delay_ms: int | None = None
    late: bool = False
    snoozes: int = 0
    silenced: bool = False


@dataclass
class Trip:
    """알람을 끈 일정 하나. O3 완료율과 O4 지표의 단위다."""

    day: date
    excluded: str | None = None
    completed: bool = False
    on_time: bool | None = None
    on_time_excluded: str | None = None
    tau: float | None = None
    calibration_excluded: str | None = None
    # (결정 시점 예측, 실제) 분
    prep: tuple[float, float] | None = None
    prep_excluded: str | None = None
    # (결정 시점 보정 예측, 결정 시점 카카오 원값, 실제) 분
    travel: tuple[float, float, float] | None = None
    travel_excluded: str | None = None
    proxy: float | None = None
    proxy_excluded: str | None = None


@dataclass
class Tester:
    label: str
    joined: datetime
    first_scheduled: datetime | None = None
    alarms: list[Alarm] = field(default_factory=list)
    fired_days: set[date] = field(default_factory=set)
    active_days: set[date] = field(default_factory=set)
    trips: list[Trip] = field(default_factory=list)
    # (날짜, "gps" | "manual")
    arrivals: list[tuple[date, str]] = field(default_factory=list)


def week_label(day: date) -> str:
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def kst_date(when: datetime) -> date:
    return when.astimezone(KST).date()


def summary_rows(start: date, end: date, user_ids: list[int]) -> list[dict]:
    """한 직사각형 표. 표준 출력과 `--csv` 가 같은 행을 쓴다.

    `user_ids` 의 순서가 테스터 번호다. QA 접두 계정·없는 id 는 번호만 비우고 행을 내지 않는다
    (`cohort.production_users`). 다른 사용자의 기록은 어떤 행에도 들어가지 않는다.
    """
    since = datetime.combine(start, time.min, KST)
    until = datetime.combine(end + timedelta(days=1), time.min, KST)
    days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    weeks = list(dict.fromkeys(week_label(day) for day in days))

    joined = dict(production_users().filter(pk__in=user_ids).values_list("pk", "date_joined"))
    testers: dict[int, Tester] = {}
    for position, pk in enumerate(user_ids, 1):
        if pk in joined:
            testers[pk] = Tester(label=f"T{position}", joined=joined[pk])
    ids = list(testers)

    if ids:
        _collect_alarms(testers, since, until)
        _collect_activity(testers, since, until)
        _collect_arrivals(testers, since, until)

    rows: list[dict] = []
    scopes = [(tester.label, [tester]) for tester in testers.values()]
    scopes.append((ALL, list(testers.values())))
    for label, members in scopes:
        for week in [*weeks, ALL]:
            _emit(rows, label, week, members, days, since, until, cohort_size=len(user_ids))
    return rows


# ---------------------------------------------------------------------------
# 수집
# ---------------------------------------------------------------------------


def _collect_alarms(testers: dict[int, Tester], since: datetime, until: datetime) -> None:
    ids = list(testers)
    window = (since - ALARM_CONTEXT, until + ALARM_CONTEXT)
    instance_rows = list(
        AlarmLog.objects.filter(
            user_id__in=ids, kind__in=AlarmLog.APP_KINDS,
            alarm_at__gte=window[0], alarm_at__lt=window[1],
        ).order_by().values_list("user_id", "event_id", "kind", "occurred_at", "alarm_at")
    )
    event_ids = {row[1] for row in instance_rows if row[1] is not None}

    # 일정에 붙은 기록은 기간 밖 것까지 모두 본다. 나중의 `scheduled` 가 알람을 옮겼는지,
    # 스위치를 껐는지, 언제 끄고 나갔는지는 `alarm_at` 이 기간 밖인 행에도 있다.
    logs_by_event: dict[int, list[tuple]] = defaultdict(list)
    for event_id, kind, occurred_at, alarm_at in (
        AlarmLog.objects.filter(event_id__in=event_ids)
        .order_by("occurred_at", "id").values_list("event_id", "kind", "occurred_at", "alarm_at")
    ):
        logs_by_event[event_id].append((kind, occurred_at, alarm_at))

    events = {
        row["pk"]: row
        for row in Event.objects.filter(pk__in=event_ids).annotate(
            # 좌표 값은 읽지 않는다. 집 출발 여부만 DB 에서 판정한다(`Event.departs_from_home`).
            from_home=ExpressionWrapper(
                Q(origin_lat__isnull=True) | Q(origin_place__isnull=False),
                output_field=BooleanField(),
            )
        ).values("pk", "user_id", "start_at", "skipped_at", "include_prep", "alarm_enabled", "from_home")
    }
    plan_changes: dict[int, list[tuple]] = defaultdict(list)
    for event_id, computed_at, status, alarm_at in (
        PlanRevision.objects.filter(event_id__in=event_ids)
        .order_by("computed_at", "id").values_list("event_id", "computed_at", "status", "alarm_at")
    ):
        plan_changes[event_id].append((computed_at, status, alarm_at))

    # 알람 = (일정, alarm_at). 일정이 있는 알람은 일정의 전체 기록에서, 지워진 일정의 알람은
    # 사용자 기록에서 모은다(같은 행을 두 번 세지 않는다).
    instances: dict[tuple, list[tuple]] = defaultdict(list)
    for user_id, event_id, kind, occurred_at, alarm_at in instance_rows:
        if event_id is None:
            instances[(user_id, None, alarm_at)].append((kind, occurred_at))
    for event_id, logs in logs_by_event.items():
        user_id = events[event_id]["user_id"] if event_id in events else None
        if user_id not in testers:
            continue
        for kind, occurred_at, alarm_at in logs:
            if kind in AlarmLog.APP_KINDS and alarm_at is not None and window[0] <= alarm_at < window[1]:
                instances[(user_id, event_id, alarm_at)].append((kind, occurred_at))

    def last_registration(event_id, alarm_at):
        registered = [
            (occurred_at, at) for kind, occurred_at, at in logs_by_event[event_id]
            if kind == AlarmLog.Kind.SCHEDULED and occurred_at <= alarm_at
        ]
        return registered[-1] if registered else None

    def rang(rows):
        return any(kind in _RANG_KINDS for kind, _ in rows)

    # 하루 첫 알람 규칙을 보려면 다른 일정의 알람이 그 시각에 걸려 있었는지 먼저 알아야 한다.
    in_force = set()
    # 일정별로 실제 울린 알람과 그 첫 울림 시각. 제안 마감에 기기가 알람을 더 이른 시각으로
    # 다시 걸 때는 `scheduled` 기록이 없다(`AlarmScheduler.settleProposal`). 그 일정은 원래 시각
    # 전에 이미 울렸으므로 원래 시각의 알람은 옮겨진 것이다.
    rings: dict[int, list[tuple]] = defaultdict(list)
    for key, rows in instances.items():
        _user, event_id, alarm_at = key
        if event_id is None:
            continue
        registration = last_registration(event_id, alarm_at)
        if rang(rows):
            in_force.add(key)
            fired = [occurred_at for kind, occurred_at in rows if kind == AlarmLog.Kind.FIRED]
            rings[event_id].append(
                (alarm_at, min(fired or [occurred_at for kind, occurred_at in rows if kind in _RANG_KINDS]))
            )
        elif registration is not None and registration[1] == alarm_at:
            in_force.add(key)

    for key, rows in instances.items():
        user_id, event_id, alarm_at = key
        if not since <= alarm_at < until:
            continue
        alarm = Alarm(day=kst_date(alarm_at), status=MISSED)
        alarm.snoozes = sum(kind == AlarmLog.Kind.SNOOZED for kind, _ in rows)
        alarm.silenced = any(kind == AlarmLog.Kind.SILENCED for kind, _ in rows)
        fired = sorted(occurred_at for kind, occurred_at in rows if kind == AlarmLog.Kind.FIRED)
        if rang(rows):
            alarm.status = RANG
            if fired:
                delay = fired[0] - alarm_at
                alarm.delay_ms = round(delay.total_seconds() * 1000)
                alarm.late = delay > FIRE_GRACE
        elif event_id is None:
            alarm.status = UNVERIFIABLE
        else:
            alarm.status = _unfired_status(
                key, events.get(event_id), logs_by_event[event_id], plan_changes[event_id],
                last_registration(event_id, alarm_at), in_force, events, rings[event_id],
            )
        testers[user_id].alarms.append(alarm)

    _collect_trips(testers, instances, logs_by_event, events, since, until)


def _unfired_status(key, event, logs, plan_changes, registration, in_force, events, rings) -> str:
    """울린 기록이 없는 알람이 시각까지 걸려 있었는가. 앱은 알람을 풀 때 기록을 남기지 않는다.

    그래서 서버에 남은 신호로만 판단한다. 판단할 신호가 없으면 놓친 알람으로 센다(보수적).
    """
    _user, event_id, alarm_at = key
    if registration is None or registration[1] != alarm_at:
        return MOVED
    if any(other != alarm_at and ring_at <= alarm_at + FIRE_GRACE for other, ring_at in rings):
        return MOVED
    registered_at = registration[0]
    switches = [
        (occurred_at, kind) for kind, occurred_at, _at in logs
        if kind in _SWITCH_KINDS and occurred_at <= alarm_at
    ]
    after_registration = [kind for occurred_at, kind in switches if occurred_at > registered_at]
    if after_registration and after_registration[-1] == AlarmLog.Kind.DISABLED:
        return CANCELLED
    if event is not None and event["skipped_at"] is not None and event["skipped_at"] <= alarm_at:
        return CANCELLED
    changes = [status for computed_at, status, at in plan_changes if registered_at < computed_at <= alarm_at]
    if changes and changes[-1] != AlarmPlan.Status.OK:
        return CANCELLED
    if event is None:
        return MISSED

    # 하루 첫 알람 규칙: 직접 켠 알람이 아니면, 같은 날(일정 시작 KST 날짜) 더 이른 다른 일정의
    # 알람이 걸려 있을 때 앱이 이 알람을 기록 없이 풀었을 수 있다.
    if switches:
        explicit_on = switches[-1][1] == AlarmLog.Kind.ENABLED
    else:
        has_any_switch = any(kind in _SWITCH_KINDS for kind, _o, _a in logs)
        explicit_on = not has_any_switch and event["alarm_enabled"] is True
    if not explicit_on:
        day = kst_date(event["start_at"])
        for other in in_force:
            other_user, other_event, other_alarm = other
            if (
                other_user == key[0] and other_event != event_id and other_alarm < alarm_at
                and other_event in events and kst_date(events[other_event]["start_at"]) == day
            ):
                return SUPERSEDED
    return MISSED


def _collect_trips(testers, instances, logs_by_event, events, since, until) -> None:
    """알람을 끈 일정마다 이동 하나. 날짜는 처음 끈 알람의 `alarm_at` 이다."""
    units: dict[int, tuple] = {}
    for (user_id, event_id, alarm_at), rows in instances.items():
        if not since <= alarm_at < until:
            continue
        dismissals = [occurred_at for kind, occurred_at in rows if kind == AlarmLog.Kind.DISMISSED]
        if not dismissals:
            continue
        if event_id is None:
            testers[user_id].trips.append(Trip(day=kst_date(alarm_at), excluded=EVENT_DELETED))
            continue
        first = min(dismissals)
        if event_id not in units or first < units[event_id][2]:
            units[event_id] = (user_id, alarm_at, first)
    # 기간 밖 알람을 먼저 끈 일정은 그 날의 아침이다. 기간에 넣지 않는다.
    for event_id in list(units):
        earliest = min(
            (occurred_at for kind, occurred_at, _at in logs_by_event[event_id]
             if kind == AlarmLog.Kind.DISMISSED),
            default=None,
        )
        if earliest is not None and earliest < units[event_id][2]:
            del units[event_id]
    if not units:
        return

    trip_ids = [event_id for event_id in units if events[event_id]["skipped_at"] is None]
    chosen = history.decision_revisions(trip_ids)
    decisions = {
        row["event_id"]: row
        for row in PlanRevision.objects.filter(pk__in=[rev.pk for rev in chosen.values()]).values(
            "event_id", "status", "alarm_at", "prep_minutes", "travel_minutes", "buffer_minutes",
            "tau_used", "prep_source", "route_minutes_raw", "event_start_at",
        )
    }
    observations: dict[int, list] = defaultdict(list)
    for obs in (
        TripObservation.objects.filter(event_id__in=trip_ids)
        # 좌표 열(lat·lng)은 고르지 않는다.
        .only("id", "event_id", "kind", "detector", "observed_at", "accuracy_m", "distance_m", "created_at")
        .order_by("observed_at", "id")
    ):
        observations[obs.event_id].append(obs)
    rerouted = set(TripReroute.objects.filter(event_id__in=trip_ids).values_list("event_id", flat=True))

    for event_id, (user_id, alarm_at, first_dismissal) in units.items():
        event = events[event_id]
        trip = Trip(day=kst_date(alarm_at))
        if event["skipped_at"] is not None:
            trip.excluded = SKIPPED
        else:
            dismissals = [
                occurred_at for kind, occurred_at, _at in logs_by_event[event_id]
                if kind == AlarmLog.Kind.DISMISSED
            ]
            _evaluate_trip(
                trip, event, decisions.get(event_id), observations[event_id], dismissals,
                rung_alarm_at=alarm_at, first_dismissal=first_dismissal,
                rerouted=event_id in rerouted,
            )
        testers[user_id].trips.append(trip)


def _evaluate_trip(trip, event, decision, observations, dismissals, *, rung_alarm_at,
                   first_dismissal, rerouted) -> None:
    start = event["start_at"]
    holder = SimpleNamespace(start_at=start)
    depart = selection.representative(observations, TripObservation.Kind.DEPART, holder)
    arrive = selection.representative(observations, TripObservation.Kind.ARRIVE, holder)
    ok = (
        decision is not None and decision["status"] == AlarmPlan.Status.OK
        and all(decision[name] is not None for name in (
            "alarm_at", "prep_minutes", "travel_minutes", "buffer_minutes", "event_start_at",
        ))
    )
    raw = decision["route_minutes_raw"] if ok else None

    # AT-31 프록시는 끈 아침 전부에서 본다(이동 기록과 무관하게 알람 시각만 비교한다).
    if not ok:
        trip.proxy_excluded = NO_DECISION_PLAN
    elif not raw:
        trip.proxy_excluded = NO_RAW_KAKAO
    else:
        trip.proxy = float(raw + FIXED_BUFFER_MINUTES - decision["travel_minutes"] - decision["buffer_minutes"])

    trip.completed = bool(
        depart is not None and arrive is not None
        and depart.observed_at >= first_dismissal
        and arrive.observed_at >= depart.observed_at
        and arrive.observed_at <= start + TRIP_DEADLINE_AFTER_START
    )
    if not trip.completed:
        return

    gps = TripObservation.Detector.GPS
    # 정시율·캘리브레이션
    if not ok:
        trip.on_time_excluded = NO_DECISION_PLAN
    elif decision["event_start_at"] != start:
        trip.on_time_excluded = START_CHANGED
    elif (
        arrive.detector != gps and arrive.distance_m is not None
        and arrive.distance_m - (arrive.accuracy_m or 0.0) > MANUAL_ARRIVAL_AWAY_M
    ):
        trip.on_time_excluded = MANUAL_ARRIVAL_AWAY
    else:
        trip.on_time = arrive.observed_at <= decision["event_start_at"]
        trip.tau = decision["tau_used"]
        if trip.tau is None:
            trip.calibration_excluded = NO_TAU
        elif abs(rung_alarm_at - decision["alarm_at"]) > ALARM_MATCH_TOLERANCE:
            trip.calibration_excluded = ALARM_NOT_RECOMMENDED

    # 준비: 그 일정의 첫 GPS 출발 − 그 전 마지막 알람 끄기(`prep_observations.gps_prep_by_event`)
    if not ok:
        trip.prep_excluded = NO_DECISION_PLAN
    elif (
        decision["prep_source"] == PREP_SOURCE_NOT_FROM_HOME
        or not event["from_home"] or event["include_prep"] is False
    ):
        trip.prep_excluded = NOT_FROM_HOME
    elif depart.detector != gps:
        trip.prep_excluded = NO_GPS_DEPARTURE
    elif depart.accuracy_m is None or depart.accuracy_m > GPS_PREP_MAX_ACCURACY_M:
        trip.prep_excluded = LOW_ACCURACY
    else:
        before = [at for at in dismissals if at <= depart.observed_at]
        if not before:
            trip.prep_excluded = NO_DISMISSAL_BEFORE_DEPARTURE
        else:
            minutes = (depart.observed_at - max(before)).total_seconds() / 60
            if not GPS_PREP_MIN_MINUTES <= minutes <= GPS_PREP_MAX_MINUTES:
                trip.prep_excluded = OUT_OF_RANGE
            else:
                trip.prep = (float(decision["prep_minutes"]), minutes)

    # 이동: GPS 출발 → GPS 도착. 학습(`prediction.learning`)과 같은 관측만 쓴다.
    if not ok:
        trip.travel_excluded = NO_DECISION_PLAN
    elif depart.detector != gps or arrive.detector != gps:
        trip.travel_excluded = NOT_GPS
    elif any(obs.accuracy_m is None or obs.accuracy_m > GPS_PREP_MAX_ACCURACY_M for obs in (depart, arrive)):
        trip.travel_excluded = LOW_ACCURACY
    elif rerouted:
        trip.travel_excluded = REROUTED
    elif not raw:
        trip.travel_excluded = NO_RAW_KAKAO
    else:
        minutes = (arrive.observed_at - depart.observed_at).total_seconds() / 60
        if minutes < MIN_TRAVEL_MINUTES:
            trip.travel_excluded = OUT_OF_RANGE
        else:
            trip.travel = (float(decision["travel_minutes"]), float(raw), minutes)


def _collect_activity(testers: dict[int, Tester], since: datetime, until: datetime) -> None:
    ids = list(testers)
    # 메타데이터 열만 고른다. 요청 본문·쿼리는 읽지 않는다.
    for user_id, created_at in ApiRequestLog.objects.filter(
        user_id__in=ids, created_at__gte=since, created_at__lt=until,
    ).order_by().values_list("user_id", "created_at").iterator(chunk_size=2000):
        testers[user_id].active_days.add(kst_date(created_at))
    for user_id, occurred_at in AlarmLog.objects.filter(
        user_id__in=ids, kind=AlarmLog.Kind.FIRED, occurred_at__gte=since, occurred_at__lt=until,
    ).order_by().values_list("user_id", "occurred_at"):
        testers[user_id].fired_days.add(kst_date(occurred_at))
    for user_id, first in (
        AlarmLog.objects.filter(user_id__in=ids, kind=AlarmLog.Kind.SCHEDULED)
        .values("user_id").annotate(first=Min("occurred_at")).values_list("user_id", "first")
    ):
        testers[user_id].first_scheduled = first


def _collect_arrivals(testers: dict[int, Tester], since: datetime, until: datetime) -> None:
    """도착 기록이 있는 일정마다 하나. GPS 도착이 하나라도 있으면 GPS, 없으면 버튼이다."""
    found: dict[int, list] = {}
    for user_id, event_id, detector, observed_at in TripObservation.objects.filter(
        user_id__in=list(testers), kind=TripObservation.Kind.ARRIVE,
        event__skipped_at__isnull=True,
        observed_at__gte=since - ALARM_CONTEXT, observed_at__lt=until + ALARM_CONTEXT,
    ).order_by().values_list("user_id", "event_id", "detector", "observed_at"):
        entry = found.setdefault(event_id, [user_id, observed_at, set()])
        entry[1] = min(entry[1], observed_at)
        entry[2].add(detector)
    for user_id, first, detectors in found.values():
        if since <= first < until:
            kind = "gps" if TripObservation.Detector.GPS in detectors else "manual"
            testers[user_id].arrivals.append((kst_date(first), kind))


# ---------------------------------------------------------------------------
# 출력
# ---------------------------------------------------------------------------


def _num(value, digits):
    return "" if value is None else round(float(value), digits)


def _ratio(part, whole):
    return round(part / whole, 4) if whole else None


def _mean(values):
    return statistics.fmean(values) if values else None


def _o4_status(n, ok=None):
    """최소 표본 규칙. 완료한 이동 12건 미만이면 값과 관계없이 insufficient 다."""
    if n < MIN_COMPLETED_TRIPS:
        return INSUFFICIENT
    if ok is None:
        return ""
    return PASS if ok else FAIL


def _emit(rows, label, week, members, days, since, until, *, cohort_size) -> None:
    cohort = label == ALL
    whole = week == ALL
    judged = cohort and whole  # O2·O3 의 코호트 임계값은 전체 기간·전체 테스터 행에서만 판정한다

    def inside(day):
        return whole or week_label(day) == week

    def row(objective, metric, value="", *, group="", n="", tau="", threshold="", status=""):
        rows.append({
            "tester": label, "week": week, "objective": objective, "metric": metric,
            "group": group, "value": "" if value is None else value, "n": n,
            "promised_tau": tau, "threshold": threshold, "status": status,
        })

    def excluded(objective, metric, reasons, codes):
        counts = Counter(reasons)
        for code in codes:
            if counts[code]:
                row(objective, metric, counts[code], group=code)

    scope_days = [day for day in days if inside(day)]
    if judged:
        row("cohort", "testers_listed", cohort_size)
        row("cohort", "testers_measured", len(members))

    # O1 --------------------------------------------------------------------
    alarms = [alarm for tester in members for alarm in tester.alarms if inside(alarm.day)]
    status_counts = Counter(alarm.status for alarm in alarms)
    late = sum(alarm.late for alarm in alarms)
    in_force = status_counts[RANG] + status_counts[MISSED]
    missed = status_counts[MISSED] + late
    row("O1", "alarms_in_force", in_force)
    row("O1", "alarms_rang", status_counts[RANG], n=in_force)
    row("O1", "alarms_missed", missed, n=in_force, threshold="0",
        status=NOT_MEASURED if not in_force else (PASS if missed == 0 else REVIEW))
    row("O1", "alarms_missed_no_ring", status_counts[MISSED], n=in_force)
    row("O1", "alarms_missed_late_ring", late, n=in_force)
    for code, metric in ((MOVED, "alarms_moved_before_time"), (CANCELLED, "alarms_cancelled_before_time"),
                         (SUPERSEDED, "alarms_superseded_same_day"), (UNVERIFIABLE, "alarms_unverifiable")):
        row("O1", metric, status_counts[code])
    delays = Counter(alarm.delay_ms for alarm in alarms if alarm.delay_ms is not None)
    delay_n = sum(delays.values())
    p50 = percentile(delays, .5) if delay_n else None
    p95 = percentile(delays, .95) if delay_n else None
    row("O1", "ring_delay_p50_s", _num(p50 / 1000 if delay_n else None, 3), n=delay_n)
    row("O1", "ring_delay_p95_s", _num(p95 / 1000 if delay_n else None, 3), n=delay_n,
        threshold="<=5", status=(PASS if p95 <= RING_DELAY_P95_LIMIT_MS else FAIL) if delay_n else NOT_MEASURED)
    row("O1", "alarms_silenced", sum(alarm.silenced for alarm in alarms), n=status_counts[RANG])

    # O2: 가입은 한 번이라 전체 기간 행만 낸다 -------------------------------
    if whole:
        setup = []  # 기간 안에 가입한 테스터의 (분 | inf)
        for tester in members:
            if not since <= tester.joined < until:
                if not cohort:
                    row("O2", "minutes_to_first_alarm", group="joined_outside_period", status=NOT_MEASURED)
                    row("O2", "alarm_within_24h", group="joined_outside_period", status=NOT_MEASURED)
                continue
            if tester.first_scheduled is None:
                minutes = inf
            else:
                minutes = (tester.first_scheduled - tester.joined).total_seconds() / 60
            setup.append(minutes)
            if not cohort:
                if minutes == inf:
                    row("O2", "minutes_to_first_alarm", group="no_scheduled_alarm", status=NOT_MEASURED)
                else:
                    row("O2", "minutes_to_first_alarm", _num(minutes, 2))
                row("O2", "alarm_within_24h", int(minutes <= SETUP_WINDOW.total_seconds() / 60))
        if cohort:
            median = statistics.median(setup) if setup else None
            row("O2", "minutes_to_first_alarm", _num(None if median == inf else median, 2),
                n=len(setup), threshold=f"<={SETUP_MEDIAN_LIMIT_MIN}",
                status=NOT_MEASURED if not setup else (PASS if median <= SETUP_MEDIAN_LIMIT_MIN else FAIL))
            within = sum(minutes <= SETUP_WINDOW.total_seconds() / 60 for minutes in setup)
            share = _ratio(within, len(setup))
            row("O2", "alarm_within_24h", share, n=len(setup), threshold=f">={SETUP_SHARE_MIN}",
                status=NOT_MEASURED if not setup else (PASS if share >= SETUP_SHARE_MIN else FAIL))

    # O3 --------------------------------------------------------------------
    for metric, attribute, share in (("active_days", "active_days", ACTIVE_DAYS_SHARE),
                                     ("alarm_mornings", "fired_days", ALARM_MORNINGS_SHARE)):
        values = [sum(inside(day) for day in getattr(tester, attribute)) for tester in members]
        if not cohort:
            row("O3", metric, values[0], n=len(scope_days))
        else:
            required = ceil(share * len(days))
            median = statistics.median(values) if values else None
            row("O3", metric, _num(median, 1), n=len(values),
                threshold=f">={required}" if judged else "",
                status=(NOT_MEASURED if not values else (PASS if median >= required else FAIL)) if judged else "")
    if whole:
        last_days = set(days[-RETENTION_LAST_DAYS:])
        retained = [int(bool(tester.active_days & last_days)) for tester in members]
        if not cohort:
            row("O3", "retention_to_end", retained[0])
        else:
            share = _ratio(sum(retained), len(retained))
            row("O3", "retention_to_end", share, n=len(retained), threshold=f">={RETENTION_SHARE_MIN}",
                status=NOT_MEASURED if not retained else (PASS if share >= RETENTION_SHARE_MIN else FAIL))

    trips = [trip for tester in members for trip in tester.trips if inside(trip.day)]
    units = [trip for trip in trips if trip.excluded is None]
    completed = [trip for trip in units if trip.completed]
    row("O3", "trips_dismissed", len(units))
    completion = _ratio(len(completed), len(units))
    row("O3", "trip_completion_rate", completion, n=len(units),
        threshold=f">={TRIP_COMPLETION_MIN}" if judged else "",
        status=(NOT_MEASURED if not units else (PASS if completion >= TRIP_COMPLETION_MIN else FAIL))
        if judged else "")
    excluded("O3", "trips_excluded", [trip.excluded for trip in trips], TRIP_EXCLUSIONS)
    arrivals = [kind for tester in members for day, kind in tester.arrivals if inside(day)]
    manual = arrivals.count("manual")
    row("O3", "arrivals_gps", len(arrivals) - manual)
    row("O3", "arrivals_manual", manual)
    row("O3", "arrivals_manual_share", _ratio(manual, len(arrivals)), n=len(arrivals))

    # O4 · AT-31 --------------------------------------------------------------
    row("O4", "trips_completed", len(completed))
    scored = [trip for trip in completed if trip.on_time is not None]
    taus = [trip.tau for trip in scored if trip.tau is not None]
    row("O4", "on_time_rate", _ratio(sum(trip.on_time for trip in scored), len(scored)), n=len(scored),
        tau=_num(_mean(taus), 3), status=_o4_status(len(scored)))
    excluded("O4", "on_time_excluded", [trip.on_time_excluded for trip in completed], ON_TIME_EXCLUSIONS)
    row("O4", "snoozes", sum(alarm.snoozes for alarm in alarms), n=status_counts[RANG])

    preps = [trip.prep for trip in completed if trip.prep is not None]
    prep_mae = _mean([abs(observed - predicted) for predicted, observed in preps])
    prep_mae = _num(prep_mae, 2)
    row("O4", "prep_mae_min", prep_mae, n=len(preps), threshold=f"<={PREP_MAE_LIMIT_MIN}",
        status=_o4_status(len(preps), None if prep_mae == "" else prep_mae <= PREP_MAE_LIMIT_MIN))
    row("O4", "prep_bias_min", _num(_mean([observed - predicted for predicted, observed in preps]), 2),
        n=len(preps), status=_o4_status(len(preps)))
    row("O4", "prep_large_errors",
        sum(abs(observed - predicted) > LARGE_ERROR_MINUTES for predicted, observed in preps), n=len(preps))
    excluded("O4", "prep_excluded", [trip.prep_excluded for trip in completed], PREP_EXCLUSIONS)

    travels = [trip.travel for trip in completed if trip.travel is not None]
    corrected = _mean([abs(observed - predicted) for predicted, _raw, observed in travels])
    raw = _mean([abs(observed - raw_minutes) for _p, raw_minutes, observed in travels])
    reduction = _num(1 - corrected / raw, 4) if travels and raw else ""
    status = _o4_status(len(travels))
    row("O4", "travel_mae_corrected_min", _num(corrected, 2), n=len(travels), status=status)
    row("O4", "travel_mae_raw_min", _num(raw, 2), n=len(travels), status=status)
    row("O4", "travel_mae_reduction", reduction, n=len(travels), threshold=f">={TRAVEL_REDUCTION_MIN}",
        status=_o4_status(len(travels), None if reduction == "" else reduction >= TRAVEL_REDUCTION_MIN))
    row("O4", "travel_bias_corrected_min",
        _num(_mean([observed - predicted for predicted, _raw, observed in travels]), 2),
        n=len(travels), status=status)
    row("O4", "travel_bias_raw_min",
        _num(_mean([observed - raw_minutes for _p, raw_minutes, observed in travels]), 2),
        n=len(travels), status=status)
    row("O4", "travel_large_errors",
        sum(abs(observed - predicted) > LARGE_ERROR_MINUTES for predicted, _raw, observed in travels),
        n=len(travels))
    excluded("O4", "travel_excluded", [trip.travel_excluded for trip in completed], TRAVEL_EXCLUSIONS)

    # 캘리브레이션: τ 0.05 구간(`reports.services.bucket_for`). 3건 미만 구간은 값을 비운다.
    calibrated = [trip for trip in scored if trip.calibration_excluded is None]
    buckets: dict[tuple, list] = defaultdict(list)
    for trip in calibrated:
        buckets[bucket_for(trip.tau)].append(trip)
    for (lower, upper), bucket_trips in sorted(buckets.items()):
        group = f"{lower:.2f}-{upper:.2f}"
        n = len(bucket_trips)
        promised = _mean([trip.tau for trip in bucket_trips])
        reliable = n >= MIN_BUCKET_SAMPLES
        rate = _ratio(sum(trip.on_time for trip in bucket_trips), n) if reliable else None
        gap = _num(rate - promised, 4) if reliable else None
        row("O4", "calibration_on_time_rate", rate, group=group, n=n, tau=_num(promised, 3))
        enough = reliable and len(calibrated) >= MIN_COMPLETED_TRIPS
        row("O4", "calibration_gap", gap, group=group, n=n, tau=_num(promised, 3),
            threshold=f"|gap|<={CALIBRATION_GAP_LIMIT}",
            status=(PASS if abs(gap) <= CALIBRATION_GAP_LIMIT else FAIL) if enough else INSUFFICIENT)
    excluded("O4", "calibration_excluded", [trip.calibration_excluded for trip in scored],
             CALIBRATION_EXCLUSIONS)

    # 수면 시간은 서버 기록으로 잴 수 없다. 이름에 proxy 를 붙인 알람 시각 비교만 낸다(문서 참고).
    proxies = [trip.proxy for trip in units if trip.proxy is not None]
    row("AT-31", "proxy_alarm_shift_vs_fixed_min", _num(_mean(proxies), 2), n=len(proxies),
        status=_o4_status(len(proxies)))
    excluded("AT-31", "proxy_excluded", [trip.proxy_excluded for trip in units], PROXY_EXCLUSIONS)
