# Partly AI-generated (Claude)
"""S-6 베타 종합: KST 경계, 코호트·QA 제외, 놓친 알람 정의, 울림 지연 분위수, 결정 시점 예측,
최소 표본 규칙, 제외 규칙, 표준 출력 = CSV, 개인정보 없음."""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
import io
from itertools import count
from types import SimpleNamespace

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
import pytest

from apps.common.beta_summary import FIELDS, MIN_COMPLETED_TRIPS, summary_rows
from apps.common.models import ApiRequestLog
from apps.common.telemetry import KST
from apps.events.models import Event, Place
from apps.observations.models import AlarmLog, TripObservation, TripReroute
from apps.planning.models import PlanRevision

pytestmark = pytest.mark.django_db
START = date(2026, 12, 7)
END = date(2026, 12, 11)
MIDNIGHT = datetime(2026, 12, 7, tzinfo=KST)
_sequence = count()


@pytest.fixture
def make_user(django_user_model):
    def make(*, email=None, joined=None, nickname="Beta participant"):
        return django_user_model.objects.create_user(
            email=email or f"beta-{next(_sequence)}@example.test", password="test-password",
            nickname=nickname, date_joined=joined or MIDNIGHT - timedelta(days=10),
        )
    return make


def log(user, event, kind, when, alarm_at, **extra):
    return AlarmLog.objects.create(
        user=user, event=event, kind=kind, occurred_at=when, alarm_at=alarm_at,
        client_uuid=f"alarm-{next(_sequence)}", **extra,
    )


def observe(user, event, kind, when, *, detector="gps", accuracy=20.0, distance=10.0):
    row = TripObservation.objects.create(
        user=user, event=event, kind=kind, detector=detector, observed_at=when,
        accuracy_m=accuracy, distance_m=distance, client_uuid=f"trip-{next(_sequence)}",
    )
    # 업로드는 관측 뒤다. 미래 시각의 수동 판정은 기기 시계 오류로 버린다(`selection.usable_manual`).
    TripObservation.objects.filter(pk=row.pk).update(created_at=when + timedelta(minutes=1))
    return row


def request(user, when):
    row = ApiRequestLog.objects.create(user=user, method="GET", route="api/events",
                                       status_code=200, duration_ms=10)
    ApiRequestLog.objects.filter(pk=row.pk).update(created_at=when)


def revise(event, computed_at, *, alarm_at, prep=30, travel=40, buffer=5, tau=0.9, raw=38,
           status="ok", start=None):
    start = start or event.start_at
    ok = status == "ok"
    return PlanRevision.objects.create(
        user=event.user, event=event, computed_at=computed_at, status=status,
        alarm_at=alarm_at if ok else None,
        depart_by=start - timedelta(minutes=buffer + travel) if ok else None,
        arrive_at=start - timedelta(minutes=buffer) if ok else None,
        prep_minutes=prep if ok else None, travel_minutes=travel if ok else None,
        buffer_minutes=buffer if ok else None, tau_used=tau if ok else None,
        route_minutes_raw=raw if ok else None, event_start_at=start, prep_source="declared",
    )


def morning(user, day, *, prep=30, travel=40, buffer=5, raw=38, tau=0.9, delay_s=2,
            prep_actual=30, travel_actual=40, arrive_detector="gps", arrive_distance=10.0,
            depart_accuracy=20.0, rung_shift=timedelta(0), observations=True, **event_fields):
    """결정 이력 → 등록 → 울림 → 끄기 → GPS 출발 → 도착. 실제 준비는 끈 시각부터 센다."""
    start = MIDNIGHT + timedelta(days=day, hours=9)
    planned = start - timedelta(minutes=prep + travel + buffer)
    event = Event.objects.create(user=user, title="Private morning", start_at=start, **event_fields)
    revise(event, planned - timedelta(hours=8), alarm_at=planned, prep=prep, travel=travel,
           buffer=buffer, tau=tau, raw=raw)
    alarm_at = planned + rung_shift  # 직접 정한 시각 등으로 추천과 다르게 울린 경우
    log(user, event, "scheduled", planned - timedelta(hours=8), alarm_at)
    fired = alarm_at + timedelta(seconds=delay_s)
    log(user, event, "fired", fired, alarm_at)
    dismissed = fired + timedelta(seconds=30)
    log(user, event, "dismissed", dismissed, alarm_at)
    depart = dismissed + timedelta(minutes=prep_actual)
    if observations:
        observe(user, event, "depart", depart, accuracy=depart_accuracy)
        observe(user, event, "arrive", depart + timedelta(minutes=travel_actual),
                detector=arrive_detector, distance=arrive_distance)
    return SimpleNamespace(event=event, alarm_at=alarm_at, start=start, depart=depart,
                           dismissed=dismissed)


