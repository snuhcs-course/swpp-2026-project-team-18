# Partly AI-generated (Claude)
"""대중교통 후보를 다양하게 고르기(사용자 요청 10-29).

상한은 없다(알파 테스트 12-01, 전에는 7개). 기준별 대표(최단·환승·도보·지하철만·버스만·섞음·요금)를
먼저 담고, 그다음 첫 차가 아직 없는 경로를 빠른 순으로, 그다음 이미 고른 경로에 없는 노선이 많은
것부터 담는다. 너무 느린 경로는 환승 최소 대표 말고는 맨 뒤에 빠른 순으로 두고 비교 배지를 주지 않는다.
"""

from unittest.mock import Mock

import pytest

from apps.routing import clients

START, END = (37.48, 126.93), (37.50, 126.95)

KIND = {"bus": "BUS", "subway": "SUBWAY"}


def route(legs, seconds=1200, fare=1500, transfers=0, walk=0):
    """`legs` = [("bus", "5511"), ("subway", "2호선")]. `walk` 초만큼 환승 도보를 붙인다."""
    ride = (seconds - 120 - walk) // len(legs)
    steps = []
    for i, (kind, name) in enumerate(legs):
        step = {
            "properties": {
                "type": KIND[kind],
                "time": ride,
                "vehicles": [{"name": name, "type": "지선" if kind == "bus" else ""}],
            }
        }
        if i == 0:
            # 첫 승차점이 출발지라 앞 도보는 0 이다.
            step["path"] = {"points": [[START[1], START[0]], [END[1], END[0]]]}
        steps.append(step)
    if walk:
        steps.append({"properties": {"type": "WALKING", "time": walk}})
    return {
        "properties": {
            "totalTime": seconds,
            "totalDistance": 3000,
            "transfers": transfers,
            "fare": {"value": fare},
        },
        "steps": steps,
    }


@pytest.fixture
def upstream(monkeypatch):
    data = {"status": "OK", "routes": []}
    get = Mock(return_value=(data, False))
    monkeypatch.setattr(clients, "_get", get)
    return data, get


def pick(upstream, routes) -> list[str]:
    upstream[0]["routes"] = routes
    items, degraded = clients._transit_candidates(*START, *END)
    assert not degraded
    return [item["key"].removeprefix("transit:") for item in items]


def test_five_slots_hold_one_route_per_axis(upstream):
    routes = [
        route([("bus", "M"), ("subway", "2호선")], 1200, 1550, 1, walk=600),  # 최단(섞음 몫도)
        route([("bus", "D")], 1700, 1500, 0, walk=600),
        route([("subway", "S")], 1500, 1650, 0, walk=60),  # 환승 최소(동률 중 빠른)·도보·지하철만
        route([("bus", "C"), ("bus", "C2")], 1650, 1400, 1, walk=600),  # 버스만·요금 최소
        route([("bus", "F1"), ("subway", "F2")], 1210, 1550, 1, walk=600),
    ]
    keys = pick(upstream, routes)
    # 남는 두 칸은 새 노선이 둘인 F1>F2, 그다음 D 다.
    assert keys == ["M>2호선", "S", "C>C2", "F1>F2", "D"]
    upstream[1].assert_called_once()


def test_routes_after_the_seven_representatives_are_extra(upstream):
    routes = [route([("bus", f"R{i}")], 1200 + i * 10) for i in range(9)]
    upstream[0]["routes"] = routes
    items, _ = clients._transit_candidates(*START, *END)
    assert [item["extra"] for item in items] == [False] * 7 + [True] * 2


