# Partly AI-generated (Claude)
"""다시 계획할 때 쓰는 "지금 더 빠른 대안" 만들기 (Factory, P40).

대안이 생기는 곳은 하나다. 대중교통 경로를 다시 풀 때(`clients.resolve_route`) 같은 카카오
응답 안의 최단 후보가 고른 경로보다 빠르면 경로에 `alternative` 로 붙는다([attach_faster]).
도보·자전거·자동차는 후보 목록 없이 한 번만 조회하므로 비교할 대상이 없고 대안이 없다.

같은 대안을 쓰는 곳마다 모양이 다르다. 모양마다 만드는 함수를 여기 둔다. 쓰는 곳마다 따로
dict 를 만들면 "대안이 있다" 의 조건과 칸 이름이 조금씩 어긋난다.

| 쓰는 곳 | 함수 | 모양 |
| --- | --- | --- |
| 경로 응답 `route["alternative"]` | [faster_transit] · [attach_faster] | key·label·faster_minutes·path·minutes·mode·segments |
| 알람 계획 `AlarmPlan.alt_route_*` | [plan_fields] · [blank_plan_fields] | 계획 칸 네 개 |
| 이동 중 바꾸기 판정 후보(`planning.live_switch.assess`) | [live_candidate] | key·label·mode·minutes·segments |
| `POST /api/routes/live` 응답 `route`(이동 중 · 출발 전 확인 `pre_departure`) | [live_route] | route_key·label·minutes·path·is_alternative·faster_minutes |

"대안이 있다" 의 조건은 쓰는 곳마다 원래 규칙 그대로다. 각 함수 설명에 적었다.
이 모듈은 `planning` 을 import 하지 않는다(경로 앱이 아래층이다).
"""

from __future__ import annotations


def transit_label(route_key: str) -> str:
    """대중교통 key 를 사람이 읽는 노선 표기로 바꾼다.

    `transit:9호선>2호선` → `9호선 → 2호선`.

    key 는 `_transit_candidates` 가 `">".join(chain)` 으로 만든 것이고 노선
    이름에는 `>` 가 들어가지 않으므로 이 변환은 정확한 역산이다. 후보의
    `detail` 을 쓰지 않는 이유는 그쪽에 `"(대체 3개)"` 가 붙기 때문이다 —
    대안을 한 줄로 알릴 때는 노선 이름만 있으면 된다.
    """
    prefix = "transit:"
    if not route_key.startswith(prefix):
        return ""
    return route_key[len(prefix):].replace(">", " → ")


def faster_transit(chosen: dict, fastest: dict) -> dict | None:
    """고른 경로보다 빠른 후보의 `alternative` 객체. 같은 경로거나 빠르지 않으면 None.

    `faster_minutes` 를 여기서 계산하는 것이 중요하다. 두 값 모두 **카카오
    원값**이라 같은 기준으로 비교된다. 호출자 쪽에서 계획에 저장된
    `travel_minutes`(학습 보정 + tau 분위수가 들어간 값)와 대안의 원값을 빼면
    기준이 다른 두 수를 빼는 것이 되어, 실제보다 크거나 작은 차이가 나온다.
    """
    if fastest["key"] == chosen["key"]:
        return None
    faster_by = chosen["minutes"] - fastest["minutes"]
    if faster_by <= 0:
        return None
    return {
        "key": fastest["key"],
        "label": transit_label(fastest["key"]),
        "faster_minutes": faster_by,
        "path": fastest.get("path") or [],
        # 이동 중 바꾸기 판정(`planning.live_switch`)이 쓴다. 도착 예상에 걷는 속도를
        # 반영하고 첫 승차의 실시간 도착을 붙이려면 원값과 구간이 필요하다.
        "minutes": fastest["minutes"],
        "mode": fastest.get("mode") or "",
        "segments": fastest.get("segments") or [],
    }


def attach_faster(chosen: dict, fastest: dict) -> dict:
    """고른 경로에 "지금 더 빠른 대안" 을 붙인다. 대안이 없으면 `chosen` 을 그대로 돌려준다.

    **고른 경로를 바꾸지 않는다.** 사용자가 일정을 만들 때 고른 수단이 계산의
    기준으로 남고, 더 빠른 쪽은 지도에 겹쳐 보여 주기만 한다. 바꿀지는 사람이
    정한다.

    **카카오 호출이 늘지 않는다.** `resolve_route` 는 대중교통 후보 목록을 한 번
    받아 그 안에서 고른 key 를 찾으므로 최단 후보는 이미 같은 응답에 있다.
    """
    alternative = faster_transit(chosen, fastest)
    if alternative is None:
        return chosen
    return {**chosen, "alternative": alternative}


def blank_plan_fields() -> dict:
    """대안이 없는 계획의 `alt_route_*`. 부를 때마다 새 dict 다(경로선 list 를 함께 쓰지 않게)."""
    return {
        "alt_route_key": "",
        "alt_route_label": "",
        "alt_faster_minutes": None,
        "alt_route_path": [],
    }


def plan_fields(route: dict) -> dict:
    """경로 응답의 `alternative` 를 계획 필드로 옮긴다.

    `resolve_route` 가 **고른 경로와 다르고 실제로 더 빠를 때만** 붙이므로
    여기서 다시 판단하지 않는다. 다만 key 가 없거나 `faster_minutes` 가 0 이하면 없는
    것으로 본다. 없으면 빈 값을 돌려주는 것이 중요하다 — 계획의 초기값을 덮어써야
    이전 계산의 대안이 남지 않는다.
    """
    alt = route.get("alternative") or {}
    faster = alt.get("faster_minutes")
    if not alt.get("key") or not faster or faster <= 0:
        return blank_plan_fields()
    return {
        "alt_route_key": alt["key"][:120],
        "alt_route_label": (alt.get("label") or "")[:120],
        "alt_faster_minutes": faster,
        "alt_route_path": alt.get("path") or [],
    }


def live_candidate(route: dict) -> dict | None:
    """이동 중 바꾸기 판정에 넣을 대안 후보. key 와 원값(`minutes`)이 둘 다 있을 때만 만든다.

    도착 예상(`live_switch._arrival`)과 실시간 도착 붙이기(`realtime.enrich_candidates`)가 읽는
    칸만 옮긴다.
    """
    alt = route.get("alternative") or {}
    if not (alt.get("key") and alt.get("minutes") is not None):
        return None
    return {
        "key": alt["key"],
        "label": alt.get("label") or "",
        "mode": alt.get("mode") or "",
        "minutes": alt["minutes"],
        "segments": alt.get("segments") or [],
    }


def live_route(route: dict) -> dict:
    """`routes/live` 응답의 `route`. 대안이 있으면 대안, 없으면 다시 푼 고른 경로 자체다.

    같은 경로여도 지금 위치 기준 선을 준다 — 비우면 앱이 출발지부터의 낡은 선을 계속 그린다.
    대안의 `minutes` 는 고른 경로의 원값에서 `faster_minutes` 를 뺀 값이다(최소 1분).
    """
    alt = route.get("alternative")
    if alt:
        faster_minutes = int(alt.get("faster_minutes") or 0)
        return {
            "route_key": alt["key"],
            "label": alt.get("label") or "",
            "minutes": max(1, int(route["minutes"]) - faster_minutes),
            "path": alt.get("path") or [],
            "is_alternative": True,
            "faster_minutes": faster_minutes,
        }
    return {
        "route_key": route["key"],
        "label": route.get("detail") or route.get("mode") or "",
        "minutes": int(route["minutes"]),
        "path": route.get("path") or [],
        "is_alternative": False,
        "faster_minutes": 0,
    }