def cell(rows, metric, *, tester="all", week="all", group=""):
    matches = [row for row in rows if row["tester"] == tester and row["week"] == week
               and row["metric"] == metric and row["group"] == group]
    assert len(matches) == 1, (metric, tester, week, group, matches)
    return matches[0]


def has(rows, metric, *, tester="all", week="all", group=""):
    return any(row["tester"] == tester and row["week"] == week and row["metric"] == metric
               and row["group"] == group for row in rows)


def command(*args, start=START, end=END):
    out = io.StringIO()
    call_command("beta_summary", "--from", start.isoformat(), "--to", end.isoformat(), *args, stdout=out)
    return out.getvalue()


def test_kst_midnight_boundaries_inclusive_end_and_iso_weeks(make_user, settings):
    # 서버 기본 시간대가 달라도 KST 날짜 규칙을 지킨다.
    settings.TIME_ZONE = "UTC"
    user = make_user()
    upper = MIDNIGHT + timedelta(days=5)  # 12-12 00:00 KST, 종료일 다음 날
    for when in (MIDNIGHT - timedelta(microseconds=1), MIDNIGHT,
                 upper - timedelta(microseconds=1), upper):
        event = Event.objects.create(user=user, title="Boundary", start_at=when + timedelta(hours=2))
        log(user, event, "scheduled", when - timedelta(hours=5), when)
        log(user, event, "fired", when + timedelta(seconds=1), when)
        request(user, when.astimezone(timezone.utc))

    rows = summary_rows(START, END, [user.pk])
    assert cell(rows, "alarms_in_force")["value"] == 2
    assert cell(rows, "alarms_in_force", tester="T1", week="2026-W50")["value"] == 2
    assert cell(rows, "active_days", tester="T1")["value"] == 2
    assert {row["week"] for row in rows} == {"2026-W50", "all"}

    # 일요일(12-06, W49)과 월요일(12-07, W50)은 다른 ISO 주다.
    rows = summary_rows(date(2026, 12, 6), START, [user.pk])
    assert cell(rows, "alarms_in_force", tester="T1", week="2026-W49")["value"] == 1
    assert cell(rows, "alarms_in_force", tester="T1", week="2026-W50")["value"] == 1
    assert cell(rows, "alarms_in_force", tester="T1")["value"] == 2
    assert cell(rows, "active_days", tester="T1")["value"] == 2
    assert cell(rows, "active_days", tester="T1", week="2026-W49")["n"] == 1


@pytest.mark.parametrize("email", ["qa-ui-beta@example.test", "QA_beta@example.test",
                                   "depcheck_beta@example.test"])
def test_testers_numbered_in_given_order_and_qa_excluded_even_if_listed(email, make_user):
    first, qa, second, outsider = make_user(), make_user(email=email), make_user(), make_user()
    for owner, alarms in ((first, 1), (qa, 5), (second, 2), (outsider, 7)):
        for day in range(alarms):
            morning(owner, day % 5, observations=False)

    rows = list(csv.DictReader(io.StringIO(command("--users", f"{second.pk},{qa.pk},{first.pk}"))))
    assert {row["tester"] for row in rows} == {"T1", "T3", "all"}
    assert cell(rows, "alarms_in_force", tester="T1")["value"] == "2"
    assert cell(rows, "alarms_in_force", tester="T3")["value"] == "1"
    assert cell(rows, "alarms_in_force")["value"] == "3"
    assert cell(rows, "testers_listed")["value"] == "3"
    assert cell(rows, "testers_measured")["value"] == "2"

    # QA 계정만 넣으면 테스터 행 없이 빈 코호트 행만 남는다.
    only_qa = summary_rows(START, END, [qa.pk])
    assert {row["tester"] for row in only_qa} == {"all"}
    assert cell(only_qa, "alarms_in_force")["value"] == 0
    assert cell(only_qa, "active_days")["status"] == "not_measured"


