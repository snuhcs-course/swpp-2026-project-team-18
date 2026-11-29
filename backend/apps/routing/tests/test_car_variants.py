# Partly AI-generated (Claude)
"""자동차 후보 여러 개(BE-8, US-9).

카카오 모빌리티 길찾기를 기준(`priority`)마다 한 번씩 부르고 같은 길은 하나만 남긴다. 실측(2026-11-29)에서
`alternatives=true` 는 경로를 1개만 줬고, `TIME` 은 `RECOMMEND` 와 같은 길, `DISTANCE` 만 다른 길이었다.
그래서 추천("car") · 최단 거리("car:distance") 두 기준이다. "car" 는 전과 같이 추천 경로라 저장된 선택이
그대로 맞는다.

응답은 그날 받은 원문을 줄인 것(`fixtures/kakao_car_priorities.json`, 키 · trans_id · 안내 문장 없음)이다.
테스트는 외부를 부르지 않는다.
"""

import json
import pathlib
import urllib.parse
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.events import views
from apps.events.serializers import EventWriteSerializer
from apps.routing import clients
from apps.routing.models import CAR, travel_kind

FIXTURE = json.loads(
    (pathlib.Path(__file__).parent / "fixtures" / "kakao_car_priorities.json").read_text()
)
# 서울대입구역 → 강남역(공공장소).
START, END = (37.481247, 126.952739), (37.497952, 127.027619)


@pytest.fixture
def mobility(monkeypatch):
    """`priority` 별로 실측 응답을 준다. `responses[priority] = None` 이면 그 기준이 실패한다."""
    responses = {p: FIXTURE[p] for p in ("RECOMMEND", "TIME", "DISTANCE")}
    calls = []

    def get(url):
        base, _, query = url.partition("?")
        assert base == clients.CAR_URL
        priority = urllib.parse.parse_qs(query)["priority"][0]
        calls.append(priority)
        data = responses.get(priority)
        return data, data is None

    monkeypatch.setattr(clients, "_get", get)
    return responses, calls


class TestCarCandidates:
    def test_recommend_and_distance_are_two_cards(self, mobility):
        _, calls = mobility

        items = clients._car_candidates(*START, *END)

        assert [c["key"] for c in items] == ["car", "car:distance"]
        recommend, distance = items
        assert (recommend["minutes"], recommend["distance_m"], recommend["fare"]) == (24, 9190, 11800)
        assert (distance["minutes"], distance["distance_m"], distance["fare"]) == (26, 8172, 12000)
        # 추천 경로는 전과 같다. 다른 기준은 카드 한 줄에 이름이 보인다.
        assert recommend["detail"] == "택시 예상액"
        assert distance["detail"] == "최단 거리 · 택시 예상액"
        assert {c["kind"] for c in items} == {CAR}
        assert {c["mode"] for c in items} == {"자동차"}
        assert "반포대로" in recommend["road_names"] and "과천대로" in distance["road_names"]
        # TIME 은 부르지 않는다(실측에서 추천과 같은 길).
        assert calls == ["RECOMMEND", "DISTANCE"]

    def test_time_priority_from_the_probe_is_the_same_route_as_recommend(self, mobility):
        """실측 TIME 응답은 거리 · 도로가 같고 1초 차이다. 같은 길로 보고 하나만 남긴다."""
        responses, _ = mobility
        responses["DISTANCE"] = FIXTURE["TIME"]

        assert [c["key"] for c in clients._car_candidates(*START, *END)] == ["car"]

    def test_a_route_over_the_tolerance_is_kept(self, mobility):
        responses, _ = mobility
        longer = json.loads(json.dumps(FIXTURE["RECOMMEND"]))
        longer["routes"][0]["summary"]["distance"] += clients.CAR_SAME_ROUTE_MAX_DISTANCE_DIFF_M + 1
        responses["DISTANCE"] = longer

        assert [c["key"] for c in clients._car_candidates(*START, *END)] == ["car", "car:distance"]

    def test_failed_recommend_skips_the_other_priorities(self, mobility):
        responses, calls = mobility
        responses["RECOMMEND"] = None

        assert clients._car_candidates(*START, *END) == []
        assert calls == ["RECOMMEND"]

    def test_failed_distance_keeps_the_recommended_route(self, mobility):
        responses, _ = mobility
        responses["DISTANCE"] = {"routes": []}

        assert [c["key"] for c in clients._car_candidates(*START, *END)] == ["car"]

    def test_keys_are_stable_and_within_the_car_limit(self):
        assert clients.CAR_VARIANTS[0][:2] == ("car", "RECOMMEND")
        assert len(clients.CAR_VARIANTS) <= clients.CANDIDATE_LIMITS["car"]
        assert all(key == "car" or key.startswith("car:") for key in clients.CAR_KEYS)


