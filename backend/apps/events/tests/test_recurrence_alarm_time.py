# Partly AI-generated (Claude)
"""반복 일정의 알람 시각 "이 일정만 / 이후 일정 모두" (알파 테스트 12-01).

`PUT /api/events/{id}/alarm/time` 의 `scope: following`(DELETE 는 `?scope=following`). 이후 회차는 이 회차와
같은 간격(시작 몇 분 전)이고, 앞으로 펼칠 회차에도 건다. docs/iter5/alpha-feedback-server.md 3절.
"""

from datetime import datetime

import pytest

from apps.events.models import EventRecurrence
from apps.events.tests.test_recurrence_scope import (  # noqa: F401 - pytest fixtures
    KST,
    by_day,
    client,
    clock,
    create,
    patch,
)
from apps.planning import services
from apps.planning.models import AlarmPlan

pytestmark = [pytest.mark.django_db]
integration = pytest.mark.integration

WEEK = [f"2026-10-{d}" for d in range(19, 26)]  # clock 은 10-19(월) 08:00 이다


def put_time(client, event_id, at, **body):
    return client.put(f"/api/events/{event_id}/alarm/time", {"alarm_at": at, **body}, format="json")


def delete_time(client, event_id, scope=None):
    query = f"?scope={scope}" if scope else ""
    return client.delete(f"/api/events/{event_id}/alarm/time{query}")


def pinned_at(row):
    """직접 정한 시각(현지 "HH:MM"). 추천 시각이면 None."""
    plan = row["alarm_plan"]
    if plan["alarm_source"] != "user":
        return None
    return datetime.fromisoformat(plan["user_alarm_at"]).astimezone(KST).strftime("%H:%M")


def pins(client):
    return {day: pinned_at(row) for day, row in sorted(by_day(client).items())}


@integration
def test_following_pins_this_and_later_occurrences(client):
    create(client)
    target = by_day(client)["2026-10-21"]

    res = put_time(client, target["id"], "2026-10-21T07:30:00+09:00", scope="following")

    assert res.status_code == 200, res.data
    assert res.data["id"] == target["id"]
    assert pinned_at(res.data) == "07:30"
    assert pins(client) == {
        "2026-10-19": None, "2026-10-20": None,
        **{day: "07:30" for day in WEEK[2:]},
    }
    rule = EventRecurrence.objects.get()
    assert (rule.alarm_lead_minutes, str(rule.alarm_lead_from)) == (90, "2026-10-21")


@integration
def test_occurrences_that_enter_the_window_later_get_the_same_lead(client, clock):
    create(client)
    put_time(client, by_day(client)["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")

    clock[0] = datetime(2026, 10, 23, 8, tzinfo=KST)

    assert pins(client) == {f"2026-10-{d}": "07:30" for d in range(23, 30)}


@integration
def test_this_scope_is_one_occurrence_and_leaves_the_rule_alone(client):
    create(client)
    days = by_day(client)

    res = put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="this")

    assert res.status_code == 200
    assert [day for day, at in pins(client).items() if at] == ["2026-10-21"]
    assert EventRecurrence.objects.get().alarm_lead_minutes is None


@integration
def test_moved_occurrence_keeps_the_lead_from_its_own_start(client):
    create(client)
    days = by_day(client)
    moved = patch(client, days["2026-10-23"]["id"], {"start_at": "2026-10-23T10:00:00+09:00"})
    assert moved.status_code == 200, moved.data

    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")

    assert pins(client)["2026-10-23"] == "08:30"
    assert pins(client)["2026-10-24"] == "07:30"


@integration
def test_delete_following_restores_this_and_later_and_stops_new_pins(client, clock):
    create(client)
    days = by_day(client)
    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")

    res = delete_time(client, days["2026-10-23"]["id"], scope="following")

    assert res.status_code == 200, res.data
    assert res.data["alarm_plan"]["alarm_source"] == "recommended"
    assert pins(client) == {
        "2026-10-19": None, "2026-10-20": None, "2026-10-21": "07:30", "2026-10-22": "07:30",
        "2026-10-23": None, "2026-10-24": None, "2026-10-25": None,
    }
    assert EventRecurrence.objects.get().alarm_lead_minutes is None
    clock[0] = datetime(2026, 10, 23, 8, tzinfo=KST)
    assert not any(pins(client).values())