def test_slow_routes_stay_extra_when_there_are_fewer_than_seven(monkeypatch):
    """25·28·45분. 7개 상한 때는 45분을 버렸다(1.5배 이상). 0.18.0 앱이 전에 없던 카드를 보이지 않게,
    앞 칸에 오더라도 `extra` 이고 응답에서도 대표 뒤다(12-01 리뷰)."""
    transit = {
        "status": "OK",
        "routes": [
            route([("bus", "S")], 2700, transfers=1),
            route([("bus", "A"), ("bus", "a")], 1500, transfers=1),
            route([("bus", "B"), ("bus", "b")], 1680, transfers=1),
        ],
    }
    monkeypatch.setattr(
        clients, "_get", lambda url: (transit, False) if url.startswith(clients.TRANSIT_URL) else (None, True)
    )
    enriched = []
    monkeypatch.setattr("apps.routing.realtime.enrich_candidates", lambda items: enriched.extend(items))

    items, _ = clients.route_candidates(*START, *END)

    keys = [item["key"].removeprefix("transit:") for item in items]
    assert keys == ["A>a", "B>b", "S"]
    assert [item["extra"] for item in items] == [False, False, True]
    assert [item["key"] for item in enriched] == ["transit:A>a", "transit:B>b"]


def test_extra_route_never_becomes_the_default(monkeypatch):
    """분은 반올림이라 대표 밖 경로가 가장 빠른 경로와 같은 분에 환승이 적을 수 있다. 기본 선택은 0.18.0 앱이
    그리는 후보에서만 고른다(12-01 리뷰)."""
    routes = [
        route([("bus", "A"), ("subway", "2호선"), ("bus", "B")], 1200, transfers=2),  # 20분 · 환승 2
        route([("bus", "D")], 2400, transfers=0),  # 환승 최소(느려도 대표)
        *(route([("bus", f"P{i}"), ("bus", f"Q{i}")], 1260 + i * 30, transfers=1) for i in range(6)),
        route([("bus", "A"), ("subway", "3호선")], 1229, transfers=1),  # 20분 · 환승 1, 첫 차 A 가 이미 보임
    ]
    transit = {"status": "OK", "routes": routes}
    monkeypatch.setattr(
        clients, "_get", lambda url: (transit, False) if url.startswith(clients.TRANSIT_URL) else (None, True)
    )
    monkeypatch.setattr("apps.routing.realtime.enrich_candidates", lambda items: None)

    items, _ = clients.route_candidates(*START, *END)

    extra = next(item for item in items if item["key"] == "transit:A>3호선")
    assert extra["extra"] is True and extra["minutes"] == 20 and extra["transfers"] == 1
    assert clients.recommended_candidate(items)["key"] == "transit:A>2호선>B"


def test_candidates_response_keeps_the_seven_representatives_ahead(monkeypatch):
    """경로 후보 응답은 분 순으로 다시 정렬한다. 대표 밖(`extra`)을 섞으면 0.18.0 앱(서버 순서로 7개)이
    대표 7개 대신 가장 빠른 7개를 보여 환승 최소 S 와 첫 차가 다른 D 가 빠진다(12-01 리뷰)."""
    variants = [route([("bus", "X"), ("bus", n)], 1200 + i * 5, transfers=1) for i, n in enumerate("YWZVUTR")]
    transit = {
        "status": "OK",
        "routes": [*variants, route([("subway", "S")], 1650, 1650, 0, walk=60), route([("bus", "D")], 1700)],
    }
    monkeypatch.setattr(
        clients, "_get", lambda url: (transit, False) if url.startswith(clients.TRANSIT_URL) else (None, True)
    )
    enriched = []
    monkeypatch.setattr("apps.routing.realtime.enrich_candidates", lambda items: enriched.extend(items))

    items, degraded = clients.route_candidates(*START, *END)

    assert not degraded
    keys = [item["key"].removeprefix("transit:") for item in items if item["kind"] == "transit"]
    # 7개 상한 때의 응답(분 순) 그대로 → 대표 밖 둘이 뒤에 분 순으로.
    assert keys == ["X>Y", "X>W", "X>Z", "X>V", "X>U", "S", "D", "X>T", "X>R"]
    assert [item["extra"] for item in items] == [False] * 7 + [True] * 2
    # 실시간 도착은 대표에만 붙인다. 버스·지하철 조회가 7개분에서 늘지 않는다.
    assert [item["key"] for item in enriched] == [item["key"] for item in items[:7]]