def test_missed_alarm_definition_and_excused_alarms(make_user):
    user = make_user()

    def day_event(day, *, start_hour=9, **fields):
        start = MIDNIGHT + timedelta(days=day, hours=start_hour)
        event = Event.objects.create(user=user, title="Alarm case", start_at=start, **fields)
        return event, start - timedelta(minutes=75)

    def evening(day, hour=20):
        return MIDNIGHT + timedelta(days=day - 1, hours=hour)

    # A 2초 뒤 울림 → 울림
    event, at = day_event(0)
    log(user, event, "scheduled", evening(0), at)
    log(user, event, "fired", at + timedelta(seconds=2), at)
    # B 61초 뒤 울림 → 울렸지만 놓친 알람(늦게 울림)
    event, at = day_event(1)
    log(user, event, "scheduled", evening(1), at)
    log(user, event, "fired", at + timedelta(seconds=61), at)
    # C 시각 전에 다른 시각으로 다시 등록 → 옮긴 알람은 놓친 것이 아니다. 새 시각은 울림
    event, at = day_event(2)
    moved_to = at + timedelta(minutes=30)
    log(user, event, "scheduled", evening(2), at)
    log(user, event, "scheduled", evening(2, 22), moved_to)
    log(user, event, "fired", moved_to + timedelta(seconds=1), moved_to)
    # D 시각까지 걸려 있었는데 울린 기록이 없다 → 놓침
    event, at = day_event(3)
    log(user, event, "scheduled", evening(3), at)
    # E 시각 전에 스위치를 껐다 → 풀린 알람
    event, at = day_event(4)
    log(user, event, "scheduled", evening(4), at)
    log(user, event, "disabled", evening(4, 21), at, source="server")
    # F 시각 전에 "안 감" → 풀린 알람
    event, at = day_event(5, skipped_at=MIDNIGHT + timedelta(days=5, hours=6))
    log(user, event, "scheduled", evening(5), at)
    # G 시각이 지난 뒤에야 다시 등록 → 옮긴 것이 아니라 놓침. 새 시각은 울림
    event, at = day_event(6)
    later = at + timedelta(hours=2)
    log(user, event, "scheduled", evening(6), at)
    log(user, event, "scheduled", at + timedelta(minutes=10), later)
    log(user, event, "fired", later + timedelta(seconds=1), later)
    # H 같은 날 더 이른 일정의 알람이 나중에 생겼다(하루 첫 알람 규칙) → 밀린 알람
    late_event, late_at = day_event(7, start_hour=10)
    log(user, late_event, "scheduled", evening(7), late_at)
    early_event, early_at = day_event(7, start_hour=8)
    log(user, early_event, "scheduled", evening(7, 21), early_at)
    log(user, early_event, "fired", early_at + timedelta(seconds=1), early_at)
    # K 같은 상황이지만 사용자가 직접 켠 알람 → 놓침
    late_event, late_at = day_event(8, start_hour=10)
    log(user, late_event, "scheduled", evening(8), late_at)
    log(user, late_event, "enabled", evening(8, 20) + timedelta(minutes=30), late_at, source="server")
    early_event, early_at = day_event(8, start_hour=8)
    log(user, early_event, "scheduled", evening(8, 21), early_at)
    log(user, early_event, "fired", early_at + timedelta(seconds=1), early_at)
    # I 일정이 지워져 등록 이력을 확인할 수 없다
    at = MIDNIGHT + timedelta(days=9, hours=7)
    log(user, None, "scheduled", evening(9), at)
    # J 등록 뒤 계산 실패(알람 없는 계획) → 풀린 알람
    event, at = day_event(10)
    log(user, event, "scheduled", evening(10), at)
    revise(event, evening(10, 23), alarm_at=None, status="route_failed")
    # L 제안 마감에 기기가 더 이른 시각으로 다시 걸었다(`scheduled` 기록 없음) → 옮긴 알람. 이른 시각은 울림
    event, at = day_event(11)
    earlier = at - timedelta(minutes=15)
    log(user, event, "scheduled", evening(11), at)
    log(user, event, "fired", earlier + timedelta(seconds=1), earlier)

    rows = summary_rows(START, START + timedelta(days=13), [user.pk])
    values = {metric: cell(rows, metric, tester="T1")["value"] for metric in (
        "alarms_in_force", "alarms_rang", "alarms_missed", "alarms_missed_no_ring",
        "alarms_missed_late_ring", "alarms_moved_before_time", "alarms_cancelled_before_time",
        "alarms_superseded_same_day", "alarms_unverifiable",
    )}
    assert values == {
        "alarms_in_force": 10, "alarms_rang": 7, "alarms_missed": 4, "alarms_missed_no_ring": 3,
        "alarms_missed_late_ring": 1, "alarms_moved_before_time": 2,
        "alarms_cancelled_before_time": 3, "alarms_superseded_same_day": 1, "alarms_unverifiable": 1,
    }
    missed = cell(rows, "alarms_missed")
    assert (missed["n"], missed["threshold"], missed["status"]) == (10, "0", "review")
    # 첫 주(12-07~13)에는 A–K 가 있고 I·J·L 은 둘째 주다.
    assert cell(rows, "alarms_unverifiable", week="2026-W51")["value"] == 1
    assert cell(rows, "alarms_cancelled_before_time", week="2026-W51")["value"] == 1
    assert cell(rows, "alarms_moved_before_time", week="2026-W51")["value"] == 1