@integration
def test_delete_this_keeps_the_series_pin(client, clock):
    create(client)
    days = by_day(client)
    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")

    assert delete_time(client, days["2026-10-22"]["id"]).status_code == 200

    assert pins(client)["2026-10-22"] is None
    assert pins(client)["2026-10-23"] == "07:30"
    clock[0] = datetime(2026, 10, 23, 8, tzinfo=KST)
    assert pins(client)["2026-10-29"] == "07:30"


@integration
def test_following_edit_drops_the_series_pin_like_other_manual_alarms(client, clock):
    """일정을 "이후 일정 모두" 로 고치면 이후 회차의 직접 정한 알람을 지운다(iter4 A2-7). 규칙의 간격도."""
    create(client)
    days = by_day(client)
    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")

    res = patch(client, days["2026-10-23"]["id"], {"title": "바뀐 수업", "scope": "following"})

    assert res.status_code == 200, res.data
    after = pins(client)
    assert after["2026-10-22"] == "07:30"
    assert after["2026-10-24"] is None and after["2026-10-25"] is None
    clock[0] = datetime(2026, 10, 23, 8, tzinfo=KST)
    assert pins(client)["2026-10-29"] is None


@integration
def test_following_pins_even_the_recommended_minute(client):
    """회차마다 추천 시각이 달라서, 본 시각을 모든 회차에 지키려면 추천과 같은 분이어도 굳힌다."""
    create(client)
    row = by_day(client)["2026-10-21"]
    recommended = row["alarm_plan"]["alarm_at"]

    res = put_time(client, row["id"], recommended, scope="following")

    assert res.status_code == 200
    assert res.data["alarm_plan"]["alarm_source"] == "user"


@integration
def test_unavailable_occurrence_is_409_and_changes_nothing(client):
    create(client)
    days = by_day(client)
    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")
    AlarmPlan.objects.filter(event_id=days["2026-10-23"]["id"]).update(
        status=AlarmPlan.Status.ROUTE_FAILED, alarm_at=None,
    )

    res = put_time(client, days["2026-10-23"]["id"], "2026-10-23T07:00:00+09:00", scope="following")

    assert res.status_code == 409
    assert pins(client)["2026-10-24"] == "07:30"
    assert EventRecurrence.objects.get().alarm_lead_minutes == 90


@integration
def test_delete_following_works_from_an_occurrence_that_is_not_computed(client):
    """이 회차를 계산하지 못했어도 반복의 간격과 뒤 회차는 되돌릴 수 있다(12-01 리뷰)."""
    create(client)
    days = by_day(client)
    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")
    AlarmPlan.objects.filter(event_id=days["2026-10-23"]["id"]).update(
        status=AlarmPlan.Status.ROUTE_FAILED, alarm_at=None,
    )

    res = delete_time(client, days["2026-10-23"]["id"], scope="following")

    assert res.status_code == 200, res.data
    assert AlarmPlan.objects.get(event_id=days["2026-10-23"]["id"]).user_alarm_at is None
    assert pins(client)["2026-10-24"] is None
    assert EventRecurrence.objects.get().alarm_lead_minutes is None


