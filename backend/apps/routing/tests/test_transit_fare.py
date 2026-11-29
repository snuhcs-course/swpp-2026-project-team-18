# Partly AI-generated (Claude)
"""요금을 보는 대중교통 순서와 기본 선택(P16).

UAT 2차(2026-11-23): "요금도 봐야 한다 — 서울대입구에서 220동 가는데 3500 버스를 추천했다". 몇 분
빠르다고 요금이 훨씬 비싼 버스가 첫 카드이자 기본 선택이었다. 가장 빠른 것보다 5분 안으로 더 걸리고
500원 이상 싼 경로가 있으면 그 경로가 대중교통 맨 앞이고 기본 선택(`recommended_key`, 경로를 고르지
않은 일정의 알람 경로)이다. 가장 빠른 경로는 바로 뒤에 남는다. 사용자가 전에 탄 경로(BE-PREF)는 그대로
이긴다(`apps/events/tests/test_route_preference.py`).

카카오 응답은 손으로 만든다. 외부 호출은 없다.
"""

from unittest.mock import Mock

import pytest
from rest_framework.test import APIClient

from apps.routing import clients
from apps.routing.tests.test_transit_variety import END, START, route

# 서울대입구역 → 220동 모양. 요금은 대표값이다(직행좌석 2,800원 · 지선 1,500원 · 마을 1,200원).
UAT_ROUTES = [
    route([("bus", "3500")], 900, 2800),  # 15분, 가장 빠르지만 비싸다
    route([("bus", "5511")], 1080, 1500),  # 18분, 3분 더 걸리고 1,300원 싸다
    route([("subway", "2호선"), ("bus", "5513")], 1140, 1550, 1),  # 19분
    route([("bus", "관악02")], 1260, 1200),  # 21분, 가장 싸지만 6분 더 걸린다
]


@pytest.fixture
def upstream(monkeypatch):
    data = {"status": "OK", "routes": []}
    get = Mock(return_value=(data, False))
    monkeypatch.setattr(clients, "_get", get)
    return data, get


def transit(upstream, routes) -> list[dict]:
    upstream[0]["routes"] = routes
    items, degraded = clients._transit_candidates(*START, *END)
    assert not degraded
    return items


def keys(items) -> list[str]:
    return [item["key"].removeprefix("transit:") for item in items]


