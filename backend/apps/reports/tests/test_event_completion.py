# Partly AI-generated (Claude)
"""일정 완료의 뜻과 목적지 밖 직접 도착(iter5 P17, `docs/iter5/event-completion.md`).

- 완료 = GPS 도착, 없으면 확인을 받고 누른 직접 도착. 시작 전이어도 완료다
- 직접 도착은 리포트(정시율·요일 점·지각 원인)에 들고, 이동 학습에는 쓰지 않는다
- 목적지 밖이 확실했던 직접 도착은 `arrival_position=far` 로 내린다(앱과 같은 규칙)
- 도착 없이 기록 창(시작 + 1시간)이 끝나면 도착 미확인. 정시도 지각도 아니다
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.events.models import Event, Place
from apps.observations import selection
from apps.observations.models import TripObservation
from apps.planning.models import AlarmPlan
from apps.prediction import learning
from apps.reports import services

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(django_user_model):
    u = django_user_model.objects.create_user(
        email="complete@example.com", password="Kv7-amber-meadow-31", nickname="완료"
    )
    p = u.profile
    p.home_lat, p.home_lng, p.home_label = 37.4842, 126.9297, "신림역"
    p.save()
    return u


@pytest.fixture
def place():
    return Place.objects.create(name="서울대", lat=37.459786, lng=126.951124)


def make_event(user, place, start, *, tau=0.9):
    event = Event.objects.create(user=user, title="수업", start_at=start, place=place)
    AlarmPlan.objects.create(
        user=user, event=event, status=AlarmPlan.Status.OK,
        alarm_at=start - timedelta(minutes=60), depart_by=start - timedelta(minutes=30),
        arrive_at=start, prep_minutes=20, travel_minutes=20, buffer_minutes=10, tau_used=tau,
    )
    return event


def manual(event, at, uid="m1", **evidence):
    return TripObservation.objects.create(
        user=event.user, event=event, kind="arrive", detector="manual",
        observed_at=at, client_uuid=uid, **evidence,
    )


def gps(event, at, uid, kind="arrive"):
    return TripObservation.objects.create(
        user=event.user, event=event, kind=kind, detector="gps", observed_at=at,
        client_uuid=uid, accuracy_m=10.0, distance_m=40.0,
    )


def week_of(user, event):
    return services.weekly(user, anchor=timezone.localtime(event.start_at).date())


def row_of(report, event):
    [row] = [r for r in report["outcomes"] if r["event"] == event.pk]
    return row


class TestCompletedBeforeStart:
    """UAT: "도착했어요" 를 누른 직후 리포트에 아무것도 없었다 — 시작 전 일정을 뺐기 때문이다."""

    def test_manual_arrival_before_start_is_reported_right_away(self, user, place):
        start = (timezone.now() + timedelta(minutes=30)).replace(microsecond=0)
        event = make_event(user, place, start)
        manual(event, timezone.now() - timedelta(minutes=1))

        report = week_of(user, event)
        row = row_of(report, event)

        assert row["result"] == services.RESULT_ON_TIME
        assert row["completion"] == selection.COMPLETION_ARRIVED
        assert row["arrival_detector"] == "manual"
        assert report["arrived_count"] == 1
        assert report["on_time_rate"] == 1.0

    def test_gps_arrival_before_start_is_reported_too(self, user, place):
        start = (timezone.now() + timedelta(minutes=30)).replace(microsecond=0)
        event = make_event(user, place, start)
        gps(event, timezone.now() - timedelta(minutes=2), "g1")

        row = row_of(week_of(user, event), event)
        assert row["completion"] == selection.COMPLETION_ARRIVED
        assert row["arrival_position"] == selection.POSITION_NEAR

    def test_future_event_without_arrival_stays_out(self, user, place):
        start = (timezone.now() + timedelta(minutes=30)).replace(microsecond=0)
        event = make_event(user, place, start)
        gps(event, timezone.now() - timedelta(minutes=5), "d1", kind="depart")

        assert [r for r in week_of(user, event)["outcomes"] if r["event"] == event.pk] == []

    def test_future_event_with_only_an_untrusted_manual_stays_out(self, user, place):
        """기기 시계가 미래로 틀린 수동 도착은 도착이 아니다(`selection.usable_manual`)."""
        start = (timezone.now() + timedelta(hours=3)).replace(microsecond=0)
        event = make_event(user, place, start)
        manual(event, timezone.now() + timedelta(hours=2))

        assert [o for o in services.collect_outcomes(user) if o.event.pk == event.pk] == []

    def test_long_window_calibration_counts_the_completed_event(self, user, place):
        start = (timezone.now() + timedelta(minutes=30)).replace(microsecond=0)
        event = make_event(user, place, start)
        manual(event, timezone.now() - timedelta(minutes=1))

        assert services.calibration(user)["scored_count"] == 1

    def test_skipped_event_stays_out_even_with_arrival(self, user, place):
        start = (timezone.now() + timedelta(minutes=30)).replace(microsecond=0)
        event = make_event(user, place, start)
        manual(event, timezone.now() - timedelta(minutes=1))
        Event.objects.filter(pk=event.pk).update(skipped_at=timezone.now())

        assert services.collect_outcomes(user) == []


class TestAwayFromDestination:
    """앱은 확인 화면에서 경고하고, 확인을 받은 기록만 올린다. 서버는 같은 규칙으로 표시만 한다."""

    @pytest.fixture
    def event(self, user, place):
        return make_event(user, place, (timezone.now() - timedelta(days=1)).replace(microsecond=0))

    def test_far_manual_arrival_counts_and_is_marked(self, user, event):
        manual(event, event.start_at - timedelta(minutes=5), accuracy_m=20.0, distance_m=450.0)

        report = week_of(user, event)
        row = row_of(report, event)

        assert row["result"] == services.RESULT_ON_TIME
        assert row["arrival_position"] == selection.POSITION_FAR
        assert report["on_time_count"] == 1
        assert report["manual_arrived_count"] == 1
        assert report["away_arrived_count"] == 1
        # 요일 점도 도착으로 그린다
        weekday = timezone.localtime(event.start_at).weekday()
        assert report["by_weekday"][weekday]["total"] == 1

    def test_late_far_manual_arrival_gets_a_cause(self, user, event):
        gps(event, event.start_at - timedelta(minutes=25), "d1", kind="depart")
        manual(event, event.start_at + timedelta(minutes=9), accuracy_m=15.0, distance_m=300.0)

        report = week_of(user, event)
        [cause] = report["late_causes"]

        assert report["late_count"] == 1
        assert cause["late_minutes"] == 9
        assert cause["travel_over"] == pytest.approx(14.0)
        assert cause["depart_late"] == pytest.approx(5.0)

    @pytest.mark.parametrize(
        ("evidence", "expected"),
        [
            ({"accuracy_m": 10.0, "distance_m": 60.0}, selection.POSITION_NEAR),
            ({"accuracy_m": 10.0, "distance_m": 90.0}, selection.POSITION_NEAR),
            ({"accuracy_m": 10.0, "distance_m": 105.0}, selection.POSITION_UNKNOWN),
            ({"accuracy_m": 10.0, "distance_m": 111.0}, selection.POSITION_FAR),
            # 앱 `TripGeofence.isUsable` 처럼 오차 50m 를 넘는 fix 로는 판정하지 않는다
            ({"accuracy_m": 80.0, "distance_m": 900.0}, selection.POSITION_UNKNOWN),
            ({"accuracy_m": 10.0}, selection.POSITION_UNKNOWN),
            ({}, selection.POSITION_UNKNOWN),
        ],
    )
    def test_position_follows_the_app_rule(self, event, evidence, expected):
        obs = manual(event, event.start_at - timedelta(minutes=5), **evidence)
        assert selection.arrival_position(obs) == expected

    def test_gps_wins_over_a_far_manual_press(self, user, event):
        manual(event, event.start_at - timedelta(minutes=15), accuracy_m=10.0, distance_m=800.0)
        gps(event, event.start_at - timedelta(minutes=3), "g1")

        report = week_of(user, event)
        row = row_of(report, event)
        assert row["arrival_detector"] == "gps"
        assert row["arrival_position"] == selection.POSITION_NEAR
        assert report["away_arrived_count"] == 0

    def test_far_manual_arrival_is_not_learned(self, user, event):
        gps(event, event.start_at - timedelta(minutes=30), "d1", kind="depart")
        manual(event, event.start_at - timedelta(minutes=5), accuracy_m=10.0, distance_m=500.0)

        samples, dropped = learning.collect_travel_samples(user=user)

        assert samples == []
        assert dropped["수동 판정"] == 1


class TestArrivalUnconfirmed:
    def test_window_ended_without_arrival_is_unconfirmed_not_late(self, user, place):
        event = make_event(user, place, (timezone.now() - timedelta(hours=2)).replace(microsecond=0))
        gps(event, event.start_at - timedelta(minutes=30), "d1", kind="depart")

        report = week_of(user, event)
        row = row_of(report, event)

        assert row["result"] == services.RESULT_UNOBSERVED
        assert row["completion"] == selection.COMPLETION_UNCONFIRMED
        assert row["arrival_detector"] is None and row["arrival_position"] is None
        assert report["arrival_unconfirmed_count"] == 1
        assert report["on_time_count"] == 0 and report["late_count"] == 0
        assert report["on_time_rate"] is None
        assert report["calibration"]["scored_count"] == 0

    def test_window_still_open_is_open(self, user, place):
        event = make_event(user, place, (timezone.now() - timedelta(minutes=30)).replace(microsecond=0))

        row = row_of(week_of(user, event), event)
        assert row["completion"] == selection.COMPLETION_OPEN
        assert row["result"] == services.RESULT_UNOBSERVED

    def test_window_boundary_is_one_hour_after_start(self, user, place):
        start = timezone.now().replace(microsecond=0)
        event = Event(user=user, title="경계", start_at=start)
        assert selection.completion(event, None, start + timedelta(minutes=59)) == selection.COMPLETION_OPEN
        assert selection.completion(event, None, start + timedelta(hours=1)) == selection.COMPLETION_UNCONFIRMED
