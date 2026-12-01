# Partly AI-generated (Claude)
"""앱 DTO ↔ 서버 응답 필드 계약 — 카카오가 있어야 하는 0.21.0 · 0.22.0 응답 (P28 · N34).

`scripts/check_app_contract.py` 는 살아 있는 서버를 상대로 돈다. CI 에는 카카오 키가 없어서 알람 계획이
`route_failed` 가 되고, 계산된 계획이 있어야 나오는 응답(직접 정한 알람 · 확인 · "바꿀까요" 제안 · 휠
확률표)과 경로 후보(기본 선택 · 지하철만 배지 · 도착 시각 맞춤)는 거기서 볼 수 없다. 여기서는 카카오를
가짜로 바꿔(다른 테스트와 같은 방법: `services.clients.best_route` · `clients._get`) 같은 비교를 한다.

비교 규칙은 살아 있는 검사와 같다: 앱 Kotlin DTO 의 와이어 이름(`@SerializedName`)이 응답 키에 **모두**
있어야 한다. 서버가 키 이름을 바꾸거나 빼면, 또는 앱이 DTO 이름을 바꾸면 CI 의 pytest 잡이 실패한다.
파서는 `scripts/_kotlin_dto.py` 하나를 같이 쓴다.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from rest_framework.test import APIClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import _kotlin_dto as kt  # noqa: E402

if not kt.APP_SRC.exists():  # pragma: no cover - 저장소 전체를 받은 CI 와 개발 PC 에는 늘 있다
    pytest.skip("앱 소스(APP/)가 없다", allow_module_level=True)

from apps.events.models import Event, Place  # noqa: E402
from apps.planning import services  # noqa: E402
from apps.routing import clients  # noqa: E402
from apps.routing.models import RouteCorrection  # noqa: E402
from apps.routing.tests.test_transit_display import END, START, route  # noqa: E402
from apps.routines.models import RoutineBlock  # noqa: E402

KST = timezone(timedelta(hours=9))
EVENTS_API = kt.REMOTE / "EventsApi.kt"
RISK_API = kt.REMOTE / "RiskOptionsDto.kt"
# 노선 칸(`vehicle` · `stops` · `arrivals` …)이 있는 구간. `RouteSegmentDto.kind` 주석과 같다.
RIDES = {"bus", "subway"}
# 탈것 구간 중 그때그때 붙는 칸. 실시간 도착(`arrivals` · `headway_minutes`)은 서울 열린데이터 키가 있을
# 때만, 안내 문장(`guidance`)은 카카오가 줄 때만 온다. 앱은 없으면 null 로 받는다(RouteSegmentDto 주석).
# 여기서는 실시간 조회를 끈다 — 이 칸들의 이름은 이 검사가 보지 않는다(docs/iter5/server-p28.md).
LIVE_ONLY = {"guidance", "arrivals", "headway_minutes"}


def dto(path: Path, name: str) -> list[str]:
    return kt.dto_wire_names(path, name)


def assert_reads(label: str, path: Path, name: str, payload: dict, *, ignore=frozenset()) -> None:
    assert isinstance(payload, dict), f"{label}: 응답이 객체가 아니다 ({payload!r})"
    missing = kt.missing(dto(path, name), payload, ignore=set(ignore))
    assert not missing, f"{label}: 앱 {name} 이 읽는 {missing} 가 응답에 없다. 키={sorted(payload)}"


# ---------------------------------------------------------------------------
# 파서 자체 — 이름이 바뀌면 정말 잡는가
# ---------------------------------------------------------------------------


def test_a_renamed_wire_name_is_reported_missing(tmp_path):
    source = tmp_path / "Sample.kt"
    source.write_text(
        """
        data class SampleDto(
            /** 주석 안의 val ignored: Int 는 필드가 아니다 */
            @SerializedName("user_alarm_at") val userAlarmAt: String? = null,
            val kind: String? = null, // val trailing: Int
            val rows: List<Map<String, Int>> = emptyList(),
        )
        """,
        encoding="utf-8",
    )
    assert kt.dto_wire_names(source, "SampleDto") == ["user_alarm_at", "kind", "rows"]
    server = {"user_alarm": "2026-12-01T07:00:00+09:00", "kind": "x", "rows": []}
    assert kt.missing(kt.dto_wire_names(source, "SampleDto"), server) == ["user_alarm_at"]


# ---------------------------------------------------------------------------
# 알람 직접 정하기 · 확인 · 제안 · 위험 옵션 (BE-H3a/b/c/d/e/f, BE-P100)
# ---------------------------------------------------------------------------


@pytest.fixture
def planned(django_user_model, monkeypatch):
    """계산된 계획이 있는 일정. 경로는 가짜다(카카오 0회)."""
    user = django_user_model.objects.create_user(email="contract-alarm@example.com", password="x")
    profile = user.profile
    profile.home_lat, profile.home_lng, profile.home_label = START[0], START[1], "신림역"
    profile.save()
    place = Place.objects.create(name="학교", lat=END[0], lng=END[1])
    start = (datetime.now(KST) + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)
    event = Event.objects.create(user=user, place=place, title="수업", start_at=start)
    # 준비 · 이동 둘 다 변동 폭이 있어야 확률과 휠 표가 나온다.
    RoutineBlock.objects.create(user=user, name="샤워", default_min_minutes=10, default_max_minutes=30)
    RouteCorrection.objects.create(
        route_signature="transit:test", mode="transit", factor=1.2, sd_minutes=6, sample_count=20,
    )
    trip = {"minutes": 20, "mode": "transit", "key": "transit:test", "source": "kakao"}
    monkeypatch.setattr(services.clients, "best_route", lambda **kw: (dict(trip), False))
    monkeypatch.setattr(services.clients, "resolve_route", lambda *a, **kw: (dict(trip), False))
    services.compute_and_store(event, trigger="create")
    client = APIClient()
    client.force_authenticate(user)
    return client, event, trip


def plan_of(response) -> dict:
    assert response.status_code == 200, response.content
    return response.json()["alarm_plan"]


@pytest.mark.django_db
@pytest.mark.integration
def test_alarm_control_responses_match_app_dtos(planned):
    client, event, trip = planned
    alarm = f"/api/events/{event.pk}/alarm"
    time_body, confirm_body, answer_body = (
        dto(EVENTS_API, "AlarmTimeRequest"), dto(EVENTS_API, "AlarmConfirmRequest"),
        dto(EVENTS_API, "AlarmProposalAnswer"),
    )

    body = client.get(f"/api/events/{event.pk}").json()
    assert_reads("일정", EVENTS_API, "EventDto", body, ignore={"lateness_sensitivity"})
    plan = body["alarm_plan"]
    assert plan["status"] == "ok"
    assert_reads("계산된 알람 계획", EVENTS_API, "AlarmPlanDto", plan)
    # 11-20 BE-H3f: 울릴 시각의 준비 분은 준비 단계가 있으면 값이 있다.
    assert plan["effective_prep_minutes"] is not None

    picked = datetime.fromisoformat(plan["alarm_at"]) + timedelta(minutes=10)
    plan = plan_of(client.put(f"{alarm}/time", {time_body[0]: picked.isoformat()}, format="json"))
    assert_reads("직접 정한 시각", EVENTS_API, "AlarmPlanDto", plan)
    assert plan["alarm_source"] == "user" and plan["user_alarm_probability"] is not None

    plan = plan_of(client.post(f"{alarm}/confirm", {confirm_body[0]: plan["effective_alarm_at"]}, format="json"))
    assert plan["alarm_confirmed"] is True and plan["alarm_confirmed_at"]

    # 직접 정한 시각의 확률이 70% 아래로 떨어지면 "바꿀까요" 제안이 생긴다(BE-H3d).
    trip["minutes"] = 45
    plan = plan_of(client.post(f"/api/events/{event.pk}/recompute"))
    proposal = plan["alarm_proposal"]
    assert_reads("바꿀까요 제안", EVENTS_API, "AlarmProposalDto", proposal)
    assert proposal["kind"] in {"recommended_moved", "user_low_probability"}

    plan = plan_of(client.post(
        f"{alarm}/proposal/accept", {answer_body[0]: proposal["proposed_alarm_at"]}, format="json",
    ))
    assert plan["alarm_proposal"] is None and plan["effective_alarm_at"] == proposal["proposed_alarm_at"]

    plan = plan_of(client.delete(f"{alarm}/time"))
    assert_reads("추천으로 되돌림", EVENTS_API, "AlarmPlanDto", plan)
    assert plan["alarm_source"] == "recommended"


@pytest.mark.django_db
@pytest.mark.integration
def test_risk_options_match_app_dtos(planned):
    client, event, _ = planned
    response = client.get(f"/api/events/{event.pk}/risk-options")
    assert response.status_code == 200, response.content
    body = response.json()
    assert_reads("위험 옵션", RISK_API, "RiskOptionsDto", body)
    assert body["options"], body
    for option in body["options"]:
        assert_reads("위험 옵션 칸", RISK_API, "RiskOptionDto", option)
    # BE-H3c: 휠 시각의 확률 표. 앱은 `whole[i]` 를 i 분 전의 확률로 읽는다.
    table = body["probability_table"]
    assert_reads("휠 확률 표", RISK_API, "ProbabilityTableDto", table)
    assert isinstance(table["whole"], list) and table["whole"]
    assert all(isinstance(v, int) and 0 <= v <= 99 for v in table["whole"])
    # BE-H3e: "추천" 칸은 고를 수 있는 칸 중 하나다.
    assert body["recommended_key"] in {option["key"] for option in body["options"]}
    # 준비 · 이동 변동 폭이 둘 다 있으니 분포도 온다. 비면 이 검사가 분포 필드를 못 본다.
    assert body["distribution"] is not None, body
    assert_reads("분포", RISK_API, "RiskDistributionDto", body["distribution"])
    assert body["distribution"]["bins"]
    for row in body["distribution"]["bins"]:
        assert_reads("분포 칸", RISK_API, "RiskBinDto", row)


# ---------------------------------------------------------------------------
# 경로 후보 — 기본 선택(BE-PREF) · 배지(BE-BADGE) · 요금(BE-FARE) · 도착 시각 맞춤(BE-11)
# ---------------------------------------------------------------------------


@pytest.fixture
def candidates_api(django_user_model, monkeypatch):
    user = django_user_model.objects.create_user(email="contract-routes@example.com", password="x")
    user.profile.home_lat, user.profile.home_lng = START
    user.profile.home_label = "신림역"
    user.profile.save()
    client = APIClient()
    client.force_authenticate(user)
    monkeypatch.setattr("apps.routing.realtime.enrich_candidates", lambda items: None)
    responses = {
        clients.TRANSIT_URL: {"status": "OK", "routes": [route("5511", 1500), route("5513", 1620)]},
        clients.WALK_URL: {
            "status": "OK", "route": {"properties": {"totalTime": 2400, "totalDistance": 2500}},
        },
        clients.BICYCLE_URL: {
            "status": "OK", "route": {"properties": {"totalTime": 1100, "totalDistance": 2800}},
        },
    }
    monkeypatch.setattr(clients, "_get", lambda url: (responses.get(url.split("?")[0]), url.split("?")[0] not in responses))
    return client, user


@pytest.mark.django_db
@pytest.mark.integration
def test_route_candidates_match_app_dtos(candidates_api):
    client, user = candidates_api
    # 같은 출발지 → 같은 목적지로 다녀온 이동이 있으면 그 경로가 기본 선택이다(BE-PREF).
    first = client.get("/api/routes/candidates", {"dest_lat": END[0], "dest_lng": END[1]}).json()
    chosen = first["transit"][0]["key"]
    Event.objects.create(
        user=user, title="지난 수업", start_at=datetime.now(KST) - timedelta(days=1), route_key=chosen,
        place=Place.objects.create(name="학교", lat=END[0], lng=END[1]),
    )
    arrive_by = (datetime.now(KST) + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    response = client.get(
        "/api/routes/candidates",
        {"dest_lat": END[0], "dest_lng": END[1], "arrive_by": arrive_by.isoformat()},
    )
    assert response.status_code == 200, response.content
    body = response.json()
    assert_reads("경로 후보", EVENTS_API, "RouteCandidateResponse", body)
    assert body["preferred_key"] == chosen and body["preferred_match"] == "same_route"
    assert_reads("출발지", EVENTS_API, "RouteOriginDto", body["origin"])

    # 그 후보에만 오는 칸. 앱은 없으면 null 로 받고 칸을 그리지 않는다: 합친 대중교통 후보의 범위
    # (`minutes_max`), 자전거도로 비율(`bike_road_percent`), 배지(`badges`, 대중교통만 — 없으면 `reason`),
    # 묶인 후보의 key 목록(`member_keys`, 대중교통 묶음만 — 앱은 null 로 받는다).
    optional = {"minutes_max", "bike_road_percent", "badges", "member_keys"}
    kinds, rides = set(), 0
    for item in body["results"]:
        kinds.add(item["kind"])
        assert_reads(f"{item['kind']} 후보", EVENTS_API, "RouteCandidateDto", item, ignore=optional)
        # BE-11: 도착 목표를 보내면 출발 · 도착 시각이 붙는다.
        assert datetime.fromisoformat(item["arrive_at"]) == arrive_by
        if item["kind"] == "transit":
            assert isinstance(item["badges"], list), item
        for segment in item.get("segments") or []:
            if segment["kind"] in RIDES:
                assert_reads(
                    f"{item['kind']} 탈것 구간", EVENTS_API, "RouteSegmentDto", segment, ignore=LIVE_ONLY,
                )
                rides += 1
            else:
                # 도보 · 대기 · 자전거 구간에는 노선 칸이 없다. 앱은 null 로 받고 막대만 그린다.
                assert not kt.missing(["kind", "seconds", "label"], segment), segment
    assert {"transit", "walk", "bicycle"} <= kinds
    assert rides, "탈것 구간을 하나도 보지 못했다"
    transit = body["transit"][0]
    # BE-FARE: 요금은 숫자이거나 null(0 으로 바꾸지 않는다).
    assert transit["fare"] is None or isinstance(transit["fare"], int)


# ---------------------------------------------------------------------------
# 다녀온 경로 (routes/history, 0.21.0)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.integration
def test_route_history_items_match_app_dtos(django_user_model):
    user = django_user_model.objects.create_user(email="contract-history@example.com", password="x")
    user.profile.home_lat, user.profile.home_lng, user.profile.home_label = START[0], START[1], "신림역"
    user.profile.save()
    place = Place.objects.create(name="학교", lat=END[0], lng=END[1], kakao_place_id="contract-1")
    Event.objects.create(
        user=user, place=place, title="지난 수업", route_key="transit:5511",
        start_at=datetime.now(KST) - timedelta(days=1),
    )
    client = APIClient()
    client.force_authenticate(user)
    response = client.get("/api/routes/history", {"sort": "recent", "limit": 10})
    assert response.status_code == 200, response.content
    body = response.json()
    assert_reads("다녀온 경로", EVENTS_API, "RouteHistoryResponse", body)
    assert len(body["results"]) == 1
    item = body["results"][0]
    assert_reads("다녀온 경로 항목", EVENTS_API, "RouteHistoryItemDto", item)
    # 출발지 · 도착지가 같은 DTO 를 쓴다. `label` 은 출발지에만 있고 앱은 도착지의 `name` 을 쓴다.
    assert_reads("도착지", EVENTS_API, "RouteHistoryEndpointDto", item["destination"], ignore={"label"})
    assert item["route_key"] == "transit:5511" and item["destination"]["kind"] == "place"


# ---------------------------------------------------------------------------
# 0.23.0 이 더한 칸 (알파 테스트 12-01, docs/iter5/alpha-feedback-server.md)
#
# 앱 DTO 에는 아직 없다. 위의 비교(앱이 읽는 이름이 응답에 있는가)는 앱이 읽기 시작할 때 저절로 덮는다.
# 그 전까지 서버가 약속한 이름과 모양이 응답에 있는지 여기서 본다.
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.integration
def test_0_23_plan_fields_alarm_scope_and_late_alarm_log(planned):
    client, event, _ = planned
    plan = client.get(f"/api/events/{event.pk}").json()["alarm_plan"]
    # 버퍼 없는 마지막 출발 시각은 계획한 출발 시각보다 늦다.
    assert datetime.fromisoformat(plan["last_depart_at"]) > datetime.fromisoformat(plan["depart_by"])

    picked = datetime.fromisoformat(plan["alarm_at"]) - timedelta(minutes=10)
    res = client.put(
        f"/api/events/{event.pk}/alarm/time", {"alarm_at": picked.isoformat(), "scope": "this"}, format="json",
    )
    assert res.status_code == 200, res.content
    assert client.delete(f"/api/events/{event.pk}/alarm/time?scope=following").status_code == 200
    # 0.22.0 서버는 `scope` 를 버리고 200 이다. 0.23.0 은 값을 본다.
    bogus = client.put(
        f"/api/events/{event.pk}/alarm/time", {"alarm_at": picked.isoformat(), "scope": "all"}, format="json",
    )
    assert bogus.status_code == 400 and "scope" in bogus.json()["error"]["details"]

    late = {
        "event": event.pk, "kind": "late_fired", "client_uuid": "contract-late",
        "occurred_at": plan["last_depart_at"], "alarm_at": plan["last_depart_at"],
    }
    assert client.post("/api/alarm-logs/batch", {"logs": [late]}, format="json").status_code == 201


@pytest.mark.django_db
@pytest.mark.integration
def test_0_23_candidate_extra_and_block_weekdays(candidates_api):
    client, _ = candidates_api
    body = client.get("/api/routes/candidates", {"dest_lat": END[0], "dest_lng": END[1]}).json()
    assert body["results"] and all(isinstance(item["extra"], bool) for item in body["results"])

    block = client.post(
        "/api/routines/blocks",
        {"name": "샤워", "default_min_minutes": 10, "default_max_minutes": 15, "weekdays": [4, 0]},
        format="json",
    )
    assert block.status_code == 201, block.content
    assert block.json()["weekdays"] == [0, 4]