class TestFareLead:
    def test_uat_cheaper_bus_leads_and_the_fastest_stays_right_behind(self, upstream):
        items = transit(upstream, UAT_ROUTES)

        assert keys(items) == ["5511", "3500", "2호선>5513", "관악02"]
        lead, fastest = items[0], items[1]
        assert lead["fare_saving"] == {
            "compared_key": "transit:3500", "won": 1300, "extra_minutes": 3,
        }
        assert lead["badges"] == ["1,300원 절약", "최소 환승", "최소 도보"]
        assert lead["reason"] == "1,300원 절약"
        assert fastest["badges"][0] == "최단 시간"
        assert "fare_saving" not in fastest
        # 6분 더 걸리는 가장 싼 경로는 앞세우지 않는다. "최소 비용" 배지는 그대로 그 경로다.
        assert "최소 비용" in items[-1]["badges"]
        assert all("fare_saving" not in item for item in items[1:])
        upstream[1].assert_called_once()

    @pytest.mark.parametrize(
        ("extra", "saving", "leads"),
        [
            (clients.TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS, clients.TRANSIT_FARE_LEAD_MIN_SAVING_WON, True),
            (clients.TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS + 1, clients.TRANSIT_FARE_LEAD_MIN_SAVING_WON, False),
            (clients.TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS, clients.TRANSIT_FARE_LEAD_MIN_SAVING_WON - 1, False),
            (0, clients.TRANSIT_FARE_LEAD_MIN_SAVING_WON, True),
        ],
    )
    def test_thresholds_are_inclusive(self, upstream, extra, saving, leads):
        # 같은 시간이면 key 순으로 A 가 가장 빠른 경로다.
        items = transit(upstream, [
            route([("bus", "A")], 1200, 2000),
            route([("bus", "B")], 1200 + extra, 2000 - saving),
        ])

        assert keys(items)[0] == ("B" if leads else "A")
        assert ("fare_saving" in items[0]) is leads

    def test_small_differences_like_subway_vs_bus_do_not_reorder(self, upstream):
        """지하철 1,550원과 버스 1,500원, 거리 추가요금 같은 차이는 순서를 바꾸지 않는다."""
        items = transit(upstream, [
            route([("subway", "2호선")], 1200, 1550),
            route([("bus", "5511")], 1260, 1500),
        ])

        assert keys(items)[0] == "2호선"
        assert all("fare_saving" not in item for item in items)

    def test_the_fastest_qualifying_route_leads_not_the_cheapest(self, upstream):
        items = transit(upstream, [
            route([("bus", "광역")], 1200, 3000),
            route([("bus", "마을")], 1480, 1200),  # 더 싸지만 4분 40초 더 걸린다
            route([("bus", "지선")], 1320, 1500),  # 2분 더 걸린다
        ])

        assert keys(items)[:2] == ["지선", "광역"]
        assert items[0]["fare_saving"]["won"] == 1500

    def test_unknown_fares_are_never_compared(self, upstream):
        # 가장 빠른 경로의 요금을 모르면 싸다고 할 기준이 없다.
        items = transit(upstream, [
            route([("bus", "F")], 1200, None),
            route([("bus", "C")], 1260, 1000),
        ])
        assert keys(items)[0] == "F"
        # 요금을 모르는 경로는 싸다고 앞세우지 않는다.
        items = transit(upstream, [
            route([("bus", "F")], 1200, 3000),
            route([("bus", "C")], 1260, None),
        ])
        assert keys(items)[0] == "F"
        assert all("fare_saving" not in item for item in items)

    def test_lead_keeps_its_slot_when_other_axes_fill_the_list(self, upstream):
        """뒤 기준들이 7칸을 다 채워도 앞세운 경로는 빠지지 않는다."""
        routes = [
            route([("bus", "F")], 1200, 2800),
            route([("bus", "C")], 1290, 1500),
            *(route([("bus", f"B{i}"), ("subway", f"S{i}")], 1210 + i, 2800, 1) for i in range(10)),
        ]

        items = transit(upstream, routes)

        assert len(items) == clients.CANDIDATE_LIMITS["transit"]
        assert keys(items)[:2] == ["C", "F"]

    def test_subway_only_badge_survives_next_to_the_fare_badge(self, upstream):
        items = transit(upstream, [
            route([("bus", "광역")], 1200, 3000),
            route([("subway", "2호선")], 1300, 1550, 1, walk=300),
        ])

        assert items[0]["badges"][0] == "1,450원 절약"
        assert items[0]["badges"][-1] == clients.SUBWAY_ONLY_BADGE


class TestRecommendedCandidate:
    LEAD = {"key": "transit:C", "kind": "transit", "minutes": 18, "transfers": 0,
            "fare_saving": {"compared_key": "transit:F", "won": 1300, "extra_minutes": 3}}
    FASTEST = {"key": "transit:F", "kind": "transit", "minutes": 15, "transfers": 0}

    def test_lead_replaces_the_fastest_transit(self):
        assert clients.recommended_candidate([self.FASTEST, self.LEAD])["key"] == "transit:C"

    def test_a_faster_car_is_still_the_fastest(self):
        car = {"key": "car", "kind": "car", "minutes": 10, "transfers": 0}
        assert clients.recommended_candidate([self.FASTEST, self.LEAD, car])["key"] == "car"

    def test_free_mode_faster_than_the_lead_wins(self):
        """15분 비싼 버스 대신이라면, 18분 싼 버스보다 16분 도보가 더 빠르고 더 싸다."""
        walk = {"key": "walk", "kind": "walk", "minutes": 16, "transfers": 0}
        assert clients.recommended_candidate([self.FASTEST, self.LEAD, walk])["key"] == "walk"
        tie = dict(walk, minutes=18)
        assert clients.recommended_candidate([self.FASTEST, self.LEAD, tie])["key"] == "transit:C"

    def test_a_slower_taxi_does_not_replace_the_lead(self):
        car = {"key": "car", "kind": "car", "minutes": 16, "transfers": 0, "fare": 9000}
        assert clients.recommended_candidate([self.FASTEST, self.LEAD, car])["key"] == "transit:C"

    def test_without_a_lead_it_is_the_fastest(self):
        other = {"key": "transit:G", "kind": "transit", "minutes": 15, "transfers": 1}
        assert clients.recommended_candidate([other, self.FASTEST])["key"] == "transit:F"
        assert clients.recommended_candidate([]) is None