def test_missed_status_passes_only_with_alarms_and_no_miss(make_user):
    user = make_user()
    morning(user, 0, observations=False)
    rows = summary_rows(START, END, [user.pk])
    assert cell(rows, "alarms_missed")["status"] == "pass"
    empty = summary_rows(START, END, [make_user().pk])
    assert cell(empty, "alarms_missed")["status"] == "not_measured"


def test_ring_delay_uses_first_fire_and_exact_percentiles(make_user):
    steady, borderline = make_user(), make_user()
    for day, delay_ms in enumerate((1000, 2000, 3000, 4000, 5000)):
        trip = morning(steady, day, delay_s=delay_ms / 1000, observations=False)
        if day == 0:
            # 미룬 뒤 다시 울린 `fired` 도 처음 알람 시각을 보낸다. 지연은 첫 울림으로만 잰다.
            log(steady, trip.event, "snoozed", trip.alarm_at + timedelta(seconds=40), trip.alarm_at,
                snooze_minutes=9)
            log(steady, trip.event, "fired", trip.alarm_at + timedelta(minutes=9, seconds=41),
                trip.alarm_at)
    for day, delay_ms in enumerate((5000, 5001)):
        morning(borderline, day, delay_s=delay_ms / 1000, observations=False)

    rows = summary_rows(START, END, [steady.pk, borderline.pk])
    p50, p95 = cell(rows, "ring_delay_p50_s", tester="T1"), cell(rows, "ring_delay_p95_s", tester="T1")
    assert (p50["value"], p95["value"], p95["n"], p95["status"]) == (3.0, 4.8, 5, "pass")
    assert cell(rows, "snoozes", tester="T1")["value"] == 1
    assert cell(rows, "alarms_missed", tester="T1")["value"] == 0
    # 5,000ms 와 5,001ms 의 p95 는 5,000.95ms 다. 반올림한 표시값이 아니라 정수 ms 로 판정한다.
    edge = cell(rows, "ring_delay_p95_s", tester="T2")
    assert (edge["value"], edge["status"]) == (5.001, "fail")
    pooled = cell(rows, "ring_delay_p95_s")
    assert (pooled["value"], pooled["n"], pooled["status"]) == (5.001, 7, "fail")
    assert cell(rows, "ring_delay_p50_s")["value"] == 4.0


