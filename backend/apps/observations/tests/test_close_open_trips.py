# Partly AI-generated (Claude)
"""열린 이동 닫기(iter5 P26 · US-32 · AT-48 · N51, `manage.py close_open_trips`).

- 이동이 시작됐고(출발·알람 끄기·경로 변경) 도착 없이 시작 + 1시간이 지난 일정만 닫는다
- 도착을 만들지 않고 정시·지각으로 세지 않는다(리포트·캘리브레이션·버퍼·이동 학습)
- 여러 번 돌려도 같다. 늦게 올라온 도착·안 감·시작 시각 변경이면 표시를 뗀다
"""

from __future__ import annotations

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.events.models import Event, Place
from apps.observations import closing, selection
from apps.observations.models import AlarmLog, TripObservation, TripReroute
from apps.planning import buffers
from apps.planning.models import AlarmPlan
from apps.prediction import learning
from apps.reports import services as reports

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(django_user_model):
    u = django_user_model.objects.create_user(
        email="close@example.com", password="Rt4-silver-orchard-58", nickname="닫기"
    )
    p = u.profile
    p.home_lat, p.home_lng, p.home_label = 37.4842, 126.9297, "신림역"
    p.save()
    return u


@pytest.fixture
def place():
    return Place.objects.create(name="서울대", lat=37.459786, lng=126.951124)


def make_event(user, place, *, hours_ago: float = 3, title="비밀 일정"):
    start = (timezone.now() - timedelta(hours=hours_ago)).replace(microsecond=0)
    event = Event.objects.create(user=user, title=title, start_at=start, place=place)
    AlarmPlan.objects.create(
        user=user, event=event, status=AlarmPlan.Status.OK,
        alarm_at=start - timedelta(minutes=60), depart_by=start - timedelta(minutes=30),
        arrive_at=start, prep_minutes=20, travel_minutes=20, buffer_minutes=10, tau_used=0.9,
    )
    return event


def depart(event, minutes_before=30, uid=None):
    return TripObservation.objects.create(
        user=event.user, event=event, kind="depart", detector="gps",
        observed_at=event.start_at - timedelta(minutes=minutes_before),
        client_uuid=uid or f"d-{event.pk}", accuracy_m=10.0, distance_m=120.0,
    )


def gps_arrive(event, at, uid=None):
    return TripObservation.objects.create(
        user=event.user, event=event, kind="arrive", detector="gps", observed_at=at,
        client_uuid=uid or f"a-{event.pk}", accuracy_m=10.0, distance_m=40.0,
    )


def dismissed(event):
    return AlarmLog.objects.create(
        user=event.user, event=event, kind=AlarmLog.Kind.DISMISSED,
        occurred_at=event.start_at - timedelta(minutes=55), client_uuid=f"x-{event.pk}",
    )


def closed_ids():
    return set(Event.objects.filter(trip_closed_at__isnull=False).values_list("pk", flat=True))


class TestWhatIsOpen:
    def test_departure_without_arrival_after_the_window_is_closed(self, user, place):
        event = make_event(user, place)
        depart(event)

        counts = closing.close_open_trips()

        assert closed_ids() == {event.pk}
        assert counts[closing.CLOSED] == 1
        assert counts[closing.CLOSED_WITH_DEPARTURE] == 1
        # 도착을 만들지 않는다
        assert not TripObservation.objects.filter(event=event, kind="arrive").exists()

    def test_dismissed_alarm_counts_as_tracking_started(self, user, place):
        event = make_event(user, place)
        dismissed(event)

        counts = closing.close_open_trips()

        assert closed_ids() == {event.pk}
        assert counts[closing.CLOSED_TRACKING_ONLY] == 1

    def test_reroute_counts_as_tracking_started(self, user, place):
        event = make_event(user, place)
        TripReroute.objects.create(user=user, event=event, to_route_key="bus:1")

        closing.close_open_trips()

        assert closed_ids() == {event.pk}

    def test_trip_that_never_started_is_not_an_open_trip(self, user, place):
        make_event(user, place)
        closing.close_open_trips()
        assert closed_ids() == set()

    def test_window_still_open_is_left_alone(self, user, place):
        event = make_event(user, place, hours_ago=0.5)
        depart(event)
        closing.close_open_trips()
        assert closed_ids() == set()

    def test_cutoff_is_one_hour_after_start(self, user, place):
        event = make_event(user, place, hours_ago=0)
        depart(event)
        closing.close_open_trips(now=event.start_at + timedelta(minutes=59))
        assert closed_ids() == set()
        closing.close_open_trips(now=event.start_at + selection.RECORD_WINDOW_AFTER_START)
        assert closed_ids() == {event.pk}

    def test_gps_arrival_is_complete(self, user, place):
        event = make_event(user, place)
        depart(event)
        gps_arrive(event, event.start_at + timedelta(minutes=10))
        closing.close_open_trips()
        assert closed_ids() == set()

    def test_manual_arrival_in_the_window_is_complete(self, user, place):
        event = make_event(user, place)
        depart(event)
        TripObservation.objects.create(
            user=user, event=event, kind="arrive", detector="manual",
            observed_at=event.start_at - timedelta(minutes=2), client_uuid="m1",
        )
        closing.close_open_trips()
        assert closed_ids() == set()

    def test_manual_press_after_the_window_does_not_complete(self, user, place):
        """창이 끝난 뒤 생각나서 누른 것은 도착이 아니다(`selection.usable_manual`)."""
        event = make_event(user, place, hours_ago=5)
        depart(event)
        TripObservation.objects.create(
            user=user, event=event, kind="arrive", detector="manual",
            observed_at=event.start_at + timedelta(hours=2), client_uuid="m1",
        )
        closing.close_open_trips()
        assert closed_ids() == {event.pk}

    def test_skipped_event_is_not_closed(self, user, place):
        event = make_event(user, place)
        depart(event)
        Event.objects.filter(pk=event.pk).update(skipped_at=timezone.now())
        closing.close_open_trips()
        assert closed_ids() == set()