def full_upstream(monkeypatch, car=None):
    """도보는 먼 거리(40분), 자전거는 없음. `car` 가 None 이면 자동차 조회가 실패한다."""
    calls = []
    responses = {
        clients.TRANSIT_URL: {"status": "OK", "routes": UAT_ROUTES},
        clients.WALK_URL: {
            "status": "OK", "route": {"properties": {"totalTime": 2400, "totalDistance": 2500}},
        },
        clients.BICYCLE_URL: None,
        clients.CAR_URL: car,
    }

    def get(url):
        calls.append(url.split("?")[0])
        data = responses[url.split("?")[0]]
        return data, data is None

    monkeypatch.setattr(clients, "_get", get)
    monkeypatch.setattr("apps.routing.realtime.enrich_candidates", lambda items: None)
    return calls


def test_candidates_keep_the_lead_first_among_transit_after_the_global_sort(monkeypatch):
    car = {"routes": [{"summary": {"duration": 600, "distance": 3000, "fare": {"taxi": 7000}}}]}
    full_upstream(monkeypatch, car=car)

    candidates, degraded = clients.route_candidates(*START, *END)

    assert not degraded
    assert [c["key"] for c in candidates][:3] == ["car", "transit:5511", "transit:3500"]
    # 자동차가 가장 빠르면 기본도 자동차다. 요금 규칙은 대중교통끼리만 본다.
    assert clients.recommended_candidate(candidates)["key"] == "car"


def test_best_route_for_events_without_a_choice_takes_the_lead(monkeypatch):
    """경로를 고르지 않은 일정의 알람 경로도 같은 규칙이다. 3분 느린 경로라 알람이 늦어지지 않는다."""
    calls = full_upstream(monkeypatch)

    chosen, degraded = clients.best_route(*START, *END)

    assert not degraded
    assert chosen["key"] == "transit:5511"
    assert calls == [clients.WALK_URL, clients.TRANSIT_URL]


@pytest.mark.django_db
@pytest.mark.integration
def test_candidates_api_adds_recommended_key_next_to_fastest_key(monkeypatch, django_user_model):
    full_upstream(monkeypatch)
    user = django_user_model.objects.create_user(email="fare@example.com", password="Test12345")
    user.profile.home_lat, user.profile.home_lng = START
    user.profile.save()
    api = APIClient()
    api.force_authenticate(user)

    response = api.get("/api/routes/candidates", {"dest_lat": END[0], "dest_lng": END[1]})

    assert response.status_code == 200
    body = response.data
    # `fastest_key` 는 뜻이 그대로다(전체 최단). 기본 선택은 새 필드다.
    assert body["fastest_key"] == "transit:3500"
    assert body["recommended_key"] == "transit:5511"
    assert [c["key"] for c in body["transit"]][:2] == ["transit:5511", "transit:3500"]
    assert body["transit"][0]["fare_saving"]["compared_key"] == "transit:3500"
    assert body["preferred_key"] is None


@pytest.mark.django_db
@pytest.mark.integration
def test_recommended_key_is_null_without_candidates(monkeypatch, django_user_model):
    monkeypatch.setattr(clients, "route_candidates", lambda **kw: ([], True))
    user = django_user_model.objects.create_user(email="fare2@example.com", password="Test12345")
    user.profile.home_lat, user.profile.home_lng = START
    user.profile.save()
    api = APIClient()
    api.force_authenticate(user)

    response = api.get("/api/routes/candidates", {"dest_lat": END[0], "dest_lng": END[1]})

    assert response.status_code == 200
    assert response.data["fastest_key"] is None
    assert response.data["recommended_key"] is None