class TestResolveChosenCarRoute:
    @pytest.mark.parametrize(("key", "priority"), [("car", "RECOMMEND"), ("car:distance", "DISTANCE")])
    def test_one_call_with_the_chosen_priority(self, mobility, key, priority):
        _, calls = mobility

        route, degraded = clients.resolve_route(key, *START, *END)

        assert not degraded
        assert route["key"] == key
        assert route["path"] and route["path_distance_m"]
        assert calls == [priority]

    def test_unknown_car_variant_is_not_resolved(self, mobility):
        _, calls = mobility

        assert clients.resolve_route("car:time", *START, *END) == (None, True)
        assert calls == []


@pytest.mark.parametrize("key", ["car", "car:distance"])
def test_car_keys_are_accepted_where_route_keys_are_checked(key):
    assert EventWriteSerializer().validate_route_key(key) == key
    assert views._is_route_key(key)
    assert travel_kind(key) == CAR


@pytest.mark.parametrize("key", ["car:", "car:time", "car:anything"])
def test_unknown_car_keys_are_rejected(key):
    from rest_framework.exceptions import ValidationError

    with pytest.raises(ValidationError):
        EventWriteSerializer().validate_route_key(key)
    assert not views._is_route_key(key)


def test_route_candidates_list_both_cars(monkeypatch, mobility):
    responses, calls = mobility
    real_get = clients._get

    def get(url):
        if url.startswith(clients.CAR_URL):
            return real_get(url)
        calls.append(url.split("?")[0])
        if url.startswith(clients.WALK_URL):
            return {"status": "OK", "route": {"properties": {"totalTime": 7200, "totalDistance": 9000}}}, False
        return None, True

    monkeypatch.setattr(clients, "_get", get)
    monkeypatch.setattr("apps.routing.realtime.enrich_candidates", lambda items: None)

    candidates, degraded = clients.route_candidates(*START, *END)

    assert [c["key"] for c in candidates if c["kind"] == "car"] == ["car", "car:distance"]
    assert candidates[0]["key"] == "car" and candidates[0]["reason"] == "가장 빠름"
    # 대중교통 · 도보 · 자전거 · 자동차 2기준 = 5회.
    assert len(calls) == 5


@pytest.mark.django_db
@pytest.mark.integration
def test_event_with_the_distance_route_is_planned_on_that_route(mobility, django_user_model):
    _, calls = mobility
    user = django_user_model.objects.create_user(email="car@example.com", password="Test12345")
    user.profile.home_lat, user.profile.home_lng = START
    user.profile.onboarding_prep_min = 30
    user.profile.save()
    api = APIClient()
    api.force_authenticate(user)
    start_at = (timezone.now() + timedelta(days=3)).replace(microsecond=0).isoformat()

    res = api.post(
        "/api/events",
        {
            "title": "차로", "start_at": start_at, "route_key": "car:distance",
            "place": {"name": "강남역", "lat": END[0], "lng": END[1], "address": "서울 강남구"},
        },
        format="json",
    )

    assert res.status_code == 201, res.data
    assert res.data["alarm_plan"]["status"] == "ok"
    from apps.planning.models import AlarmPlan

    plan = AlarmPlan.objects.get(event_id=res.data["id"])
    assert plan.route_key == "car:distance"
    assert plan.route_detail == "최단 거리 · 택시 예상액"
    assert calls == ["DISTANCE"]
