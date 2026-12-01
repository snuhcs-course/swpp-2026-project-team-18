# Partly AI-generated (Claude)
"""경로 선택 화면의 기본 선택(`route_preference`).

같은 출발지 → 같은 목적지로 90일 안에 다녀온 가장 최근 이동에서 실제로 탄 경로가 먼저고(BE-PREF),
없으면 최근 선택 10개에서 가장 많이 고른 수단이다.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from rest_framework.test import APIClient

from apps.events import route_preference as pref
from apps.events.models import Event, EventRecurrence, Place
from apps.routing import clients

KST = timezone(timedelta(hours=9))
pytestmark = pytest.mark.django_db

HOME = (37.4842, 126.9297)
CAMPUS = (37.4601, 126.9520)
CAFE = (37.4850, 126.9310)
T0 = datetime(2026, 9, 1, 9, 0, tzinfo=KST)
# 기준 "지금". 아래 일정(T0 + 며칠)은 모두 다녀온 이동이고 90일 안이다.
NOW = T0 + timedelta(days=30)

CANDIDATES = [
    {"key": "car", "kind": "car", "minutes": 12, "transfers": 0},
    {"key": "transit:2호선", "kind": "transit", "minutes": 25, "transfers": 0},
    {"key": "transit:5513", "kind": "transit", "minutes": 22, "transfers": 0},
    {"key": "transit:2호선>5513", "kind": "transit", "minutes": 22, "transfers": 1},
    {"key": "walk", "kind": "walk", "minutes": 45, "transfers": 0},
]


@pytest.fixture
def user(django_user_model):
    u = django_user_model.objects.create_user(
        email="pref@example.com", password="Yt6-amber-river-40", nickname="선택"
    )
    p = u.profile
    p.home_lat, p.home_lng, p.home_label = *HOME, "신림역"
    p.save()
    return u


@pytest.fixture
def campus():
    return Place.objects.create(name="관악캠퍼스", lat=CAMPUS[0], lng=CAMPUS[1])


@pytest.fixture
def cafe():
    return Place.objects.create(name="카페", lat=CAFE[0], lng=CAFE[1])


def chose(user, place, key, days, **kw) -> Event:
    """`days` 일째에 `key` 를 고른 일정. 생성 시각이 선택 시각이다."""
    event = Event.objects.create(
        user=user, place=place, title="일정", start_at=T0 + timedelta(days=days),
        route_key=key, **kw,
    )
    Event.objects.filter(pk=event.pk).update(created_at=T0 + timedelta(days=days))
    return event


def prefer(user, dest, candidates=CANDIDATES, origin=None, now=NOW):
    lat, lng = origin if origin is not None else (None, None)
    return pref.preferred_route(
        user, dest[0], dest[1], candidates, origin_lat=lat, origin_lng=lng, now=now,
    )


class TestPreferredRoute:
    def test_no_history_gives_no_preference(self, user):
        assert prefer(user, CAMPUS) == {
            "preferred_key": None, "preferred_mode": None, "preferred_basis": None,
            "preferred_match": None,
        }

    def test_same_destination_reuses_the_exact_route(self, user, campus):
        chose(user, campus, "transit:2호선", 1)

        assert prefer(user, CAMPUS) == {
            "preferred_key": "transit:2호선",
            "preferred_mode": "transit",
            "preferred_basis": pref.SAME_DESTINATION,
            "preferred_match": pref.SAME_ROUTE,
        }

    def test_same_destination_latest_choice_wins(self, user, campus):
        chose(user, campus, "transit:2호선", 1)
        chose(user, campus, "walk", 2)

        assert prefer(user, CAMPUS)["preferred_key"] == "walk"

    def test_route_gone_falls_back_to_the_fastest_of_that_mode(self, user, campus):
        """노선 조합이 바뀌었거나 출발지가 달라 같은 key 가 없다."""
        chose(user, campus, "transit:6512", 1)

        result = prefer(user, CAMPUS)

        assert result["preferred_mode"] == "transit"
        # 22분 둘 중 환승이 적은 쪽(전체 최단과 같은 순위).
        assert result["preferred_key"] == "transit:5513"
        assert result["preferred_basis"] == pref.SAME_DESTINATION
        assert result["preferred_match"] == pref.SAME_MODE_FALLBACK

    def test_route_outside_the_seven_representatives_is_not_preferred(self, user, campus):
        """대표 밖 대중교통(`extra`, 12-01)은 0.18.0 앱에 없는 카드다. 전처럼 같은 수단의 가장 빠른 후보다."""
        chose(user, campus, "transit:6512", 1)
        candidates = [*CANDIDATES, {
            "key": "transit:6512", "kind": "transit", "minutes": 30, "transfers": 0, "extra": True,
        }]

        result = prefer(user, CAMPUS, candidates=candidates)

        assert result["preferred_key"] == "transit:5513"
        assert result["preferred_match"] == pref.SAME_MODE_FALLBACK

    # Partly AI-generated (Claude) — BE-PREF(11-20): 같은 출발지 · 90일 안 · 다녀온 이동 · 실제로 탄 경로.
    def test_other_origin_does_not_count(self, user, campus):
        """카페에서 캠퍼스로 간 기록은 집에서 캠퍼스로 가는 기본 선택이 아니다."""
        chose(user, campus, "walk", 1, origin_lat=CAFE[0], origin_lng=CAFE[1])

        assert prefer(user, CAMPUS)["preferred_basis"] == pref.RECENT_MODE
        assert prefer(user, CAMPUS, origin=CAFE)["preferred_key"] == "walk"
        # 출발지를 좌표로 보내도 집 격자와 같으면 집에서 간 기록을 쓴다.
        chose(user, campus, "transit:2호선", 2)
        assert prefer(user, CAMPUS, origin=HOME)["preferred_key"] == "transit:2호선"

    def test_nearby_origins_across_a_grid_edge_still_match(self, user, campus):
        """격자로 비교하면 11m 차이도 갈린다(37.49949 → 37.499, 37.49959 → 37.5). 거리로 본다(리뷰)."""
        chose(user, campus, "walk", 1, origin_lat=37.49949, origin_lng=126.9295)

        assert prefer(user, CAMPUS, origin=(37.49959, 126.9295))["preferred_key"] == "walk"
        assert prefer(user, CAMPUS, origin=(37.5010, 126.9295))["preferred_basis"] == pref.RECENT_MODE

    def test_destination_just_outside_100m_is_not_the_same(self, user):
        near = Place.objects.create(name="정문 밖", lat=CAMPUS[0] + 0.0011, lng=CAMPUS[1])  # 약 122m
        chose(user, near, "walk", 1)

        assert prefer(user, CAMPUS)["preferred_basis"] == pref.RECENT_MODE

    def test_saved_origin_is_compared_by_its_coordinates(self, user, campus):
        from apps.accounts.models import SavedPlace

        saved = SavedPlace.objects.create(user=user, label="본가", lat=37.55, lng=126.99)
        chose(user, campus, "car", 1, origin_place=saved, origin_lat=37.55, origin_lng=126.99)

        assert prefer(user, CAMPUS, origin=(37.5501, 126.9902))["preferred_key"] == "car"

    def test_only_the_last_90_days(self, user, campus):
        chose(user, campus, "walk", 1)

        assert prefer(user, CAMPUS, now=T0 + timedelta(days=90))["preferred_key"] == "walk"
        assert prefer(user, CAMPUS, now=T0 + timedelta(days=92))["preferred_basis"] == pref.RECENT_MODE

    def test_trips_not_taken_yet_or_skipped_do_not_count(self, user, campus):
        chose(user, campus, "walk", 40)  # NOW 뒤의 일정 — 아직 다녀오지 않았다
        skipped = chose(user, campus, "car", 2)
        Event.objects.filter(pk=skipped.pk).update(skipped_at=T0 + timedelta(days=2))

        assert prefer(user, CAMPUS)["preferred_basis"] == pref.RECENT_MODE

    def test_rerouted_trip_uses_the_route_actually_taken(self, user, campus):
        from apps.observations.models import TripReroute

        event = chose(user, campus, "transit:2호선", 1)
        TripReroute.objects.create(
            user=user, event=event, from_route_key="transit:2호선", to_route_key="walk",
        )

        assert prefer(user, CAMPUS)["preferred_key"] == "walk"
        assert prefer(user, CAMPUS)["preferred_match"] == pref.SAME_ROUTE

    def test_bus_merged_into_another_card_picks_that_card(self, user, campus):
        """버스 번호만 다른 경로는 한 카드로 온다. 전에 고른 5516 이 대표가 아니어도 그 카드다."""
        chose(user, campus, "transit:5516", 1)
        merged = [
            *CANDIDATES,
            {"key": "transit:6514", "kind": "transit", "minutes": 30, "transfers": 0,
             "member_keys": ["transit:6514", "transit:5516"]},
        ]

        assert prefer(user, CAMPUS, merged)["preferred_key"] == "transit:6514"

    def test_nearby_place_counts_as_the_same_destination(self, user):
        near = Place.objects.create(name="정문", lat=CAMPUS[0] + 0.0005, lng=CAMPUS[1])
        chose(user, near, "walk", 1)

        assert prefer(user, CAMPUS)["preferred_basis"] == pref.SAME_DESTINATION

    def test_home_destination_uses_the_current_home(self, user):
        chose(user, None, "transit:2호선", 1, destination_is_home=True)

        assert prefer(user, HOME)["preferred_key"] == "transit:2호선"

    def test_new_destination_uses_the_most_chosen_mode(self, user, campus, cafe):
        for day in range(3):
            chose(user, campus, "transit:2호선", day)
        chose(user, cafe, "walk", 5)

        result = prefer(user, (37.50, 127.00))

        assert result == {
            "preferred_key": "transit:5513",
            "preferred_mode": "transit",
            "preferred_basis": pref.RECENT_MODE,
            "preferred_match": None,
        }

    # Partly AI-generated (Claude) — P16. 수단만 정해지면 그 수단의 기본 후보는 요금 규칙을 따른다.
    FARE = [
        {"key": "car", "kind": "car", "minutes": 12, "transfers": 0},
        {"key": "transit:3500", "kind": "transit", "minutes": 15, "transfers": 0},
        {"key": "transit:5511", "kind": "transit", "minutes": 18, "transfers": 0,
         "fare_saving": {"compared_key": "transit:3500", "won": 1300, "extra_minutes": 3}},
    ]

    def test_mode_preference_takes_the_fare_lead_not_the_pricier_fastest(self, user, campus, cafe):
        chose(user, cafe, "transit:2호선", 1)

        result = prefer(user, (37.50, 127.00), self.FARE)
        assert (result["preferred_key"], result["preferred_basis"]) == ("transit:5511", pref.RECENT_MODE)

        # 같은 목적지인데 그 경로가 없을 때(`same_mode_fallback`)도 같다.
        chose(user, campus, "transit:6512", 2)
        result = prefer(user, CAMPUS, self.FARE)
        assert (result["preferred_key"], result["preferred_match"]) == (
            "transit:5511", pref.SAME_MODE_FALLBACK,
        )

    def test_the_route_actually_taken_still_wins_over_the_fare_rule(self, user, campus):
        """지난번에 3500 을 탔으면 3500 이다(BE-PREF). 요금 규칙은 기록이 없을 때의 기본값이다."""
        chose(user, campus, "transit:3500", 1)

        result = prefer(user, CAMPUS, self.FARE)
        assert (result["preferred_key"], result["preferred_match"]) == ("transit:3500", pref.SAME_ROUTE)

    def test_tie_goes_to_the_more_recent_mode(self, user, campus, cafe):
        chose(user, campus, "transit:2호선", 1)
        chose(user, cafe, "car", 2)

        assert prefer(user, (37.50, 127.00))["preferred_mode"] == "car"

    def test_only_the_last_ten_choices_are_counted(self, user, campus):
        for day in range(8):
            chose(user, campus, "car", day)
        for day in range(10, 16):
            chose(user, campus, "transit:2호선", day)
        for day in range(20, 24):
            chose(user, campus, "walk", day)

        # 최근 10개는 transit 6, walk 4. 전부 세면 car 8 이 이긴다.
        assert prefer(user, (37.50, 127.00))["preferred_mode"] == "transit"

    def test_mode_without_candidates_gives_no_preference(self, user, campus):
        chose(user, campus, "bicycle", 1)

        assert prefer(user, (37.50, 127.00))["preferred_key"] is None
        # 같은 목적지여도 그 수단 후보가 없으면 횟수 규칙으로 넘어가고, 거기도 없다.
        assert prefer(user, CAMPUS)["preferred_key"] is None

    def test_events_without_a_choice_are_ignored(self, user, campus):
        chose(user, campus, "", 1)

        assert prefer(user, CAMPUS)["preferred_key"] is None

    def test_other_users_choices_are_ignored(self, user, campus, django_user_model):
        other = django_user_model.objects.create_user(
            email="other@example.com", password="Yt6-amber-river-41", nickname="남"
        )
        chose(other, campus, "walk", 1)

        assert prefer(user, CAMPUS)["preferred_key"] is None

    def test_recurring_rule_counts_once_at_its_first_occurrence(self, user, campus, cafe):
        rule = EventRecurrence.objects.create(
            user=user, start_at=T0, timezone="Asia/Seoul", weekdays=[0, 1, 2, 3, 4],
            template={"route_key": "car", "destination_is_home": False}, place=cafe,
        )
        for day in range(8):
            occurrence = Event.objects.create(
                user=user, place=cafe, title="반복", start_at=T0 + timedelta(days=day),
                route_key="car", recurrence=rule, recurrence_date=date(2026, 9, 1 + day),
            )
            # 회차는 매일 새로 만들어진다. 마지막 회차가 가장 최근이다.
            Event.objects.filter(pk=occurrence.pk).update(created_at=T0 + timedelta(days=day * 3))
        chose(user, campus, "transit:2호선", 2)
        chose(user, campus, "transit:2호선", 3)

        choices = pref.recent_choices(user)

        assert [c.mode for c in choices] == ["transit", "transit", "car"]
        assert choices[-1].at == T0
        assert prefer(user, (37.50, 127.00))["preferred_mode"] == "transit"


@pytest.mark.integration
class TestCandidatesResponse:
    def test_response_carries_the_preference(self, user, campus, monkeypatch):
        from django.utils import timezone as dj_tz

        # 실제 "지금" 기준 어제 다녀온 이동.
        chose(user, campus, "transit:2호선", (dj_tz.now() - T0).days - 1)
        monkeypatch.setattr("apps.routing.realtime.enrich_candidates", lambda items: None)
        monkeypatch.setattr(
            clients, "route_candidates",
            lambda **kw: ([dict(c, mode=c["kind"]) for c in CANDIDATES], False),
        )
        client = APIClient()
        client.force_authenticate(user)

        res = client.get("/api/routes/candidates", {"dest_lat": CAMPUS[0], "dest_lng": CAMPUS[1]})

        assert res.status_code == 200, res.data
        assert res.data["fastest_key"] == "car"
        assert res.data["preferred_key"] == "transit:2호선"
        assert res.data["preferred_mode"] == "transit"
        assert res.data["preferred_basis"] == "same_destination"
        assert res.data["preferred_match"] == "same_route"


# Partly AI-generated (Claude) — BE-11. 도착 목표 시각에 맞춘 출발 · 도착 · 구간 시각.
@pytest.mark.integration
class TestArriveBy:
    SEGMENTED = [
        {"key": "transit:2호선", "kind": "transit", "minutes": 25, "transfers": 0, "fare": 1550,
         "segments": [
             {"kind": "walk", "seconds": 300}, {"kind": "wait", "seconds": 120},
             {"kind": "subway", "seconds": 900, "vehicle": "2호선"}, {"kind": "walk", "seconds": 180},
         ]},
        {"key": "walk", "kind": "walk", "minutes": 45, "transfers": 0, "fare": 0},
    ]

    def get(self, user, monkeypatch, **params):
        monkeypatch.setattr(
            clients, "route_candidates",
            lambda **kw: ([dict(c, mode=c["kind"]) for c in self.SEGMENTED], False),
        )
        client = APIClient()
        client.force_authenticate(user)
        return client.get(
            "/api/routes/candidates", {"dest_lat": CAMPUS[0], "dest_lng": CAMPUS[1], **params},
        )

    def test_times_line_up_to_the_arrival_target(self, user, monkeypatch):
        res = self.get(user, monkeypatch, arrive_by="2026-11-21T09:00:00.123456+09:00")
        assert res.status_code == 200, res.data
        transit, walk = res.data["results"]
        assert transit["arrive_at"] == "2026-11-21T09:00:00+09:00"
        assert transit["depart_at"] == "2026-11-21T08:35:00+09:00"  # 구간 합 1500초
        starts = [s["start_at"] for s in transit["segments"]]
        ends = [s["end_at"] for s in transit["segments"]]
        assert starts[0] == transit["depart_at"] and ends[-1] == transit["arrive_at"]
        assert starts[1:] == ends[:-1]
        assert transit["segments"][2]["start_at"] == "2026-11-21T08:42:00+09:00"  # 승차
        # 구간이 없는 후보는 분으로 센다.
        assert walk["depart_at"] == "2026-11-21T08:15:00+09:00"
        assert "segments" not in walk or not walk["segments"]

    def test_plus_sign_decoded_as_space_and_naive_times(self, user, monkeypatch):
        res = self.get(user, monkeypatch, arrive_by="2026-11-21T09:00:00 09:00")
        assert res.data["results"][0]["arrive_at"] == "2026-11-21T09:00:00+09:00"
        res = self.get(user, monkeypatch, arrive_by="2026-11-21T09:00:00")
        assert res.data["results"][0]["arrive_at"] == "2026-11-21T09:00:00+09:00"

    def test_without_arrive_by_nothing_changes(self, user, monkeypatch):
        res = self.get(user, monkeypatch)
        assert "depart_at" not in res.data["results"][0]
        assert "start_at" not in res.data["results"][0]["segments"][0]

    @pytest.mark.parametrize("value", [
        "내일 아침", "2026-02-30T10:00:00", "2026-11-20T25:00:00", "2026-11-20T10:00:00+25:00",
        "0001-01-01T00:10:00", "9999-12-31T23:59:59-09:00",
    ])
    def test_bad_arrive_by_is_400(self, user, monkeypatch, value):
        res = self.get(user, monkeypatch, arrive_by=value)
        assert res.status_code == 400
        assert res.data["error"]["code"] == "invalid_arrive_by"