def test_trip_completion_arrival_share_and_skipped_exclusion(make_user):
    user = make_user()
    morning(user, 0)  # 완료
    morning(user, 1, arrive_detector="manual")  # 버튼 도착도 완료
    late = morning(user, 2, observations=False)  # 시작 + 2시간 뒤 도착 → 미완료
    observe(user, late.event, "depart", late.depart)
    observe(user, late.event, "arrive", late.start + timedelta(hours=2, minutes=1))
    early = morning(user, 3, observations=False)  # 끄기 전에 나섰다 → 미완료
    observe(user, early.event, "depart", early.dismissed - timedelta(minutes=1))
    observe(user, early.event, "arrive", early.dismissed + timedelta(minutes=30))
    morning(user, 4, observations=False)  # 기록 없음 → 미완료
    morning(user, 4, skipped_at=MIDNIGHT + timedelta(days=4, hours=10))  # 안 감 → 분모에서 뺀다

    rows = summary_rows(START, END, [user.pk])
    completion = cell(rows, "trip_completion_rate")
    assert (completion["value"], completion["n"], completion["threshold"], completion["status"]) == (
        0.4, 5, ">=0.7", "fail")
    assert cell(rows, "trip_completion_rate", tester="T1")["status"] == ""
    assert cell(rows, "trips_excluded", group="skipped")["value"] == 1
    assert cell(rows, "trips_completed")["value"] == 2
    assert cell(rows, "arrivals_gps")["value"] == 3
    assert cell(rows, "arrivals_manual")["value"] == 1
    assert cell(rows, "arrivals_manual_share")["value"] == 0.25


def test_predictions_are_the_decision_revision_not_later_recomputes(make_user):
    user = make_user()
    trip = morning(user, 0, prep=30, travel=40, raw=38, tau=0.9, prep_actual=36, travel_actual=41)
    event = trip.event
    # 결정 전의 오래된 이력과 울린 뒤의 재계산은 쓰지 않는다.
    revise(event, trip.alarm_at - timedelta(days=2), alarm_at=trip.alarm_at, prep=10, travel=10,
           raw=10, tau=0.6)
    revise(event, trip.alarm_at + timedelta(minutes=5), alarm_at=trip.alarm_at, prep=50, travel=60,
           raw=70, tau=0.7)
    # 직접 정한 시각으로 울린 아침: 정시율에는 들어가지만 τ 채점(캘리브레이션)에서는 뺀다.
    morning(user, 1, rung_shift=timedelta(minutes=-10))

    rows = summary_rows(START, END, [user.pk])
    first = summary_rows(START, START, [user.pk])
    assert cell(first, "prep_mae_min")["value"] == 6.0
    assert cell(first, "prep_bias_min")["value"] == 6.0
    assert cell(first, "travel_mae_corrected_min")["value"] == 1.0
    assert cell(first, "travel_mae_raw_min")["value"] == 3.0
    assert cell(first, "travel_mae_reduction")["value"] == 0.6667
    assert cell(first, "on_time_rate")["promised_tau"] == 0.9
    assert cell(first, "proxy_alarm_shift_vs_fixed_min")["value"] == -2.0  # 38 + 5 − 40 − 5
    assert cell(rows, "on_time_rate")["n"] == 2
    assert cell(rows, "calibration_excluded", group="alarm_not_recommended")["value"] == 1
    assert cell(rows, "calibration_on_time_rate", group="0.90-0.95")["n"] == 1


def test_minimum_sample_rule_reports_insufficient_with_n(make_user):
    user = make_user()
    for day in range(MIN_COMPLETED_TRIPS):
        morning(user, day, prep_actual=31, travel_actual=41)
    last_day = START + timedelta(days=MIN_COMPLETED_TRIPS - 1)

    rows = summary_rows(START, last_day - timedelta(days=1), [user.pk])
    prep = cell(rows, "prep_mae_min")
    assert (prep["value"], prep["n"], prep["status"]) == (1.0, 11, "insufficient")
    assert cell(rows, "travel_mae_reduction")["status"] == "insufficient"
    assert cell(rows, "on_time_rate")["status"] == "insufficient"
    gap = cell(rows, "calibration_gap", group="0.90-0.95")
    assert (gap["value"], gap["n"], gap["status"]) == (0.1, 11, "insufficient")

    rows = summary_rows(START, last_day, [user.pk])
    prep = cell(rows, "prep_mae_min")
    assert (prep["value"], prep["n"], prep["threshold"], prep["status"]) == (1.0, 12, "<=12", "pass")
    reduction = cell(rows, "travel_mae_reduction")
    assert (reduction["value"], reduction["status"]) == (0.6667, "pass")
    assert cell(rows, "on_time_rate")["status"] == ""
    # 약속 0.9, 실제 1.0: 차이 0.10 은 경계 안이다.
    gap = cell(rows, "calibration_gap", group="0.90-0.95")
    assert (gap["value"], gap["promised_tau"], gap["status"]) == (0.1, 0.9, "pass")
    # 한 테스터·한 주 행도 같은 규칙이다.
    assert cell(rows, "prep_mae_min", tester="T1", week="2026-W50")["status"] == "insufficient"