@integration
def test_occurrence_first_computed_after_a_route_failure_still_gets_the_lead(client, clock):
    create(client)
    put_time(client, by_day(client)["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")
    best_route = services.clients.best_route
    good = best_route.return_value
    best_route.return_value = (None, True)
    clock[0] = datetime(2026, 10, 23, 8, tzinfo=KST)
    failed = by_day(client)["2026-10-27"]
    assert failed["alarm_plan"]["status"] == "route_failed"

    best_route.return_value = good
    res = client.post(f"/api/events/{failed['id']}/recompute")

    assert res.status_code == 200, res.data
    assert pinned_at(res.data) == "07:30"


@integration
def test_moving_an_occurrence_after_the_pin_keeps_the_lead_from_the_new_start(client):
    create(client)
    days = by_day(client)
    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")

    moved = patch(client, days["2026-10-24"]["id"], {"start_at": "2026-10-24T10:00:00+09:00"})

    assert moved.status_code == 200, moved.data
    assert pinned_at(moved.data) == "08:30"


@integration
def test_following_edit_of_the_first_occurrence_clears_the_lead_in_place(client, clock):
    """규칙의 첫 회차를 "이후 일정 모두" 로 고치면 규칙을 그 자리에서 고친다. 간격도 지운다."""
    create(client)
    days = by_day(client)
    put_time(client, days["2026-10-19"]["id"], "2026-10-19T08:30:00+09:00", scope="following")
    assert pins(client)["2026-10-22"] == "08:30"

    res = patch(client, days["2026-10-19"]["id"], {"title": "바뀐 수업", "scope": "following"})

    assert res.status_code == 200, res.data
    assert EventRecurrence.objects.get().alarm_lead_minutes is None
    assert pins(client)["2026-10-22"] is None
    clock[0] = datetime(2026, 10, 23, 8, tzinfo=KST)
    assert pins(client)["2026-10-29"] is None


@integration
def test_following_reaches_every_rule_of_a_split_series(client, clock):
    create(client)
    days = by_day(client)
    split = patch(client, days["2026-10-23"]["id"], {"title": "후반", "scope": "following"})
    assert split.status_code == 200, split.data
    assert EventRecurrence.objects.count() == 2

    put_time(client, days["2026-10-21"]["id"], "2026-10-21T07:30:00+09:00", scope="following")

    assert {day: at for day, at in pins(client).items() if day >= "2026-10-21"} == {
        day: "07:30" for day in WEEK[2:]
    }
    assert set(EventRecurrence.objects.values_list("alarm_lead_minutes", flat=True)) == {90}
    clock[0] = datetime(2026, 10, 23, 8, tzinfo=KST)
    assert pins(client)["2026-10-29"] == "07:30"


def test_lead_is_checked_again_against_the_locked_start(client):
    """뷰는 잠그기 전 시작으로 검사한다. 그사이 시작이 바뀌어 간격이 범위 밖이면 저장하지 않는다."""
    from apps.events import recurrence
    from apps.events.models import Event, Place

    rule = EventRecurrence.objects.create(
        user=client.owner, start_at=datetime(2026, 10, 21, 9, tzinfo=KST), timezone="Asia/Seoul",
        weekdays=list(range(7)), template={"title": "반복 수업"},
        place=Place.objects.create(name="학교", lat=37.46, lng=126.95),
    )
    recurrence.expand(rule.pk)
    event = Event.objects.get(recurrence=rule, recurrence_date="2026-10-21")
    now = datetime(2026, 10, 19, 8, tzinfo=KST)

    with pytest.raises(recurrence.ScopeError):
        recurrence.pin_alarm_following(event, datetime(2026, 10, 21, 9, 10, tzinfo=KST), now)
    with pytest.raises(recurrence.ScopeError):
        recurrence.pin_alarm_following(event, datetime(2026, 10, 20, 8, tzinfo=KST), now)
    rule.refresh_from_db()
    assert rule.alarm_lead_minutes is None


@integration
@pytest.mark.parametrize("scope", ["all", "THIS", 1])
def test_unknown_scope_is_400(client, scope):
    create(client)
    event_id = by_day(client)["2026-10-21"]["id"]

    put = put_time(client, event_id, "2026-10-21T07:30:00+09:00", scope=scope)
    delete = delete_time(client, event_id, scope=scope)

    assert put.status_code == delete.status_code == 400
    assert "scope" in put.data["error"]["details"] and "scope" in delete.data["error"]["details"]
    assert not any(pins(client).values())


@integration
def test_following_on_a_single_event_is_this(client):
    body = {"title": "한 번", "start_at": "2026-10-21T09:00:00+09:00",
            "place": {"name": "학교", "lat": 37.46, "lng": 126.95}}
    created = client.post("/api/events", body, format="json")
    assert created.status_code == 201, created.data

    res = put_time(client, created.data["id"], "2026-10-21T07:30:00+09:00", scope="following")

    assert res.status_code == 200
    assert pinned_at(res.data) == "07:30"
    assert delete_time(client, created.data["id"], scope="following").status_code == 200