def test_axis_order_is_fastest_transfers_walk_subway_bus_mix_fare(upstream):
    routes = [
        route([("subway", "A"), ("bus", "a")], 1200, 1550, 2, walk=600),  # 최단(섞음)
        route([("bus", "B")], 2000, 1550, 0, walk=600),  # 환승 최소(느려도 들어온다)
        route([("subway", "W"), ("subway", "w")], 1650, 1550, 1, walk=30),  # 도보 최소
        route([("subway", "S")], 1300, 1550, 1, walk=600),  # 지하철만 최단
        route([("bus", "U"), ("bus", "u")], 1400, 1550, 1, walk=600),  # 버스만 최단
        route([("bus", "X"), ("subway", "x")], 1250, 1550, 2, walk=600),  # 섞음 2등
        route([("bus", "P"), ("subway", "p")], 1750, 1000, 2, walk=600),  # 요금 최소
        route([("bus", "L"), ("subway", "l")], 1260, 1550, 2, walk=600),
    ]
    # 섞음 최단은 A>a 라 몫이 없다. 요금까지 여섯을 담고, 남는 칸은 빠른 X>x, L>l 순이다.
    assert pick(upstream, routes) == ["A>a", "B", "W>w", "S", "U>u", "P>p", "X>x", "L>l"]


def test_slow_routes_are_not_axis_representatives_except_fewest_transfers(upstream):
    # 1.5배(1800초) 이상 걸리는 경로는 도보 최소·지하철만·버스만·섞음·요금 최소로 넣지 않는다
    # (사용자 10-31: 64분 심야버스가 "도보 최소" 로 칸을 차지했다). 환승 최소만 느려도 들어온다.
    routes = [
        route([("bus", "F"), ("bus", "F2")], 1200, None, 1, walk=300),  # 최단(버스만)
        route([("bus", "T")], 2400, 1550, 0, walk=700),  # 환승 최소
        route([("bus", "N"), ("bus", "N2")], 2500, 2600, 1, walk=60),  # 도보 최소
        route([("subway", "S")], 2500, 1550, 1, walk=300),  # 지하철만
        route([("bus", "M"), ("subway", "m")], 2600, 1550, 1, walk=300),  # 섞음
        route([("bus", "C"), ("bus", "C2")], 1800, 1000, 1, walk=300),  # 요금 최소
    ]
    upstream[0]["routes"] = routes
    items, _ = clients._transit_candidates(*START, *END)
    keys = [item["key"].removeprefix("transit:") for item in items]
    # 느린 넷은 버리지 않고 맨 뒤에 빠른 순으로 둔다(12-01). 동률(2500초)은 key 순이다.
    assert keys == ["F>F2", "T", "C>C2", "N>N2", "S", "M>m"]
    # 비교 배지는 느리지 않은 후보끼리다. 1000원 C>C2 가 아니라 T 가 "최소 비용" 이다.
    badges = {k: item["badges"] for k, item in zip(keys, items)}
    assert "최소 비용" in badges["T"]
    assert badges["C>C2"] == badges["N>N2"] == badges["M>m"] == []
    # 지하철만 배지는 비교가 아니라 경로의 성질이라 느려도 붙는다.
    assert badges["S"] == ["지하철만 이용"]
    # 7개 상한 때는 버리던 경로다. 앞 칸에 와도 대표 밖(`extra`)이다.
    assert [item["extra"] for item in items] == [False, False, True, True, True, True]


def test_axis_representatives_are_not_cut_for_being_slow(upstream):
    # 2배 걸려도 환승 없는 직행 버스는 고르는 사람이 있다.
    routes = [
        route([("subway", "2호선"), ("bus", "5511")], 1200, 1550, 1),
        route([("bus", "직행")], 2400, 1500, 0),
    ]
    assert "직행" in pick(upstream, routes)