def test_calibration_bucket_below_three_arrivals_has_no_gap(make_user):
    user = make_user()
    for day in range(4):
        morning(user, day, tau=0.9)
    morning(user, 4, tau=0.8)
    rows = summary_rows(START, END, [user.pk])
    small = cell(rows, "calibration_gap", group="0.80-0.85")
    assert (small["value"], small["n"], small["promised_tau"], small["status"]) == ("", 1, 0.8, "insufficient")
    assert cell(rows, "calibration_on_time_rate", group="0.80-0.85")["value"] == ""
    assert cell(rows, "calibration_on_time_rate", group="0.90-0.95")["value"] == 1.0


def test_exclusion_rules_are_counted_per_metric(make_user):
    user = make_user()
    morning(user, 0, origin_lat=37.5, origin_lng=127.0, origin_label="Private origin")  # 집 출발 아님
    morning(user, 1, arrive_detector="manual", arrive_distance=400.0)  # 목적지 밖에서 누른 도착
    rerouted = morning(user, 2)
    TripReroute.objects.create(user=user, event=rerouted.event, to_route_key="walk")
    changed = morning(user, 3)
    Event.objects.filter(pk=changed.event.pk).update(start_at=changed.start + timedelta(minutes=30))
    morning(user, 4, raw=None, depart_accuracy=200.0)

    rows = summary_rows(START, END, [user.pk])
    assert cell(rows, "trips_completed")["value"] == 5
    assert cell(rows, "prep_excluded", group="not_from_home")["value"] == 1
    assert cell(rows, "prep_excluded", group="low_accuracy")["value"] == 1
    assert cell(rows, "on_time_excluded", group="manual_arrival_away")["value"] == 1
    assert cell(rows, "on_time_excluded", group="start_changed_after_decision")["value"] == 1
    assert cell(rows, "travel_excluded", group="not_gps")["value"] == 1
    assert cell(rows, "travel_excluded", group="rerouted")["value"] == 1
    assert cell(rows, "travel_excluded", group="low_accuracy")["value"] == 1
    assert cell(rows, "proxy_excluded", group="no_raw_kakao")["value"] == 1
    assert cell(rows, "prep_mae_min")["n"] == 3
    assert cell(rows, "travel_mae_raw_min")["n"] == 2
    assert cell(rows, "on_time_rate")["n"] == 3
    assert not has(rows, "travel_excluded", group="no_decision_plan")


def test_setup_time_activity_and_retention(make_user):
    quick = make_user(joined=MIDNIGHT + timedelta(hours=9))
    slow = make_user(joined=MIDNIGHT + timedelta(hours=10))
    none = make_user(joined=MIDNIGHT + timedelta(hours=11))
    veteran = make_user()  # 기간 전에 가입: O2 를 재지 않는다
    log(quick, None, "scheduled", quick.date_joined + timedelta(minutes=8), MIDNIGHT + timedelta(days=1))
    log(slow, None, "scheduled", slow.date_joined + timedelta(hours=30), MIDNIGHT + timedelta(days=2))
    for day in range(5):
        request(quick, MIDNIGHT + timedelta(days=day, hours=12))
    for day in range(4):
        request(slow, MIDNIGHT + timedelta(days=day, hours=12))
    request(none, MIDNIGHT + timedelta(hours=12))
    for day in range(3):
        log(quick, None, "fired", MIDNIGHT + timedelta(days=day, hours=7), MIDNIGHT + timedelta(days=day, hours=7))

    rows = summary_rows(START, END, [quick.pk, slow.pk, none.pk, veteran.pk])
    assert cell(rows, "minutes_to_first_alarm", tester="T1")["value"] == 8.0
    assert cell(rows, "alarm_within_24h", tester="T2")["value"] == 0
    assert cell(rows, "minutes_to_first_alarm", tester="T3", group="no_scheduled_alarm")["status"] == "not_measured"
    assert cell(rows, "alarm_within_24h", tester="T3")["value"] == 0
    assert cell(rows, "minutes_to_first_alarm", tester="T4", group="joined_outside_period")["value"] == ""
    median = cell(rows, "minutes_to_first_alarm")
    assert (median["value"], median["n"], median["threshold"], median["status"]) == (1800.0, 3, "<=10", "fail")
    share = cell(rows, "alarm_within_24h")
    assert (share["value"], share["status"]) == (0.3333, "fail")
    active = cell(rows, "active_days")
    assert (active["value"], active["n"], active["threshold"], active["status"]) == (2.5, 4, ">=4", "fail")
    assert cell(rows, "active_days", tester="T1")["value"] == 5
    assert cell(rows, "active_days", week="2026-W50")["status"] == ""
    mornings = cell(rows, "alarm_mornings")
    assert (mornings["value"], mornings["threshold"]) == (0.0, ">=3")
    assert cell(rows, "alarm_mornings", tester="T1")["value"] == 3
    retention = cell(rows, "retention_to_end")
    assert (retention["value"], retention["status"]) == (0.5, "fail")
    assert not has(rows, "minutes_to_first_alarm", tester="T1", week="2026-W50")


