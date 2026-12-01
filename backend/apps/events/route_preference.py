# Partly AI-generated (Claude)
"""경로 선택 화면의 기본 선택. 사용자가 전에 고른 경로에서 정한다.

## 왜 필요한가

경로 선택 화면은 지금까지 가장 빠른 후보(`fastest_key`)의 수단 탭을 열었다. 차가 없는
사람도 자동차가 가장 빠르면 자동차 탭이 먼저 열려서, 매번 대중교통 탭으로 옮겨 골라야
했다.

## 규칙

1. **같은 출발지 → 같은 목적지**(100m 안)로 **지난 90일 안에 다녀온 이동**이 있으면 그중 가장
   최근 이동에서 **실제로 탄 경로**를 쓴다(BE-PREF, 11-20). 그 경로가 이번 후보에 그대로 있으면
   그 경로(`preferred_match: same_route`), 없으면(대중교통 노선 조합이 바뀌었으면) 같은 수단의 가장
   빠른 후보다(`same_mode_fallback`). "다녀온 이동" 과 "실제로 탄 경로" 는 `routes/history` 와 같다
   (`route_history`): 시작 시각이 지났고 "안 감" 이 아닌 일정, 이동 중 바꿨으면 바꾼 경로.
   출발지는 집 · 저장한 집 · 그 밖의 좌표를 **100m 안**이면 같다고 본다. 이번 요청은 좌표만
   오므로(`origin_lat`/`origin_lng`, 없으면 집) 이동의 출발 좌표(저장한 집이면 일정에 복사된 좌표,
   집이면 지금 집 좌표)와 거리로 비교한다. `routes/history` 의 묶음은 약 100m 격자지만, 격자는
   경계를 사이에 둔 10m 차이도 갈라 놓으므로 여기서는 거리를 쓴다(BE-PREF 리뷰).
   가장 최근 이동의 경로를 알 수 없으면(계산 실패 등) 그다음 이동을 본다.
2. 없으면 **최근 선택 10개에서 가장 많이 고른 수단**의 가장 빠른 후보다. 동률이면 더
   최근에 고른 수단이다. 가장 최근 하나만 보면 근처 카페에 한 번 걸어간 것 때문에 먼
   곳도 도보 탭이 열린다.
3. 고른 수단이 이번 후보에 없으면 기본 선택을 주지 않는다. 앱은 `fastest_key` 를 쓴다.

"그 수단의 가장 빠른 후보" 는 대중교통이면 요금 규칙(P16)을 따른다 — 몇 분 빠르지만 500원 이상
비싼 경로 대신 앞세운 경로다(`routing.clients.recommended_candidate`). 1의 같은 경로는 그대로 이긴다.

"선택" 은 `route_key` 가 있는 일정이다(경로 선택 화면에서 고른 것). 반복 일정은 회차가
매일 새로 만들어지므로 규칙 하나를 한 번으로 센다. 그 시각은 첫 회차를 만든 시각이다.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from datetime import timedelta

from django.db.models import Min, Q
from django.utils import timezone

from apps.common.geo import distance_meters
from apps.routing.clients import CANDIDATE_LIMITS, recommended_candidate

from . import route_history
from .models import Event, EventRecurrence

# 같은 목적지로 보는 거리. 앱 도착 판정 반경(`TripGeofence`)과 같다.
SAME_DESTINATION_M = 100

# 수단 횟수를 셀 최근 선택 수.
RECENT_CHOICES = 10

# 한 번에 읽는 일반 일정 수. 같은 목적지를 찾을 때 이만큼 거슬러 올라간다.
SCAN_LIMIT = 200

SAME_DESTINATION = "same_destination"
RECENT_MODE = "recent_mode"

# `preferred_match`. 같은 목적지 규칙에서 기록의 경로가 이번 후보에 그대로 있었는지.
SAME_ROUTE = "same_route"
SAME_MODE_FALLBACK = "same_mode_fallback"

# 목적지 100m 를 DB 에서 먼저 거르는 상자(도). 위도 0.0015° ≈ 167m, 경도 0.002° ≈ 177m(위도 37°).
_DEST_BOX_LAT = 0.0015
_DEST_BOX_LNG = 0.002


@dataclass(frozen=True)
class Choice:
    key: str
    mode: str
    at: datetime
    to_home: bool
    lat: float | None
    lng: float | None


def preferred_route(
    user, dest_lat: float, dest_lng: float, candidates: list[dict], *,
    origin_lat: float | None = None, origin_lng: float | None = None, now=None,
) -> dict:
    """후보 응답에 붙일 `preferred_key`·`preferred_mode`·`preferred_basis`·`preferred_match`.

    `origin_lat`/`origin_lng` 는 이번 요청의 출발지다. 없으면(앱이 출발지를 보내지 않음) 집이다.
    기본 선택이 없으면 모두 None.
    """
    none = {
        "preferred_key": None, "preferred_mode": None, "preferred_basis": None,
        "preferred_match": None,
    }
    by_mode: dict[str, list[dict]] = {}
    for candidate in candidates:
        by_mode.setdefault(candidate["kind"], []).append(candidate)
    if not by_mode:
        return none

    trip_key = last_trip_route(
        user, dest_lat, dest_lng, origin_lat=origin_lat, origin_lng=origin_lng, now=now,
    )
    mode = _mode_of(trip_key)
    if mode is not None:
        # 버스 번호만 다른 경로는 한 후보로 합쳐 온다. 탄 key 가 대표가 아니어도 그 후보다.
        # 대표 밖 대중교통(`extra`)은 고르지 않는다. 0.18.0 앱은 그 카드를 그리지 않아 이 값을 버리고
        # 다른 수단일 수 있는 `recommended_key` 로 간다. 전처럼 같은 수단의 가장 빠른 후보로 둔다.
        match = next(
            (
                c for c in candidates
                if not c.get("extra") and trip_key in (c.get("member_keys") or [c["key"]])
            ),
            None,
        )
        if match is not None:
            return _result(match["key"], mode, SAME_DESTINATION, SAME_ROUTE)
        fastest = _fastest(by_mode.get(mode))
        if fastest is not None:
            return _result(fastest["key"], mode, SAME_DESTINATION, SAME_MODE_FALLBACK)

    choices = recent_choices(user)
    if not choices:
        return none
    recent = choices[:RECENT_CHOICES]
    counts = Counter(c.mode for c in recent)
    top = max(counts.values())
    mode = next(c.mode for c in recent if counts[c.mode] == top)
    fastest = _fastest(by_mode.get(mode))
    if fastest is None:
        return none
    return _result(fastest["key"], mode, RECENT_MODE, None)


def last_trip_route(
    user, dest_lat: float, dest_lng: float, *,
    origin_lat: float | None = None, origin_lng: float | None = None, now=None,
) -> str:
    """같은 출발지에서 같은 목적지로 지난 90일 안에 다녀온 가장 최근 이동의 탄 경로. 없으면 ""."""
    now = now or timezone.now()
    profile = user.profile
    if origin_lat is None or origin_lng is None:
        origin_lat, origin_lng = profile.home_lat, profile.home_lng
    if origin_lat is None or origin_lng is None:
        return ""

    near_destination = Q(
        place__lat__range=(dest_lat - _DEST_BOX_LAT, dest_lat + _DEST_BOX_LAT),
        place__lng__range=(dest_lng - _DEST_BOX_LNG, dest_lng + _DEST_BOX_LNG),
        destination_is_home=False,
    )
    if profile.home_lat is not None and profile.home_lng is not None and distance_meters(
        profile.home_lat, profile.home_lng, dest_lat, dest_lng
    ) <= SAME_DESTINATION_M:
        near_destination |= Q(destination_is_home=True)
    events = list(
        Event.objects.filter(
            near_destination,
            user=user,
            start_at__lte=now,
            start_at__gte=now - timedelta(days=route_history.HISTORY_DAYS),
            skipped_at__isnull=True,
        )
        .select_related("place", "alarm_plan")
        .only(
            "id", "start_at", "route_key", "destination_is_home", "origin_lat", "origin_lng",
            "place__lat", "place__lng", "alarm_plan__route_key",
        )
        .order_by("-start_at", "-id")[:SCAN_LIMIT]
    )
    trips = [
        e for e in events
        if (e.destination_is_home or _within(e.place.lat, e.place.lng, dest_lat, dest_lng))
        and _same_origin(e, profile, origin_lat, origin_lng)
    ]
    if not trips:
        return ""
    rerouted = route_history._last_reroutes([e.pk for e in trips])
    for event in trips:  # 최근 것부터
        plan = getattr(event, "alarm_plan", None)
        key = rerouted.get(event.pk) or route_history.current_route_key_without_query(event, plan)
        if _mode_of(key) is not None:
            return key
    return ""


def _same_origin(event: Event, profile, origin_lat: float, origin_lng: float) -> bool:
    """이동의 출발지가 요청의 출발지와 100m 안인가. 저장한 집이면 그 집의 좌표(`origin_*` 에 복사돼
    있다), 출발지가 없으면 지금 집 좌표다(`Event.resolve_origin`, 집을 옮겼으면 새 집으로 본다)."""
    if event.origin_lat is not None and event.origin_lng is not None:
        lat, lng = event.origin_lat, event.origin_lng
    else:
        lat, lng = profile.home_lat, profile.home_lng
    return _within(lat, lng, origin_lat, origin_lng)


def _within(lat, lng, dest_lat, dest_lng) -> bool:
    return lat is not None and lng is not None and (
        distance_meters(lat, lng, dest_lat, dest_lng) <= SAME_DESTINATION_M
    )


def _mode_of(key: str) -> str | None:
    mode = (key or "").split(":", 1)[0]
    return mode if key and mode in CANDIDATE_LIMITS else None


def recent_choices(user) -> list[Choice]:
    """사용자의 경로 선택. 최근 것부터."""
    choices = []
    one_off = (
        Event.objects.filter(user=user, recurrence__isnull=True)
        .exclude(route_key="")
        .order_by("-created_at", "-id")
        .values_list("route_key", "created_at", "destination_is_home", "place__lat", "place__lng")
    )
    for key, at, to_home, lat, lng in one_off[:SCAN_LIMIT]:
        choices.append(_choice(key, at, to_home, lat, lng))

    rules = (
        EventRecurrence.objects.filter(user=user)
        .annotate(first_created=Min("occurrences__created_at"))
        .values_list("template", "first_created", "place__lat", "place__lng")
    )
    for template, at, lat, lng in rules:
        key = (template or {}).get("route_key") or ""
        if key and at is not None:
            choices.append(
                _choice(key, at, bool(template.get("destination_is_home")), lat, lng)
            )

    choices = [c for c in choices if c is not None]
    choices.sort(key=lambda c: c.at, reverse=True)
    return choices


def _choice(key, at, to_home, lat, lng) -> Choice | None:
    mode = key.split(":", 1)[0]
    if mode not in CANDIDATE_LIMITS:
        return None
    return Choice(key=key, mode=mode, at=at, to_home=to_home, lat=lat, lng=lng)


def _goes_to(choice: Choice, profile, dest_lat: float, dest_lng: float) -> bool:
    # 집 목적지는 지금 프로필의 집 좌표로 비교한다(`Event.resolve_destination` 과 같다).
    lat, lng = (profile.home_lat, profile.home_lng) if choice.to_home else (choice.lat, choice.lng)
    if lat is None or lng is None:
        return False
    return distance_meters(lat, lng, dest_lat, dest_lng) <= SAME_DESTINATION_M


def _fastest(candidates: list[dict] | None) -> dict | None:
    # 전체 최단(`fastest_key`)과 같은 분·환승 순위다. 대중교통은 요금 규칙(P16)이 앞세운 경로가
    # 먼저다(`recommended_key` 와 같다). 같은 경로 기록(`same_route`)은 이 규칙보다 앞선다.
    # (Partly AI-generated (Claude))
    if not candidates:
        return None
    return recommended_candidate(candidates)


def _result(key: str, mode: str, basis: str, match: str | None) -> dict:
    return {
        "preferred_key": key, "preferred_mode": mode, "preferred_basis": basis,
        "preferred_match": match,
    }