def test_much_slower_routes_go_last(upstream):
    # 1.5배(1800초) 이상은 남는 칸에 넣지 않고 맨 뒤에 둔다. 카카오가 먼저 줘도 그렇다.
    routes = [
        route([("bus", "C"), ("bus", "C2")], 1800, transfers=1),
        route([("bus", "A")], 1200),
        route([("bus", "B"), ("bus", "B2")], 1790, transfers=1),
    ]
    assert pick(upstream, routes) == ["A", "B>B2", "C>C2"]


def test_routes_twenty_minutes_slower_also_go_last(upstream):
    # 1시간 경로면 1.5배는 90분이지만, 20분(80분) 이상 더 걸리면 느린 경로다.
    routes = [
        route([("bus", "C"), ("bus", "C2")], 3600 + 1200, transfers=1),
        route([("bus", "A")], 3600),
        route([("bus", "B"), ("bus", "B2")], 3600 + 1199, transfers=1),
    ]
    assert pick(upstream, routes) == ["A", "B>B2", "C>C2"]


def test_every_route_is_listed_and_the_first_seven_did_not_move(upstream):
    # 상한이 없다(12-01). 0.18.0 앱은 서버 순서로 7개에서 자르므로 앞 7개가 7개 상한 때와 같아야
    # 그 앱의 화면이 그대로다.
    routes = [route([("bus", f"R{i}")], 1200 + i * 10) for i in range(15)]
    keys = pick(upstream, routes)
    assert keys == [f"R{i}" for i in range(15)]


def test_seven_cap_order_is_a_prefix_of_the_uncapped_order(upstream, monkeypatch):
    routes = [
        route([("bus", "X"), ("bus", "Y")], 1200),
        route([("bus", "X"), ("bus", "W")], 1205),
        route([("bus", "X"), ("bus", "Z")], 1210),
        route([("subway", "S")], 1500, 1650, 0, walk=60),
        route([("bus", "P"), ("bus", "Q")], 1500),
        route([("bus", "X"), ("bus", "M"), ("bus", "N")], 1300),
        route([("bus", "F1"), ("subway", "F2")], 1250, 1000, 1),
        route([("bus", "X"), ("bus", "V")], 1220),
        route([("bus", "L")], 2500, 1500, 0),
        route([("bus", "X"), ("bus", "U")], 1230),
    ]
    uncapped = pick(upstream, routes)
    monkeypatch.setitem(clients.CANDIDATE_LIMITS, "transit", 7)
    assert pick(upstream, routes) == uncapped[:7]
    assert len(uncapped) == len(routes)


def test_fill_prefers_a_new_first_ride_then_lines_not_yet_shown(upstream):
    # 빠른 순으로 채우면 X 를 탄 경로의 뒤 노선만 바꾼 것들이 칸을 다 차지한다. 첫 차가 다른
    # P>Q 가 먼저, 그다음 새 노선이 둘인 X>M>N, 나머지는 빠른 순이다.
    routes = [
        route([("bus", "X"), ("bus", "Y")], 1200),
        route([("bus", "X"), ("bus", "W")], 1205),
        route([("bus", "X"), ("bus", "Z")], 1210),
        route([("bus", "X"), ("bus", "V")], 1220),
        route([("bus", "X"), ("bus", "U")], 1230),
        route([("bus", "X"), ("bus", "T")], 1240),
        route([("bus", "X"), ("bus", "M"), ("bus", "N")], 1300),
        route([("bus", "P"), ("bus", "Q")], 1500),
    ]
    keys = pick(upstream, routes)
    assert keys == ["X>Y", "P>Q", "X>M>N", "X>W", "X>Z", "X>V", "X>U", "X>T"]