class TestIdempotent:
    def test_second_run_changes_nothing(self, user, place):
        event = make_event(user, place)
        depart(event)
        closing.close_open_trips()
        first = Event.objects.get(pk=event.pk)

        counts = closing.close_open_trips(now=timezone.now() + timedelta(hours=1))

        assert counts[closing.CLOSED] == 0 and counts[closing.REOPENED] == 0
        again = Event.objects.get(pk=event.pk)
        assert again.trip_closed_at == first.trip_closed_at

    def test_closing_is_not_a_user_edit(self, user, place):
        """`updated_at` 을 건드리지 않는다. 앱 동기화가 사용자가 고친 일정으로 읽지 않게 한다."""
        event = make_event(user, place)
        depart(event)
        before = Event.objects.get(pk=event.pk).updated_at
        closing.close_open_trips()
        assert Event.objects.get(pk=event.pk).updated_at == before

    def test_late_uploaded_gps_arrival_reopens(self, user, place):
        """오프라인 큐가 다음 날 올린 GPS 도착이 먼저다. 표시를 떼고 리포트는 도착으로 센다."""
        event = make_event(user, place)
        depart(event)
        closing.close_open_trips()
        gps_arrive(event, event.start_at - timedelta(minutes=3))

        counts = closing.close_open_trips()

        assert counts[closing.REOPENED] == 1
        assert closed_ids() == set()
        [outcome] = reports.collect_outcomes(user)
        assert outcome.on_time is True
        assert outcome.completion == selection.COMPLETION_ARRIVED

    def test_skip_after_closing_reopens(self, user, place):
        event = make_event(user, place)
        depart(event)
        closing.close_open_trips()
        Event.objects.filter(pk=event.pk).update(skipped_at=timezone.now())

        assert closing.close_open_trips()[closing.REOPENED] == 1
        assert closed_ids() == set()

    def test_moving_the_start_into_the_future_reopens(self, user, place):
        event = make_event(user, place)
        depart(event)
        closing.close_open_trips()
        Event.objects.filter(pk=event.pk).update(start_at=timezone.now() + timedelta(hours=2))

        assert closing.close_open_trips()[closing.REOPENED] == 1

    def test_dry_run_saves_nothing(self, user, place):
        event = make_event(user, place)
        depart(event)

        counts = closing.close_open_trips(dry_run=True)

        assert counts[closing.CLOSED] == 1
        assert closed_ids() == set()


class TestNotLateNotOnTime:
    def test_closed_trip_is_unconfirmed_everywhere(self, user, place):
        event = make_event(user, place)
        depart(event)
        closing.close_open_trips()

        [outcome] = reports.collect_outcomes(user)
        assert outcome.completion == selection.COMPLETION_UNCONFIRMED
        assert outcome.on_time is None and outcome.slack_minutes is None

        report = reports.weekly(user, anchor=timezone.localtime(event.start_at).date())
        [row] = report["outcomes"]
        assert row["result"] == reports.RESULT_UNOBSERVED
        assert row["completion"] == selection.COMPLETION_UNCONFIRMED
        assert report["late_count"] == 0 and report["on_time_count"] == 0
        assert report["arrival_unconfirmed_count"] == 1
        assert report["calibration"]["scored_count"] == 0
        assert report["late_causes"] == []

    def test_closed_trip_is_not_learned(self, user, place):
        event = make_event(user, place)
        depart(event)
        closing.close_open_trips()

        samples, _dropped = learning.collect_travel_samples(user=user)
        assert samples == []
        assert buffers.recent_mornings(user, None) == []


class TestCommand:
    def test_prints_counts_only(self, user, place):
        event = make_event(user, place, title="비밀 일정")
        depart(event)
        out = StringIO()

        call_command("close_open_trips", stdout=out)

        text = out.getvalue()
        assert "닫음 1건" in text
        assert "비밀 일정" not in text and user.email not in text
        assert closed_ids() == {event.pk}

    def test_dry_run_flag(self, user, place):
        depart(make_event(user, place))
        out = StringIO()

        call_command("close_open_trips", "--dry-run", stdout=out)

        assert "dry-run" in out.getvalue()
        assert closed_ids() == set()