def test_stdout_and_utf8_csv_identical_and_contain_no_personal_data(make_user, tmp_path):
    user = make_user(email="private-address@example.test", nickname="PrivateNickname")
    place = Place.objects.create(name="PrivatePlace", lat=37.448612, lng=126.952678)
    trip = morning(user, 0, place=place, origin_lat=37.481234, origin_lng=126.929876,
                   origin_label="PrivateOrigin")
    Event.objects.filter(pk=trip.event.pk).update(title="PrivateTitle")
    TripObservation.objects.filter(event=trip.event).update(lat=37.471111, lng=126.941111)
    request(user, MIDNIGHT + timedelta(hours=12))
    export = tmp_path / "beta.csv"

    output = command("--users", str(user.pk), "--csv", str(export))
    assert export.read_bytes() == output.encode("utf-8")
    parsed = list(csv.DictReader(io.StringIO(output)))
    assert tuple(parsed[0]) == FIELDS
    assert {row["tester"] for row in parsed} == {"T1", "all"}
    for text in (user.email, user.nickname, place.name, "PrivateTitle", "PrivateOrigin",
                 "37.448612", "126.952678", "37.481234", "126.929876", "37.471111", "126.941111"):
        assert text not in output


@pytest.mark.parametrize("args", [
    (), ("--users", ""), ("--users", "1,,2"), ("--users", "0"), ("--users", "-2"),
    ("--users", "1,abc"), ("--users", "9223372036854775808"), ("--users", "１２"),
    ("--users", "3,1,3"),
])
def test_invalid_users_fail_before_querying_database(args, django_assert_num_queries):
    with django_assert_num_queries(0), pytest.raises(CommandError):
        command(*args)


@pytest.mark.parametrize("dates", [
    ("2026-12-08", "2026-12-07"), ("2026-02-30", "2026-12-07"), ("20261207", "2026-12-11"),
    ("2026-12-07", "9999-12-31"),
])
def test_invalid_dates_fail_before_querying_database(dates, django_assert_num_queries):
    out = io.StringIO()
    with django_assert_num_queries(0), pytest.raises(CommandError):
        call_command("beta_summary", "--from", dates[0], "--to", dates[1], "--users", "1", stdout=out)


def test_command_never_writes_and_hides_csv_path(make_user, tmp_path):
    user = make_user()
    morning(user, 0)
    private_path = tmp_path / "private-directory" / "out.csv"

    def reject_writes(execute, sql, params, many, context):
        assert sql.lstrip().split()[0].upper() not in {"INSERT", "UPDATE", "DELETE", "CREATE", "DROP"}
        return execute(sql, params, many, context)

    with connection.execute_wrapper(reject_writes):
        assert command("--users", f" {user.pk} ")
        with pytest.raises(CommandError) as raised:
            command("--users", str(user.pk), "--csv", str(private_path))
    assert str(private_path) not in str(raised.value)
    assert not private_path.exists()