def test_new_first_ride_beats_new_lines_even_if_its_lines_are_shown(upstream):
    # 사용자 10-31 복은길 67 → 홍대입구역 실측(분·환승·도보·요금). 5개일 때는 1시간 넘는
    # 6514 경로 둘이 도보 최소·버스만으로 칸을 차지했고, 152 → 2호선은 노선(152, 2호선)이
    # 최단 경로에 이미 있어 남는 칸에서도 맨 뒤였다.
    routes = [
        route([("bus", "5519"), ("bus", "152"), ("subway", "2호선")], 1970, None, 2, walk=285),
        route([("bus", "5519"), ("subway", "신림선"), ("subway", "2호선")], 2009, 1650, 2, walk=443),
        route([("bus", "5519"), ("subway", "2호선")], 2022, 1650, 1, walk=405),
        route([("bus", "152"), ("subway", "2호선")], 2120, None, 1, walk=402),
        route([("bus", "6512"), ("subway", "2호선")], 2172, 1650, 1, walk=522),
        route([("bus", "관악08"), ("subway", "2호선")], 2333, 1650, 1, walk=349),
        route([("bus", "5523"), ("subway", "2호선")], 2379, 1650, 1, walk=633),
        route([("bus", "5517"), ("subway", "2호선")], 2411, 1650, 1, walk=731),
        route([("subway", "신림선"), ("subway", "2호선")], 2442, 1650, 1, walk=665),
        route([("subway", "2호선")], 2801, 1650, 0, walk=700),
        route([("bus", "6514"), ("bus", "6713")], 3688, 1600, 1, walk=266),
        route([("bus", "6514"), ("bus", "N26")], 3867, 2600, 1, walk=235),
    ]
    upstream[0]["routes"] = routes
    items, _ = clients._transit_candidates(*START, *END)
    keys = [item["key"].removeprefix("transit:") for item in items]
    assert keys == [
        "5519>152>2호선",  # 최단
        "2호선",  # 환승 최소
        "신림선>2호선",  # 지하철만
        "5519>신림선>2호선",  # 요금 최소(동률 중 빠른)
        "152>2호선",  # 남는 칸: 첫 차가 아직 없는 경로를 빠른 순으로
        "6512>2호선",
        "관악08>2호선",
        # 여기까지가 7개 상한 때의 목록이다(12-01 뒤로도 그대로).
        "5523>2호선",
        "5517>2호선",
        "5519>2호선",  # 첫 차(5519)가 이미 보여 뒤다
        "6514>6713",  # 느린 경로는 맨 뒤
        "6514>N26",
    ]
    # 배지는 느리지 않은 후보끼리 비교한다. 6514 → N26(235초)이 "최소 도보" 를, 6514 → 6713
    # (1600원)이 "최소 비용" 을 가져가지 않는다.
    assert "최소 도보" in items[0]["badges"]
    assert "최소 비용" in items[3]["badges"]
    assert items[-1]["badges"] == items[-2]["badges"] == []


def test_walking_badge_goes_to_the_least_walking_route(upstream):
    upstream[0]["routes"] = [
        route([("bus", "A")], 1200, walk=600),
        route([("bus", "B")], 1500, walk=120),
    ]
    items, _ = clients._transit_candidates(*START, *END)
    badges = {item["key"]: item["badges"] for item in items}
    assert "최소 도보" not in badges["transit:A"]
    assert "최소 도보" in badges["transit:B"]


def test_badges_are_capped_at_three(upstream):
    upstream[0]["routes"] = [route([("bus", "A")], 1200, 1000, 0), route([("bus", "B")], 1500)]
    items, _ = clients._transit_candidates(*START, *END)
    assert items[0]["badges"] == ["최단 시간", "최소 비용", "최소 환승"]
    assert items[0]["reason"] == "최단 시간"


def test_slow_route_is_listed_last_and_still_resolves(upstream):
    # 느린 경로도 목록 맨 뒤에 보이고(12-01), 고르면 카카오가 주는 동안 그대로 계산한다.
    upstream[0]["routes"] = [route([("bus", "A")], 1200), route([("bus", "SLOW")], 2000)]
    shown, _ = clients._transit_candidates(*START, *END)
    assert [item["key"] for item in shown] == ["transit:A", "transit:SLOW"]

    item, degraded = clients.resolve_route("transit:SLOW", *START, *END)
    assert not degraded
    assert item["key"] == "transit:SLOW"
    assert item["minutes"] == 33
    assert item["alternative"]["key"] == "transit:A"
    assert item["alternative"]["faster_minutes"] == 13


def test_chosen_route_gone_from_kakao_falls_back_to_fastest(upstream):
    upstream[0]["routes"] = [route([("bus", "A")], 1200), route([("bus", "B")], 1300)]
    item, degraded = clients.resolve_route("transit:GONE", *START, *END)
    assert not degraded
    assert item["key"] == "transit:A"
    assert "alternative" not in item


def test_best_route_still_takes_the_fastest_transit(upstream, monkeypatch):
    monkeypatch.setattr(clients, "_single_route_candidate", lambda *a, **k: None)
    upstream[0]["routes"] = [route([("bus", "B")], 1300), route([("bus", "A")], 1200)]
    item, degraded = clients.best_route(*START, *END)
    assert not degraded
    assert item["key"] == "transit:A"


# Partly AI-generated (Claude) — BE-BADGE.
def test_subway_only_route_gets_its_badge(upstream):
    upstream[0]["routes"] = [
        route([("subway", "2호선")], 1200),
        route([("bus", "5513")], 1300),
        route([("subway", "2호선"), ("bus", "5511")], 1400, transfers=1),
    ]
    items, _ = clients._transit_candidates(*START, *END)
    badges = {item["key"]: item["badges"] for item in items}
    assert clients.SUBWAY_ONLY_BADGE in badges["transit:2호선"]
    assert clients.SUBWAY_ONLY_BADGE not in badges["transit:5513"]
    assert clients.SUBWAY_ONLY_BADGE not in badges["transit:2호선>5511"]


def test_subway_badge_survives_the_cap(upstream):
    upstream[0]["routes"] = [route([("subway", "2호선")], 1200, 1000, 0), route([("bus", "B")], 1500)]
    items, _ = clients._transit_candidates(*START, *END)
    subway = next(item for item in items if item["key"] == "transit:2호선")
    assert subway["badges"] == ["최단 시간", "최소 비용", clients.SUBWAY_ONLY_BADGE]
    assert subway["reason"] == "최단 시간"


def test_every_candidate_carries_a_fare_field(upstream):
    """BE-FARE: 요금은 `fare` 로 이미 온다. 모르면 null(0 으로 위조하지 않는다)."""
    upstream[0]["routes"] = [route([("bus", "A")], 1200, fare=1550), route([("bus", "B")], 1300, fare=None)]
    items, _ = clients._transit_candidates(*START, *END)
    fares = {item["key"]: item["fare"] for item in items}
    assert fares == {"transit:A": 1550, "transit:B": None}


def test_subway_plus_unmapped_vehicle_is_not_subway_only(upstream):
    """배처럼 구간으로 그리지 않는 탈것이 섞이면 "지하철만" 이 아니다(리뷰)."""
    ferry = route([("subway", "2호선")], 1200)
    ferry["steps"].append({"properties": {"type": "FERRY", "time": 300, "vehicles": [{"name": "X선"}]}})
    upstream[0]["routes"] = [ferry, route([("bus", "B")], 1500)]
    items, _ = clients._transit_candidates(*START, *END)
    mixed = next(item for item in items if item["key"].startswith("transit:2호선"))
    assert mixed["key"] == "transit:2호선>X선"
    assert clients.SUBWAY_ONLY_BADGE not in mixed["badges"]
