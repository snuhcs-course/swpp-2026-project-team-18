"""카카오 경로·로컬 검색 클라이언트.

back-spec.md 7절 규칙 — **예외를 밖으로 던지지 않는다.** 모든 함수가
`(값, degraded)` 를 돌려준다. `degraded=True` 면 값이 없거나 대체값이다.

확정된 엔드포인트 (checklist "API 호출 검증 결과", 2026-09-16 실측):

    대중교통  GET https://dapi.kakao.com/v2/routing/publictraffic
    도보      GET https://dapi.kakao.com/v2/routing/walk
    로컬검색  GET https://dapi.kakao.com/v2/local/search/keyword.json
    주소검색  GET https://dapi.kakao.com/v2/local/search/address.json

**좌표 파라미터 이름이 수단별로 다르다.** 경로 API 는 start_x/start_y/end_x/end_y,
자동차(모빌리티)만 origin/destination 이다. 여기서는 경로 API 만 쓴다.
"""

from __future__ import annotations

import json
import logging
import math
import ssl
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

from apps.common.geo import distance_meters as _haversine_meters

from . import alternatives

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5
LOCAL_SEARCH_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
ADDRESS_SEARCH_URL = "https://dapi.kakao.com/v2/local/search/address.json"
COORD_TO_ADDRESS_URL = "https://dapi.kakao.com/v2/local/geo/coord2address.json"
TRANSIT_URL = "https://dapi.kakao.com/v2/routing/publictraffic"
WALK_URL = "https://dapi.kakao.com/v2/routing/walk"
BICYCLE_URL = "https://dapi.kakao.com/v2/routing/bicycle"
CAR_URL = "https://apis-navi.kakaomobility.com/v1/directions"

# 도보만으로 갈 만한 거리 기준. 이보다 짧으면 대중교통이 오히려 느리다.
WALK_ONLY_METERS = 1200

# 도보 카드의 거리 기반 추정. 개인별 보폭·체중을 반영하지 않는 고정 기준이다.
METERS_PER_STEP = 0.75
KCAL_PER_KM = 50

# --- 장소 검색 한계 (실측: jit-tools/probe_local2.py) -----------------------
#
# 카카오 로컬 키워드 검색은 한 번에 15건, 45페이지까지만 받는다. 그보다 크게
# 보내면 400 이다. 그런데 `pageable_count` 는 항상 45 로 와서, 실제로 받아 볼
# 수 있는 것은 **45건**이다(3페이지에서 is_end=true).
#
# `total_count` 는 이와 다르다 — "카페" 는 142,759 가 온다. 화면에 그 숫자를
# 쓰면 45건에서 끝나는 목록 옆에 14만이 적혀 거짓말이 된다.
MAX_PAGE_SIZE = 15
MAX_PAGE = 45

SORT_ACCURACY = "accuracy"
SORT_DISTANCE = "distance"

# --- 정적 지도 (실측: jit-tools/calibrate_staticmap.py) ---------------------
STATIC_MAP_URL = "https://dapi.kakao.com/v2/maps/staticmap"

# 정적 지도 요청 한계.
STATIC_MAP_MAX_W = 2048
STATIC_MAP_MAX_H = 1024
STATIC_MAP_MAX_MARKERS = 5
STATIC_MAP_MIN_LEVEL = 1
STATIC_MAP_MAX_LEVEL = 15

# 줌 레벨 하나가 담는 거리(요청 size 한 단위당 미터). 앱 `StaticMapScale` 과 같다.
#
# **응답에 축척이 없어서 직접 재야 했다.** 2026-10-18 에 다시 쟀다. 마커 없이 같은
# 크기의 지도를 중심만 북·동으로 알려진 거리만큼 옮겨 두 장 받고, 위상 상관으로 그림이
# 밀린 픽셀 수를 쟀다. lv1 0.25 · lv3 1 · lv4 2 · lv8 32 · lv10 128 · lv15 4096 — 레벨 1~15
# 모두 lv3 이 1m 이고 한 레벨이 정확히 두 배다. 미터는 카카오 지도 좌표(EPSG:5181)의 미터다.
#
# **예전 값(lv4 = 1m, lv7 = 8.03)은 두 배 틀렸다.** 마커 두 개의 간격으로 쟀는데, 카카오는
# `markers` 를 받으면 **마커가 다 보이도록 중심과 줌을 스스로 바꾼다**. 그래서 마커 간격을
# 정한 대로 값이 나왔다. 그 값으로 그린 앱의 경로선은 지도 중심에서 두 배 멀리 찍혔다.
#
# `scale` 은 해상도만 바꾸고 범위는 건드리지 않는다(재측정에서도 같다). 그래서 이 값은
# **요청 size 기준**이다.
STATIC_MAP_BASE_LEVEL = 3
STATIC_MAP_BASE_METERS_PER_UNIT = 1.0


def meters_per_unit(level: int) -> float:
    """줌 레벨 하나가 요청 size 한 단위에 담는 거리(m)."""
    return STATIC_MAP_BASE_METERS_PER_UNIT * (2.0 ** (level - STATIC_MAP_BASE_LEVEL))

# 수단별 상한. 한 수단의 후보 때문에 다른 수단이 전체 목록에서 잘리지 않는다. None 은 상한 없음이다.
# 대중교통은 상한이 없다. 카카오가 한 번에 준 경로를 같은 노선 조합끼리 합친 뒤 모두 내린다(알파
# 테스트 12-01 "대중교통 항목 최대한 많이 — 가져올 수 있는 거 다"). 3개일 때는 비슷한 경로만
# 나왔고(10-29), 7개일 때도 기준별 대표가 칸을 채우면 첫 차만 다른 경로가 빠졌다(10-31).
# 순서는 7개일 때와 같아서 앞 [TRANSIT_MAIN_COUNT]개는 그때 고르던 7개 그대로다.
CANDIDATE_LIMITS = {"car": 4, "transit": None, "walk": 1, "bicycle": 1}

# 대표로 앞에 두는 대중교통 수. 이보다 뒤의 후보와, 7개 상한 때 버리던 너무 느린 경로는 `extra: true` 다
# (12-01). 느린 경로는 앞의 대표가 7개보다 적어도 `extra` 다 — 0.18.0 앱에 전에 없던 카드다.
# - 경로 후보 응답에서 대표 뒤에 둔다. 서버 순서로 7개에서 자르는 0.18.0 앱(`RouteMode.TRANSIT`)이
#   보는 7개가 상한을 없애기 전과 같다.
# - 지난번에 탄 경로(`route_preference`)로 고르지 않는다. 0.18.0 앱에는 없는 카드다.
# - 실시간 도착 정보를 붙이지 않는다. 버스·지하철 조회가 7개분에서 늘지 않는다.
TRANSIT_MAIN_COUNT = 7

# 대중교통 느린 경로. 가장 빠른 것의 1.5배 이상이거나 20분 이상 더 걸리면 남는 칸에도,
# 환승 최소를 뺀 기준별 대표에도 넣지 않고 **맨 뒤에 빠른 순으로** 둔다. 배지 비교에서도 뺀다.
# 환승 최소만 예외다 — 30분 걸려도 환승 없는 버스를 고르는 사람이 있다. 10-31 복은길→홍대입구역에서
# 64분 심야버스가 "도보 최소"(50초 덜 걸음)로, 61분 버스가 "버스만" 으로 칸을 차지해 35분
# 152 → 2호선이 빠졌다. 상한을 없앤 뒤(12-01)에는 버리지 않고 뒤에 둔다.
TRANSIT_SLOW_MAX_RATIO = 1.5
TRANSIT_SLOW_MAX_EXTRA_SECONDS = 20 * 60

# Partly AI-generated (Claude)
# 요금을 보는 대중교통 순서(P16). 가장 빠른 경로보다 [TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS] 안으로 더
# 걸리면서 요금이 [TRANSIT_FARE_LEAD_MIN_SAVING_WON] 이상 싼 경로가 있으면, 그 경로를 대중교통 맨 앞에
# 두고 기본 선택으로 한다([_fare_lead], [recommended_candidate]). 가장 빠른 경로는 빼지 않고 바로 뒤에
# 둔다. UAT 2차(2026-11-23) "요금도 봐야 한다 — 서울대입구에서 220동 가는데 3500 버스를 추천했다":
# 몇 분 빠르다고 요금이 훨씬 비싼 버스가 첫 카드이자 기본 선택이었다.
#
# 500원은 일반 버스 요금(1,500원)의 3분의 1이다. 거리 추가요금(5km 마다 100원 안팎)이나 지하철과 버스,
# 마을버스와 지선의 차이(50~300원)는 넘지 않고, 광역·좌석·심야버스와 일반 버스의 차이(1,000원 이상)는
# 넘는다. 5분은 "몇 분" 이다. 그보다 더 걸리면 빠른 쪽을 고르는 것이 맞다고 본다.
TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS = 5 * 60
TRANSIT_FARE_LEAD_MIN_SAVING_WON = 500
# 앞세운 경로의 첫 배지. 바로 뒤 "최단 시간" 카드와 비교해 읽힌다.
TRANSIT_FARE_LEAD_BADGE = "{won:,}원 절약"
# 요금이 0 인 수단. 기본 선택에서 앞세운 대중교통보다 빠르면 그쪽이 낫다(더 빠르고 더 싸다).
FREE_KINDS = frozenset({"walk", "bicycle"})

# 대중교통 배지 상한. 경로 카드 한 줄에 들어가야 한다.
TRANSIT_MAX_BADGES = 3
# 지하철로만 가는 경로의 배지(BE-BADGE, Figma 경로 선택 시안).
SUBWAY_ONLY_BADGE = "지하철만 이용"
SUBWAY_ONLY_KINDS = frozenset({"subway"})

# 버스 번호만 다른 경로를 한 카드로 합칠 때(사용자 요청 10-29), 타는 곳·내리는 곳 이름이
# 같아도 탑승 시간이 이만큼 넘게 다르면 돌아가는 버스라 따로 둔다. 정류장은 이름이 **완전히
# 같을 때만** 같은 곳이다(사용자 10-29). 가까운 정류장을 좌표로 묶었다가("신림사거리" 와
# "신림사거리.신림역" 은 200m) 되돌렸다 — 다른 정류장 버스가 한 카드에 섞이면 엉뚱한 곳에서 기다린다.
TRANSIT_MERGE_MAX_RIDE_DIFF_SECONDS = 5 * 60


def _get(url: str) -> tuple[dict | None, bool]:
    """(json, degraded). 실패해도 예외를 던지지 않는다."""
    key = settings.KAKAO_REST_API_KEY
    if not key:
        logger.warning("KAKAO_REST_API_KEY 가 비어 있다. 경로 조회를 건너뛴다.")
        return None, True

    req = urllib.request.Request(url)
    req.add_header("Authorization", f"KakaoAK {key}")
    try:
        with urllib.request.urlopen(
            req, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context()
        ) as resp:
            return json.loads(resp.read().decode("utf-8")), False
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:200]
        logger.warning("카카오 API %s 실패 status=%s body=%s", url.split("?")[0], e.code, body)
        return None, True
    except Exception as e:
        logger.warning("카카오 API %s 예외 %s: %s", url.split("?")[0], type(e).__name__, e)
        return None, True


def short_category(document: dict) -> str:
    """업종 한 마디. 화면의 칩에 넣는다.

    `category_group_name` 을 먼저 쓴다. 다만 **이 값은 자주 빈다** — 카카오가
    그룹 코드를 부여한 업종(카페·편의점·지하철역 등)만 채워지고, PC방처럼
    그룹이 없는 업종은 빈 문자열이다(실측 확인).

    비면 `category_name` 의 마지막 조각을 쓴다. 이 값은 항상 있다.
    "가정,생활 > 여가시설 > 게임방,PC방" → "게임방,PC방"

    전체 경로를 그대로 칩에 넣지 않는 이유는 길이다. 한 줄에 이름과 함께
    들어가야 하므로 마지막 조각이 가장 쓸모 있다.
    """
    group = (document.get("category_group_name") or "").strip()
    if group:
        return group
    full = (document.get("category_name") or "").strip()
    if not full:
        return ""
    return full.split(">")[-1].strip()


def _place_item(d: dict) -> dict | None:
    """카카오 문서 하나를 앱이 쓰는 모양으로 바꾼다. 좌표가 없으면 None."""
    try:
        lat, lng = float(d["y"]), float(d["x"])
    except (KeyError, TypeError, ValueError):
        # 좌표가 없는 항목은 장소로 쓸 수 없다.
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None

    # 거리는 x/y 를 함께 보냈을 때만 온다. 없으면 빈 문자열이다.
    raw_distance = (d.get("distance") or "").strip()
    try:
        distance_m = int(raw_distance) if raw_distance else None
    except ValueError:
        distance_m = None

    return {
        "kakao_place_id": d.get("id"),
        "name": d.get("place_name") or "",
        # 도로명이 없는 지역이 있어 지번으로 폴백한다.
        "address": d.get("road_address_name") or d.get("address_name") or "",
        # 지번 주소도 따로 내려 준다. 도로명만으로 못 찾는 곳이 있다.
        "jibun_address": d.get("address_name") or "",
        "lat": lat,
        "lng": lng,
        "category": d.get("category_name") or "",
        "category_group": short_category(d),
        "distance_m": distance_m,
        "phone": d.get("phone") or "",
        # 카카오맵 장소 페이지. **평점·사진·영업시간이 있는 유일한 곳이다.**
        # 로컬 API 응답에는 그 값들이 없어서(실측: 필드 12개에 없음) 화면에
        # 별을 그릴 수 없다. 지어내지 않고 이 링크로 보낸다.
        "place_url": d.get("place_url") or "",
    }


def _address_items(
    data: dict,
    lat: float | None,
    lng: float | None,
    rect: str | None,
) -> list[dict]:
    """번지까지 확인된 주소만 장소 형식으로 변환한다. 지역 중심점은 제외한다."""
    bounds = tuple(map(float, rect.split(","))) if rect else None
    items = {}
    for doc in data.get("documents", []):
        if doc.get("address_type") not in {"ROAD_ADDR", "REGION_ADDR"}:
            continue
        road = doc.get("road_address") or {}
        jibun = doc.get("address") or {}
        address = (
            road.get("address_name") or jibun.get("address_name") or doc.get("address_name")
        )
        if not address:
            continue
        item = _place_item(
            {
                "place_name": road.get("building_name") or address,
                "road_address_name": address,
                "address_name": jibun.get("address_name") or "",
                "x": road.get("x") or doc.get("x"),
                "y": road.get("y") or doc.get("y"),
                "category_group_name": "주소",
            }
        )
        if item is None:
            continue
        if bounds and not (
            bounds[0] <= item["lng"] <= bounds[2] and bounds[1] <= item["lat"] <= bounds[3]
        ):
            continue
        if lat is not None and lng is not None:
            item["distance_m"] = round(
                _haversine_meters(lat, lng, item["lat"], item["lng"])
            )
        items.setdefault((address, round(item["lat"], 6), round(item["lng"], 6)), item)
    return list(items.values())


def _search_response(data: dict, items: list[dict], page: int, sort: str) -> dict:
    meta = data.get("meta") or {}
    return {
        "results": items,
        "page": page,
        "total_count": int(meta.get("total_count") or 0),
        "reachable_count": int(meta.get("pageable_count") or 0),
        "is_end": bool(meta.get("is_end", True)),
        "sort": sort,
    }


def search_places(
    query: str,
    size: int = 15,
    page: int = 1,
    lat: float | None = None,
    lng: float | None = None,
    sort: str = SORT_ACCURACY,
    rect: str | None = None,
) -> tuple[dict, bool]:
    """주소 우선 검색, 주소가 없으면 장소 키워드 검색. 앱 응답 형식은 같다.

    주소와 장소의 페이지를 섞지 않는다. 주소는 정확도순이며, 다음 페이지도
    첫 페이지와 같은 검색을 쓴다. 주소 조회 실패 시 장소 결과는 계속 제공한다.

    [lat]·[lng]를 주면 거리가 붙는다. 주소의 거리는 서버가 직선 거리로 계산한다.

    [rect] 는 지도 영역 재검색이다. `minLng,minLat,maxLng,maxLat` 순서이고,
    **순서를 틀리면 카카오가 에러 없이 0건을 준다.** 그래서 여기서 검사한다.

    반환은 항목 목록과 페이징 상태를 함께 담은 dict 다. 앱이 "더 보기" 를
    그릴지 판단하려면 [is_end] 가 필요하다.
    """
    empty = {
        "results": [],
        "page": 1,
        "total_count": 0,
        "reachable_count": 0,
        "is_end": True,
        "sort": SORT_ACCURACY,
    }
    if not query.strip():
        return empty, False

    size = max(1, min(int(size), MAX_PAGE_SIZE))
    page = max(1, min(int(page), MAX_PAGE))
    valid_rect = _valid_rect(rect) if rect else None

    # 현재 페이지가 비어도 장소 검색으로 바뀌지 않도록 첫 페이지로 판별한다.
    address_params = {"query": query.strip(), "size": size, "page": 1}
    address_data, address_failed = _get(
        f"{ADDRESS_SEARCH_URL}?{urllib.parse.urlencode(address_params)}"
    )
    addresses = _address_items(address_data or {}, lat, lng, None)
    if addresses:
        if page > 1:
            address_params["page"] = page
            address_data, address_failed = _get(
                f"{ADDRESS_SEARCH_URL}?{urllib.parse.urlencode(address_params)}"
            )
        if address_failed or not address_data:
            return empty, True
        addresses = _address_items(address_data, lat, lng, valid_rect)
        response = _search_response(address_data, addresses, page, SORT_ACCURACY)
        if page == 1 and response["is_end"]:
            response["total_count"] = response["reachable_count"] = len(addresses)
        return response, False

    params: dict[str, object] = {"query": query.strip(), "size": size, "page": page}

    has_origin = lat is not None and lng is not None
    if has_origin:
        # 카카오는 경도를 x, 위도를 y 로 받는다. 바꿔 보내면 결과가 엉뚱해진다.
        params["x"] = f"{lng}"
        params["y"] = f"{lat}"

    # 거리순 정렬은 기준 좌표가 필수다. 없이 보내면 400 이 온다(실측).
    # 요청을 거부하지 않고 정확도순으로 내린다 — 위치 권한이 없는 사용자에게
    # 검색 자체를 막을 이유가 없다. 대신 무엇이 적용됐는지 응답에 적는다.
    applied_sort = SORT_ACCURACY
    if sort == SORT_DISTANCE and has_origin:
        params["sort"] = SORT_DISTANCE
        applied_sort = SORT_DISTANCE

    if rect:
        if valid_rect is None:
            logger.warning("rect 형식이 올바르지 않아 무시한다: %r", rect)
        else:
            params["rect"] = valid_rect

    data, degraded = _get(f"{LOCAL_SEARCH_URL}?{urllib.parse.urlencode(params)}")
    if degraded or not data:
        return empty, True

    places = [item for d in data.get("documents", []) if (item := _place_item(d))]
    return _search_response(data, places, page, applied_sort), address_failed and not places


def _valid_rect(rect: str) -> str | None:
    """`minLng,minLat,maxLng,maxLat` 인지 확인하고 정규화한다.

    **순서가 틀리면 카카오는 에러 대신 0건을 준다.** 위경도를 뒤바꿔 보내면
    "검색 결과가 없다" 로 보여서 원인을 찾기 어렵다. 그래서 범위로 걸러낸다.
    """
    parts = [p.strip() for p in rect.split(",")]
    if len(parts) != 4:
        return None
    try:
        min_lng, min_lat, max_lng, max_lat = (float(p) for p in parts)
    except ValueError:
        return None

    if not (-180 <= min_lng <= 180 and -180 <= max_lng <= 180):
        return None
    if not (-90 <= min_lat <= 90 and -90 <= max_lat <= 90):
        return None
    if min_lng >= max_lng or min_lat >= max_lat:
        return None

    return f"{min_lng},{min_lat},{max_lng},{max_lat}"


def static_map(
    lat: float,
    lng: float,
    level: int,
    width: int,
    height: int,
    markers: list[tuple[float, float]] | None = None,
    scale: int = 2,
) -> tuple[bytes | None, str, bool]:
    """정적 지도 이미지. (바이트, content-type, degraded)

    **앱에 지도 SDK 를 넣지 않는 이유.** 카카오지도 안드로이드 SDK 는 네이티브
    앱 키를 APK 에 넣고 서명 키 해시를 등록해야 한다. 이 REST API 는 서버가
    가진 키로 같은 지도를 그려 주므로 그 절차가 전부 사라진다. 다른 카카오
    호출과 같은 규정(back-spec.md 5.3)이기도 하다.

    마커는 **다섯 개까지**다. 그리고 `markers` 파라미터를 **반복해서** 보내야
    한다 — 한 값 안에서 `&` 로 이어 붙이면 쿼리 구분자로 먹혀 첫 마커만
    그려진다(실측). `|` 로 잇는 것은 400 이다.

    **마커를 주면 카카오가 마커가 다 보이도록 중심과 줌을 바꾼다**(2026-10-18 실측).
    그러면 `center`·`lv` 로 계산한 위치에 선을 겹쳐 그릴 수 없다. 앱은 마커 없이
    받아서 핀·선을 직접 그린다.

    응답에 카카오 CI 로고가 박히고 제거할 수 없다. 위치만 고를 수 있다.
    """
    width = max(1, min(int(width), STATIC_MAP_MAX_W))
    height = max(1, min(int(height), STATIC_MAP_MAX_H))
    level = max(STATIC_MAP_MIN_LEVEL, min(int(level), STATIC_MAP_MAX_LEVEL))
    scale = 2 if int(scale) != 1 else 1

    parts = [
        f"size={width}x{height}",
        f"scale={scale}",
        f"lv={level}",
        "format=png",
        # 로고는 지울 수 없다. 하단 시트가 가리지 않는 쪽에 둔다.
        "logo_pos=BOTTOM_LEFT",
        f"center={lng},{lat}",
    ]
    for m_lat, m_lng in (markers or [])[:STATIC_MAP_MAX_MARKERS]:
        parts.append(f"markers=location:{m_lng},{m_lat}")

    key = settings.KAKAO_REST_API_KEY
    if not key:
        logger.warning("KAKAO_REST_API_KEY 가 비어 있다. 정적 지도를 건너뛴다.")
        return None, "", True

    req = urllib.request.Request(f"{STATIC_MAP_URL}?{'&'.join(parts)}")
    req.add_header("Authorization", f"KakaoAK {key}")
    try:
        with urllib.request.urlopen(
            req, timeout=TIMEOUT_SECONDS * 2, context=ssl.create_default_context()
        ) as resp:
            content_type = resp.headers.get("Content-Type", "image/png")
            if not content_type.startswith("image/"):
                logger.warning("정적 지도가 이미지가 아니다: %s", content_type)
                return None, "", True
            return resp.read(), content_type, False
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:200]
        logger.warning("정적 지도 실패 status=%s body=%s", e.code, body)
        return None, "", True
    except Exception as e:
        logger.warning("정적 지도 예외 %s: %s", type(e).__name__, e)
        return None, "", True


def coord_to_address(lat: float, lng: float) -> tuple[dict | None, bool]:
    """좌표 → 주소. 경로 선택 화면의 출발지 기본값(현재 위치)에 쓴다.

    GPS 는 좌표만 준다. 화면에 `37.4808, 126.9526` 을 띄우면 사용자는 그게
    어디인지 알 수 없으므로 사람이 읽는 주소로 바꾼다.

    카카오는 도로명(`road_address`)과 지번(`address`) 을 함께 준다. 도로명이
    없는 지역이 있어서 지번으로 폴백한다. 반환 모양은 [search_places] 항목과
    같게 맞춘다 — 앱이 같은 `PlaceSearchItem` 으로 받아 출발지 선택 UI를
    재사용한다. `kakao_place_id` 는 없다(장소가 아니라 좌표라서).
    """
    qs = urllib.parse.urlencode({"x": f"{lng}", "y": f"{lat}"})
    data, degraded = _get(f"{COORD_TO_ADDRESS_URL}?{qs}")
    if degraded or not data:
        return None, True

    docs = data.get("documents") or []
    if not docs:
        # 바다나 국외 좌표면 문서가 빈다. 실패가 아니라 "주소 없음" 이다.
        return None, False

    doc = docs[0]
    road = doc.get("road_address") or {}
    jibun = doc.get("address") or {}

    address = road.get("address_name") or jibun.get("address_name") or ""
    # 이름은 건물명 > 도로명 주소 > 지번 주소 순으로 고른다.
    name = road.get("building_name") or address or "현재 위치"

    return (
        {
            "kakao_place_id": None,
            "name": name,
            "address": address,
            "lat": lat,
            "lng": lng,
            "category": "",
        },
        False,
    )


def transit_minutes(
    start_lat: float, start_lng: float, end_lat: float, end_lng: float
) -> tuple[dict | None, bool]:
    """대중교통 소요시간.

    **응답에 변동성 정보가 없다.** step 속성은 distance/guidance/stops/time/
    type/vehicles 뿐이고 `totalTime` 은 점추정치 하나다. 확률을 만들 재료가
    아니므로 여기서는 분(minute)과 요약 문자열만 돌려준다.
    checklist "BE-P0-06 결론" 참고.
    """
    qs = urllib.parse.urlencode(
        {
            "start_x": f"{start_lng}",
            "start_y": f"{start_lat}",
            "end_x": f"{end_lng}",
            "end_y": f"{end_lat}",
            "input_coord": "WGS84",
            "output_coord": "WGS84",
        }
    )
    data, degraded = _get(f"{TRANSIT_URL}?{qs}")
    if degraded or not data:
        return None, True

    status = data.get("status")
    if status != "OK":
        # STARTNODES_NULL 등. 출발·도착지 근처에 정류장이 없는 경우가 대부분이다.
        logger.info("대중교통 경로 없음 status=%s", status)
        return None, True

    routes = data.get("routes") or []
    if not routes:
        return None, True

    # 가장 빠른 경로를 고른다. 카카오가 정렬을 보장하지 않는다.
    best = min(routes, key=lambda r: (r.get("properties") or {}).get("totalTime", 1 << 30))
    props = best.get("properties") or {}
    total_seconds = props.get("totalTime")
    if not total_seconds:
        return None, True

    modes = []
    for step in best.get("steps") or []:
        t = (step.get("properties") or {}).get("type")
        if t == "SUBWAY" and "지하철" not in modes:
            modes.append("지하철")
        elif t == "BUS" and "버스" not in modes:
            modes.append("버스")
        elif t == "WALKING" and "도보" not in modes:
            modes.append("도보")

    return (
        {
            "minutes": max(1, round(total_seconds / 60)),
            "distance_m": props.get("totalDistance"),
            "transfers": props.get("transfers", 0),
            "fare": (props.get("fare") or {}).get("value"),
            "mode": "+".join(modes) if modes else "대중교통",
            "alternatives": len(routes),
        },
        False,
    )


def walk_minutes(
    start_lat: float, start_lng: float, end_lat: float, end_lng: float
) -> tuple[dict | None, bool]:
    """도보 소요시간. 응답 구조가 대중교통과 다르다 — `route` 단수 + `legs`."""
    qs = urllib.parse.urlencode(
        {
            "start_x": f"{start_lng}",
            "start_y": f"{start_lat}",
            "end_x": f"{end_lng}",
            "end_y": f"{end_lat}",
            "input_coord": "WGS84",
            "output_coord": "WGS84",
        }
    )
    data, degraded = _get(f"{WALK_URL}?{qs}")
    if degraded or not data or data.get("status") != "OK":
        return None, True

    props = ((data.get("route") or {}).get("properties")) or {}
    total_seconds = props.get("totalTime")
    if not total_seconds:
        return None, True

    return (
        {
            "minutes": max(1, round(total_seconds / 60)),
            "distance_m": props.get("totalDistance"),
            "transfers": 0,
            "fare": 0,
            "mode": "도보",
            "alternatives": 1,
        },
        False,
    )


# ---------------------------------------------------------------------------
# 경로 후보
# ---------------------------------------------------------------------------
#
# 카카오 대중교통은 요청 파라미터와 무관하게 **항상 routes 15개**를 준다
# (scripts/probe_route_alternatives.py 로 확인. priority·alternatives·size 를
# 넣어도 15개다). 그런데 15개가 서로 크게 다르지 않다 — 같은 버스의 다른
# 환승 조합이 대부분이다. 전부 보여주면 고를 수 없으니 **의미가 다른 것만**
# 추려서 내린다.
#
# 추리는 기준은 사용자가 실제로 저울질하는 축이다.
#   - 가장 빠른 것
#   - 환승이 없는 것 중 가장 빠른 것   (4분 더 걸려도 환승 없는 쪽을 택하는 사람이 있다)
#   - 지하철을 쓰는 것 중 가장 빠른 것  (버스보다 정시성이 좋다)
#   - 가장 싼 것
# 여기에 도보·자전거·자동차를 각각 하나씩 붙인다.


# 도보 속도. 4.5km/h = 75m/분.
#
# 앞뒤 도보 시간을 직접 주지 않으므로 거리에서 환산한다. 카카오 도보 API 를
# 다시 부르면 정확하지만 후보마다 두 번씩, 후보가 6개면 12번을 더 불러야 해서
# 하루 1,000건 쿼터가 후보 조회 80번에 마른다.
WALK_METERS_PER_MINUTE = 75.0

# ---------------------------------------------------------------------------
# 지역 판단
# ---------------------------------------------------------------------------
#
# **왜 필요한가.** 카카오는 노선 이름만 준다 — 서울 2호선이
# `{"name": "2호선", "type": "일반"}` 이고 **부산 1호선도 `{"name": "1호선"}`** 이다
# (scripts 밖의 jit-tools/probe_subway.py 로 2026-09-23 실측). 이름만으로는
# 두 도시의 1호선을 구분할 수 없어서, 그대로 두면 앱이 부산 1호선(주황)을
# 서울 1호선(파랑)으로 칠한다.
#
# 응답에 지역 필드가 없으므로 **좌표로 판단한다.** 도시철도는 몇 개 광역권에만
# 있으니 권역 상자로 충분하다. 상자를 서로 겹치지 않게 잡았고, 어느 상자에도
# 들지 않으면 [REGION_UNKNOWN] 이다 — 그때 앱은 노선색을 쓰지 않고 중립색으로
# 그린다. **틀린 색으로 확신을 주는 것보다 중립이 낫다.**
#
# 상자는 (위도 최소, 위도 최대, 경도 최소, 경도 최대).
REGION_UNKNOWN = "unknown"

_REGION_BOXES = (
    # 수도권 전철. 천안·아산(36.8)에서 연천(38.1), 인천(126.4)에서 춘천(127.8)까지
    # 뻗어 있어 상자가 크다.
    ("metro_seoul", 36.70, 38.30, 126.00, 127.90),
    # 부산·김해·양산.
    ("metro_busan", 34.90, 35.45, 128.70, 129.40),
    # 대구.
    ("metro_daegu", 35.60, 36.10, 128.30, 128.80),
    # 대전.
    ("metro_daejeon", 36.20, 36.50, 127.20, 127.60),
    # 광주.
    ("metro_gwangju", 35.05, 35.30, 126.60, 127.00),
)


def region_for(lat: float, lng: float) -> str:
    """좌표가 속한 도시철도 권역. 모르면 [REGION_UNKNOWN].

    상자 밖이면 지어내지 않는다. 앱이 중립색으로 그린다.
    """
    for name, lat_min, lat_max, lng_min, lng_max in _REGION_BOXES:
        if lat_min <= lat <= lat_max and lng_min <= lng <= lng_max:
            return name
    return REGION_UNKNOWN


def _step_endpoints(step: dict) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    """step 의 시작·끝 좌표 `(lat, lng)`.

    `path` 는 `{"points": [[lng, lat], ...]}` 다. **리스트가 아니라 dict** 이고
    좌표 순서가 경도-위도라 그대로 쓰면 지구 반대편이 된다.
    """
    points = ((step.get("path") or {}).get("points")) or []
    if len(points) < 1:
        return None, None

    def to_latlng(p):
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            return (float(p[1]), float(p[0]))
        if isinstance(p, dict) and "x" in p and "y" in p:
            return (float(p["y"]), float(p["x"]))
        return None

    return to_latlng(points[0]), to_latlng(points[-1])


# 위도 1도의 길이(m). 경도는 위도에 따라 cos 배로 줄어든다.
#
# 앱의 `StaticMapScale.METERS_PER_DEGREE` 와 **같은 값이어야 한다.** 서버가
# 계산한 경로 길이와 앱이 화면에 투영하는 좌표가 다른 상수를 쓰면 진행률과
# 지도 위 위치가 서로 어긋난다.
METERS_PER_DEGREE = 111320.0

# 경로 폴리라인에 보관할 점 수 상한.
#
# 실측: 신림역→강남역 2호선이 301점(약 33m 간격)이다. 앱은 이 점들로 경로선을
# 그리고 "이동한 거리 / 전체 거리" 로 진행률을 계산한다. 33m 간격이면 충분하고,
# 노선이 길어도 여기서 멈춘다 — 상한이 없으면 긴 버스 노선 하나가 행을 수십 KB로
# 불린다.
MAX_PATH_POINTS = 600


def _pairs_to_latlng(points: list) -> list[list[float]]:
    """``[[lng, lat], ...]`` 를 ``[[lat, lng], ...]`` 로.

    좌표 순서가 경도-위도다. 그대로 쓰면 지구 반대편이 된다.
    """
    out: list[list[float]] = []
    for p in points or []:
        try:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                out.append([float(p[1]), float(p[0])])
            elif isinstance(p, dict) and "x" in p and "y" in p:
                out.append([float(p["y"]), float(p["x"])])
        except (TypeError, ValueError):
            continue
    return out


def _steps_path(steps: list) -> list[list[float]]:
    """``steps[].path.points`` 를 이어 붙인다. 대중교통·도보·자전거가 같은 모양이다."""
    out: list[list[float]] = []
    for step in steps or []:
        out.extend(_pairs_to_latlng(((step.get("path") or {}).get("points")) or []))
    return out


def transit_route_path(route: dict) -> list[list[float]]:
    """대중교통 경로 하나의 폴리라인. ``routes[].steps[].path.points``."""
    return _decimate(_steps_path(route.get("steps") or []))


def legs_route_path(data: dict) -> list[list[float]]:
    """도보·자전거. **``legs`` 단계가 하나 더 있다**(실측).

    대중교통과 달리 ``route.legs[].steps[].path.points`` 다. 같은 모양으로 보고
    ``steps`` 를 바로 찾으면 빈 배열이 나오고, 경로선이 조용히 사라진다.
    """
    out: list[list[float]] = []
    for leg in ((data.get("route") or {}).get("legs")) or []:
        out.extend(_steps_path(leg.get("steps") or []))
    return _decimate(out)


def car_route_path(data: dict) -> list[list[float]]:
    """자동차. ``routes[].sections[].roads[].vertexes`` 는 **평평한 배열**이다(실측).

    쌍이 아니라 ``[lng, lat, lng, lat, ...]`` 로 오므로 둘씩 끊어 읽어야 한다.
    쌍으로 착각해 그대로 넣으면 좌표 절반이 경도 자리에 들어간다.
    """
    out: list[list[float]] = []
    for route in data.get("routes") or []:
        for section in route.get("sections") or []:
            for road in section.get("roads") or []:
                flat = road.get("vertexes") or []
                for i in range(0, len(flat) - 1, 2):
                    try:
                        out.append([float(flat[i + 1]), float(flat[i])])
                    except (TypeError, ValueError):
                        continue
    return _decimate(out)


# Partly AI-generated (Claude)
# 후보 목록에 싣는 경로를 줄일 때 원래 선에서 벗어나도 되는 거리(m). 지도 미리보기 전용이다.
#
# 1m 는 가장 확대한 지도(lv3, 한 단위 1m)에서도 한 칸이다. 실측(신림역→서울대, 카카오가 준
# 후보 경로 8개의 합): 1,051점 → 656점.
PREVIEW_TOLERANCE_M = 1.0


def preview_path(
    points: list[list[float]], tolerance_m: float = PREVIEW_TOLERANCE_M
) -> list[list[float]]:
    """후보 목록에 싣는 경로. 모양은 지키고 점과 자릿수를 줄인다.

    경로 선택 화면은 후보마다 지도 미리보기를 연다. 후보가 최대 [CANDIDATE_LIMIT] 개이고
    좌표도 그만큼 실리므로, 그대로 실으면 응답이 커진다. 그래서 둘을 줄인다.

    - **점**: 원래 선에서 [tolerance_m] 안쪽인 점을 뺀다(더글러스-포이커). 고르게
      솎으면([_decimate]) 굽은 길에서 선이 길을 벗어나지만, 이 방법은 굽은 곳의 점을 남긴다.
      처음과 끝은 반드시 남는다.
    - **자릿수**: 소수 6자리(약 0.1m)로 자른다. 카카오 자동차 좌표는 14자리가 온다.

    알람 계획에 저장하는 경로(`resolve_route`·`best_route`)에는 쓰지 않는다.
    """
    kept = _simplify(points, tolerance_m)
    return [[round(lat, 6), round(lng, 6)] for lat, lng in kept]


def _simplify(points: list[list[float]], tolerance_m: float) -> list[list[float]]:
    """더글러스-포이커. 거리는 경로 가운데 위도의 평면(m)에서 잰다."""
    n = len(points)
    if n < 3:
        return [list(p) for p in points]
    cos = math.cos(math.radians(sum(p[0] for p in points) / n))
    xy = [(p[1] * METERS_PER_DEGREE * cos, p[0] * METERS_PER_DEGREE) for p in points]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        (ax, ay), (bx, by) = xy[i], xy[j]
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        worst, at = -1.0, -1
        for k in range(i + 1, j):
            px, py = xy[k]
            t = 0.0 if length_sq == 0 else max(
                0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq)
            )
            d = math.hypot(px - ax - t * dx, py - ay - t * dy)
            if d > worst:
                worst, at = d, k
        if worst > tolerance_m:
            keep[at] = True
            stack.append((i, at))
            stack.append((at, j))
    return [list(p) for p, k in zip(points, keep) if k]


def _decimate(points: list[list[float]], cap: int = MAX_PATH_POINTS) -> list[list[float]]:
    """점이 너무 많으면 고르게 솎아 낸다. 처음과 끝은 반드시 남긴다.

    끝점을 잃으면 경로선이 목적지 앞에서 끊기고, 진행률의 분모도 짧아진다.
    """
    if len(points) <= cap:
        return points
    stride = len(points) / (cap - 1)
    kept = [points[int(i * stride)] for i in range(cap - 1)]
    kept.append(points[-1])
    return kept


def path_length_m(points: list[list[float]]) -> int:
    """폴리라인의 실제 길이(m). 진행률의 분모다.

    직선거리가 아니라 **경로를 따라간 누적 거리**다. 둘을 섞으면 지하철이
    돌아가는 구간에서 진행률이 100%를 넘거나 거꾸로 줄어든다.

    검증: 신림역→강남역 2호선에서 이 식이 9.98km, 카카오 ``totalDistance`` 가
    10,040m 로 0.6% 차이였다.
    """
    total = 0.0
    for i in range(1, len(points)):
        (lat1, lng1), (lat2, lng2) = points[i - 1], points[i]
        cos = math.cos(math.radians((lat1 + lat2) / 2))
        dy = (lat2 - lat1) * METERS_PER_DEGREE
        dx = (lng2 - lng1) * METERS_PER_DEGREE * cos
        total += math.hypot(dx, dy)
    return round(total)


def _vehicle_info(vehicle) -> dict:
    vehicle = vehicle if isinstance(vehicle, dict) else {}
    return {
        "name": str(vehicle.get("name") or vehicle.get("busNo") or "").strip(),
        "vehicle_type": str(vehicle.get("type") or "").strip(),
    }


def _alternative_vehicles(vehicles: list) -> list[dict]:
    """같은 구간의 대체 노선. 대표·중복·이름 없는 항목은 제외한다."""
    seen = {_vehicle_info(vehicles[0])["name"]} if vehicles else set()
    alternatives = []
    for raw in vehicles[1:]:
        item = _vehicle_info(raw)
        if item["name"] and item["name"] not in seen:
            seen.add(item["name"])
            alternatives.append(item)
    return alternatives


def _segments(
    route: dict,
    total_seconds: int,
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
) -> list[dict]:
    """이동을 눈에 보이는 구간으로 쪼갠다. 앱이 가로 막대로 그린다.

    ## 왜 steps 를 그대로 쓸 수 없나

    `steps` 에는 **탑승 구간과 환승 도보만** 들어 있다. 집에서 첫 정류장까지,
    마지막 정류장에서 목적지까지의 도보가 빠져 있어서 `steps` 의 시간 합이
    `totalTime` 보다 작다 — 실측으로 25분 경로에서 9분 30초가 비었다.

    그 차이는 **앞 도보 + 차를 기다린 시간 + 뒤 도보**가 섞인 값이고 API 가
    쪼개 주지 않는다. 그래서 이렇게 한다.

      1. `path.points` 의 첫 점·끝 점으로 앞뒤 도보 **거리**를 구한다.
      2. 거리를 도보 속도로 나눠 앞뒤 도보 시간을 잡는다.
      3. 남은 시간은 **대기**다. 첫 탑승 구간 바로 앞에 붙인다 — 정류장에서
         기다리는 것이 맞고, 지어낸 위치가 아니다.

    합은 항상 `totalTime` 과 같게 맞춘다. 막대의 총 길이가 제목의 소요시간과
    다르면 사용자가 둘 중 어느 것을 믿어야 할지 알 수 없다.

    ## 반환 모양

        [{"kind": "walk"|"bus"|"subway"|"wait", "seconds": 240,
          "label": "도보", "vehicle": "5511", "vehicle_type": "지선"}]

    `kind` 는 색을 고르는 열쇠이고 `vehicle_type` 은 버스 색을 가른다
    (지선 녹색, 간선 파란색 …). 색은 **앱이 정한다** — 서버가 hex 를 내리면
    다크 모드를 바꿀 때마다 서버를 배포해야 한다.
    """
    steps = route.get("steps") or []
    if not steps:
        return []

    # 출발 좌표로 권역을 정한다. 도시철도 경로가 권역을 넘는 경우는 없다 —
    # 수도권과 부산을 지하철로 잇는 노선이 없다.
    region = region_for(start_lat, start_lng)

    body: list[dict] = []
    for step in steps:
        props = step.get("properties") or {}
        seconds = props.get("time") or 0
        if seconds <= 0:
            continue
        kind = {"BUS": "bus", "SUBWAY": "subway", "WALKING": "walk"}.get(props.get("type"))
        if kind is None:
            continue

        seg = {"kind": kind, "seconds": int(seconds), "label": ""}

        # 실시간 버스 도착정보는 ARS 정류소 번호가 필요하다. 카카오는 번호를
        # 주지 않지만 path.points[0] 이 승차점 좌표라, 이 좌표로 200m 안의
        # 서울 정류소를 찾을 수 있다. 지하철은 역 이름으로 바로 조회되지만
        # 같은 모양을 유지하려고 좌표도 함께 둔다.
        boarding, alighting = _step_endpoints(step)
        if boarding is not None:
            seg["boarding_lat"], seg["boarding_lng"] = boarding
        if alighting is not None:
            seg["alighting_lat"], seg["alighting_lng"] = alighting

        # 정류장·역 이름을 순서대로 담는다. 앱이 이걸로 체크포인트 목록을 그린다.
        # 첫 항목이 승차 지점, 마지막이 하차 지점이다. 중간은 지나치는 곳이라
        # 개수만 쓴다(전부 그리면 카드가 화면을 넘는다).
        stops = [
            str((st or {}).get("name") or "").strip()
            for st in (props.get("stops") or [])
        ]
        seg["stops"] = [s for s in stops if s]

        if kind == "walk":
            seg["label"] = "도보"
        else:
            vehicles = props.get("vehicles") or []
            first = _vehicle_info(vehicles[0] if vehicles else {})
            name = first["name"]
            seg["vehicle"] = name
            # 지하철은 "2호선" 이 곧 색이고, 버스는 "지선" 같은 종류가 색이다.
            seg["vehicle_type"] = first["vehicle_type"]
            seg["alt_vehicles"] = _alternative_vehicles(vehicles)
            seg["label"] = name or ("지하철" if kind == "subway" else "버스")
            # "2호선 (신림 > 강남)" 형태. 사람이 읽는 한 줄이라 그대로 넘긴다.
            guidance = props.get("guidance")
            if guidance:
                seg["guidance"] = str(guidance).strip()
            # **노선 색을 고르는 데 필요하다.** 이름만으로는 서울 1호선과
            # 부산 1호선을 구분할 수 없다. 근거는 [region_for] 주석에 있다.
            seg["region"] = region
        body.append(seg)

    if not body:
        return []

    inner = sum(s["seconds"] for s in body)
    leftover = max(0, int(total_seconds) - inner)

    # 앞뒤 도보 거리 → 시간. 좌표가 없으면 0 이 되고 전부 대기로 남는다.
    first_point, _ = _step_endpoints(steps[0])
    _, last_point = _step_endpoints(steps[-1])

    def walk_seconds(a: tuple[float, float] | None, b: tuple[float, float] | None) -> int:
        if a is None or b is None:
            return 0
        meters = _haversine_meters(a[0], a[1], b[0], b[1])
        return int(round(meters / WALK_METERS_PER_MINUTE * 60))

    access = walk_seconds((start_lat, start_lng), first_point)
    egress = walk_seconds(last_point, (end_lat, end_lng))

    # 환산값이 남은 시간보다 크면 비율로 줄인다. 합이 총시간을 넘으면 막대가
    # 제목과 어긋난다.
    if access + egress > leftover and (access + egress) > 0:
        scale = leftover / (access + egress)
        access = int(access * scale)
        egress = leftover - access
    wait = leftover - access - egress

    out: list[dict] = []
    if access > 0:
        out.append({"kind": "walk", "seconds": access, "label": "도보"})
    if wait > 0:
        out.append({"kind": "wait", "seconds": wait, "label": "대기"})
    out.extend(body)
    if egress > 0:
        out.append({"kind": "walk", "seconds": egress, "label": "도보"})

    return out


def _vehicle_chain(route: dict) -> list[str]:
    """탑승 구간별 대표 노선.

    **`step.properties.vehicles` 는 이동 순서가 아니라 같은 구간을 지나는 대체
    노선 목록이다.** 처음에는 전부 이어 붙였다가 "5516 → 6514 → N75 → 5511"
    처럼 환승 1회인데 노선이 4개인 표기가 나왔다. 구간마다 첫 노선만 대표로
    쓴다. 대체 노선 수는 실제 표시되는 segments에서 계산한다.
    """
    chain: list[str] = []
    for step in route.get("steps") or []:
        vehicles = (step.get("properties") or {}).get("vehicles") or []
        if not vehicles:
            continue
        name = _vehicle_info(vehicles[0])["name"]
        if name:
            chain.append(name)
    return chain


def _mode_labels(route: dict) -> list[str]:
    """수단 라벨 순서. `["지하철", "도보", "버스"]` 형태."""
    labels = []
    for step in route.get("steps") or []:
        t = (step.get("properties") or {}).get("type")
        label = {"SUBWAY": "지하철", "BUS": "버스", "WALKING": "도보"}.get(t)
        if label and (not labels or labels[-1] != label):
            labels.append(label)
    return labels


def _summary_bits(minutes, distance_m, transfers, fare) -> str:
    bits = [f"{minutes}분"]
    if distance_m:
        bits.append(f"{distance_m / 1000:.1f}km")
    if transfers:
        bits.append(f"환승 {transfers}회")
    if fare:
        bits.append(f"{fare:,}원")
    return " · ".join(bits)


def _transit_pool(
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    with_path: bool = False,
) -> tuple[list[dict], dict[str, float], bool]:
    """카카오 대중교통 응답 전부를 후보 모양으로 바꾼다. 같은 노선 조합은 가장 빠른 것 하나다.

    `(후보, {key: 초}, degraded)`. 초는 표시용 분으로 반올림하기 전 값이다 — 20분 1초와
    20분을 같은 20분으로 비교하면 최단이 둘이 된다. 추리기 전이라 화면에 내리지 않는다.
    `resolve_route` 는 고른 경로를 여기서 찾는다.
    """
    qs = urllib.parse.urlencode(
        {
            "start_x": f"{start_lng}",
            "start_y": f"{start_lat}",
            "end_x": f"{end_lng}",
            "end_y": f"{end_lat}",
            "input_coord": "WGS84",
            "output_coord": "WGS84",
        }
    )
    data, degraded = _get(f"{TRANSIT_URL}?{qs}")
    if degraded or not data or data.get("status") != "OK":
        return [], {}, True

    routes: list[tuple[float, dict]] = []
    for route in data.get("routes") or []:
        props = route.get("properties") or {}
        seconds = props.get("totalTime")
        if not seconds:
            continue
        chain = _vehicle_chain(route)
        if not chain:
            continue
        labels = _mode_labels(route)
        minutes = max(1, round(seconds / 60))
        item = {
            "key": f"transit:{'>'.join(chain)}",
            "kind": "transit",
            "mode": "+".join(labels) if labels else "대중교통",
            "minutes": minutes,
            "distance_m": props.get("totalDistance"),
            "transfers": props.get("transfers") or 0,
            # 일부 후보는 요금 계산이 비어 온다. 0 으로 위조하지 않고 None 을 유지한다.
            "fare": (props.get("fare") or {}).get("value"),
            "source": "kakao_transit",
            # 앱이 가로 막대로 그린다. 합은 totalTime 과 같다.
            "segments": _segments(route, seconds, start_lat, start_lng, end_lat, end_lng),
        }
        if with_path:
            path = transit_route_path(route)
            item["path"] = path
            # 카카오가 준 totalDistance 를 그대로 쓰지 않는다. 진행률의 분모는
            # **우리가 보관한 점들의 길이**여야 한다. 점을 솎아 냈으면 그만큼
            # 짧아지고, 그 차이를 무시하면 목적지에 닿아도 100%가 안 된다.
            item["path_distance_m"] = path_length_m(path)
        item["summary"] = _summary_bits(
            minutes, item["distance_m"], item["transfers"], item["fare"]
        )
        routes.append((seconds, item))

    # 빠른 것부터 본다. 먼저 온 것이 대표다.
    #
    # - 같은 노선 조합이 또 오면 버린다(전과 같다). 같은 정류장이면 버스만 대체 노선에 더한다.
    # - 노선 조합은 달라도 버스 번호만 다르면 한 후보로 합친다(사용자 요청 10-29). 대표가 아닌
    #   경로의 버스는 같은 구간의 대체 노선(`alt_vehicles`)이 된다. 앱은 대체 노선을 이미 승차
    #   행의 칩으로 그린다. 합친 경로의 key 는 `member_keys` 에 남는다 — 일정에 저장된 key 가
    #   대표가 아니어도 이 카드로 찾는다([resolve_route]).
    groups: list[dict] = []
    durations: dict[str, float] = {}
    for seconds, item in sorted(routes, key=lambda pair: (pair[0], pair[1]["key"])):
        durations.setdefault(item["key"], seconds)
        group = next(
            (g for g in groups if item["key"] in g["member_keys"] or _same_shape(g, item)),
            None,
        )
        if group is None:
            item["member_keys"] = [item["key"]]
            item["minutes_max"] = item["minutes"]
            groups.append(item)
            continue
        if not _same_shape(group, item):
            continue
        _merge_vehicles(group, item)
        if item["key"] not in group["member_keys"]:
            group["member_keys"].append(item["key"])
        group["minutes_max"] = max(group["minutes_max"], item["minutes"])

    for group in groups:
        alt_count = sum(len(s.get("alt_vehicles", [])) for s in group["segments"])
        group["detail"] = _transit_label(group["key"])
        if alt_count:
            group["detail"] += f" (대체 {alt_count}개)"
    return groups, durations, False


def _ride_legs(item: dict) -> list[dict]:
    """버스·지하철 구간만. 도보·대기는 탄 곳과 내린 곳이 같으면 따라서 같다."""
    return [s for s in item.get("segments") or [] if s.get("kind") in ("bus", "subway")]


def _same_leg(a: dict, b: dict) -> bool:
    """같은 정류장에서 타고 같은 정류장에서 내리는 구간인가. 이름이 완전히 같아야 한다.

    이름이 없으면 같은 곳인지 알 수 없어 합치지 않는다.
    """
    if a["kind"] != b["kind"]:
        return False
    # 지하철은 노선이 곧 경로다. 버스만 번호가 달라도 된다.
    if a["kind"] == "subway" and a.get("vehicle") != b.get("vehicle"):
        return False
    stops_a, stops_b = a.get("stops") or [], b.get("stops") or []
    return (
        bool(stops_a and stops_b)
        and stops_a[0] == stops_b[0]
        and stops_a[-1] == stops_b[-1]
        and abs(a["seconds"] - b["seconds"]) <= TRANSIT_MERGE_MAX_RIDE_DIFF_SECONDS
    )


def _same_shape(a: dict, b: dict) -> bool:
    """버스 번호만 다른 경로인가. 탑승 구간마다 [_same_leg] 다."""
    legs_a, legs_b = _ride_legs(a), _ride_legs(b)
    return len(legs_a) == len(legs_b) and all(map(_same_leg, legs_a, legs_b))


def _merge_vehicles(into: dict, other: dict) -> None:
    """`other` 의 버스를 `into` 의 같은 구간 대체 노선에 더한다. 대표·중복은 뺀다."""
    for leg, extra in zip(_ride_legs(into), _ride_legs(other)):
        alts = leg.setdefault("alt_vehicles", [])
        names = {leg.get("vehicle")} | {v["name"] for v in alts}
        for vehicle in (
            {"name": extra.get("vehicle") or "", "vehicle_type": extra.get("vehicle_type") or ""},
            *extra.get("alt_vehicles", []),
        ):
            if vehicle["name"] and vehicle["name"] not in names:
                names.add(vehicle["name"])
                alts.append(dict(vehicle))


def _walk_seconds(item: dict) -> int:
    """걷는 시간(초). 집→정류장, 환승, 정류장→목적지 도보를 모두 더한다."""
    return sum(s["seconds"] for s in item.get("segments") or [] if s.get("kind") == "walk")


def _ride_kinds(item: dict) -> frozenset[str]:
    """타는 수단. `{"subway"}` · `{"bus"}` · `{"bus", "subway"}`."""
    return frozenset(
        s["kind"] for s in item.get("segments") or [] if s.get("kind") in ("bus", "subway")
    )


def _first_rides(item: dict) -> set[str]:
    """첫 승차 구간에서 탈 수 있는 노선. 대체 버스도 센다. 첫 차가 다르면 출발지에서 걸어가는
    정류장이 다르다."""
    legs = _ride_legs(item)
    if not legs:
        return set()
    names = {legs[0].get("vehicle") or ""}
    names |= {v.get("name") or "" for v in legs[0].get("alt_vehicles") or []}
    return names - {""}


def _transit_lines(item: dict) -> set[str]:
    """타는 노선 이름. 남는 칸을 채울 때 이미 고른 경로와 겹치는지 본다. 합친 경로의 버스도 센다."""
    keys = item.get("member_keys") or [item["key"]]
    return {line for key in keys for line in key.removeprefix("transit:").split(">")}


def _fare_lead(fastest: dict, items: list[dict], durations: dict[str, float]) -> dict | None:
    """가장 빠른 경로 대신 맨 앞에 둘 싼 경로(P16). 없으면 None. (Partly AI-generated (Claude))

    [TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS] 안으로 더 걸리고 [TRANSIT_FARE_LEAD_MIN_SAVING_WON] 이상
    싼 경로 중 가장 빠른 것(같으면 싼 것)이다. 시간은 반올림 전 초로 잰다. 요금을 모르는 경로는
    비교하지 않는다 — 모르는 요금을 싸다고도, 비싸다고도 할 수 없다.
    """
    fare = fastest.get("fare")
    if fare is None:
        return None
    base = durations[fastest["key"]]
    cheaper = [
        c for c in items
        if c["key"] != fastest["key"]
        and c.get("fare") is not None
        and fare - c["fare"] >= TRANSIT_FARE_LEAD_MIN_SAVING_WON
        and durations[c["key"]] - base <= TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS
    ]
    if not cheaper:
        return None
    return min(cheaper, key=lambda c: (durations[c["key"]], c["fare"], c["key"]))


def recommended_candidate(candidates: list[dict], rank=None) -> dict | None:
    """기본으로 고를 후보. 사용자 기록(BE-PREF `preferred_key`)이 없을 때 쓴다. (Partly AI-generated (Claude))

    가장 빠른 후보다(`rank`, 기본은 `fastest_key` 와 같은 분·환승 순위). 다만 그것이 대중교통이고
    요금 규칙이 앞세운 경로(`fare_saving`, [_fare_lead])가 있으면 그 경로다 — 몇 분 빠르다고 훨씬 비싼
    버스를 기본으로 두지 않는다. 앞세운 경로보다 빠르거나 같은 도보·자전거([FREE_KINDS])가 있으면
    그쪽이다(더 빠르고 더 싸다). 동률이면 앞세운 경로다.

    경로 후보 응답의 `recommended_key`, 고른 수단의 기본 후보(`route_preference`), 경로를 고르지
    않은 일정의 알람 경로(`best_route`)가 모두 이 규칙이다.

    대표 밖 대중교통(`extra`, [TRANSIT_MAIN_COUNT])은 고르지 않는다. 분은 반올림이라 가장 빠른 경로와 같은 분에
    환승이 적은 `extra` 경로가 있을 수 있는데, 0.18.0 앱은 그 카드를 그리지 않는다(12-01 리뷰).
    """
    candidates = [c for c in candidates if not c.get("extra")] or candidates
    if not candidates:
        return None
    rank = rank or (lambda c: (c["minutes"], c.get("transfers", 0)))
    fastest = min(candidates, key=rank)
    lead = next((c for c in candidates if c.get("fare_saving")), None)
    if lead is None or fastest.get("kind") != "transit":
        return fastest
    return min([lead, *(c for c in candidates if c.get("kind") in FREE_KINDS)], key=rank)


def _transit_candidates(
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    with_path: bool = False,
) -> tuple[list[dict], bool]:
    """대중교통 후보. 중복을 합치고 기준별 대표를 앞에 둔다. 상한은 없다([CANDIDATE_LIMITS]).

    ``with_path`` 는 경로 폴리라인을 함께 담는다. 기본값은 False 다. `route_candidates` 는
    경로 선택 화면의 미리보기를 위해, `best_route` 는 알람 지도에 쓰려고 켠다.
    후보마다 [preview_path] 로 점과 자릿수를 줄인다.

    고르는 순서(이미 담긴 경로는 건너뛴다):

      1. 가장 빠른 것
         (요금 규칙 P16: 그보다 5분 안으로 더 걸리고 500원 이상 싼 것이 있으면 그것도 함께 담고
         목록 맨 앞에 둔다 — [_fare_lead], [TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS])
      2. 환승이 가장 적은 것
      3. 걷는 시간이 가장 짧은 것 — 짐이 많거나 비 오는 날
      4. 지하철만 타는 것 중 가장 빠른 것
      5. 버스만 타는 것 중 가장 빠른 것
      6. 지하철과 버스를 섞는 것 중 가장 빠른 것
      7. 요금이 가장 싼 것(요금 모르는 경로는 뺀다)
      8. 남는 칸: 첫 차가 아직 목록에 없는 경로를 빠른 순으로, 그다음 이미 고른 경로에 없는
         노선이 많은 것부터.
      9. 너무 느린 경로: 맨 뒤에 빠른 순으로. 최단·환승·도보·요금 배지를 받지 않는다.

    너무 느린 경로([TRANSIT_SLOW_MAX_RATIO], [TRANSIT_SLOW_MAX_EXTRA_SECONDS])는 2(환승 최소)
    말고는 1~8에 넣지 않는다. 2~7의 동률은 빠른 쪽이다. 3개였을 때는 1·2·7과 지하철 최단만 봐서, 같은
    노선을 조금씩 바꾼 경로가 남는 칸을 채웠다(사용자 요청 10-29). 1~8의 순서가 상한이 7개였을 때와
    같으므로 앞 7개도 그때와 같다(12-01). (Partly AI-generated (Claude))
    """
    pool, durations, degraded = _transit_pool(
        start_lat, start_lng, end_lat, end_lng, with_path=with_path
    )
    if degraded or not pool:
        return [], True

    walks = {c["key"]: _walk_seconds(c) for c in pool}
    fastest_seconds = min(durations[c["key"]] for c in pool)

    def fastest(item):
        return durations[item["key"]], item["key"]

    limit = CANDIDATE_LIMITS["transit"]
    picked: list[dict] = []
    seen: set[str] = set()

    def full() -> bool:
        return limit is not None and len(picked) >= limit

    def take(item: dict | None) -> None:
        if item is None or item["key"] in seen or full():
            return
        seen.add(item["key"])
        picked.append(item)

    def best(items: list[dict], *first) -> dict | None:
        """`first` 기준이 가장 작은 것. 동률이면 빠른 것."""
        if not items:
            return None
        return min(items, key=lambda c: (*(f(c) for f in first), *fastest(c)))

    cutoff = min(
        fastest_seconds * TRANSIT_SLOW_MAX_RATIO,
        fastest_seconds + TRANSIT_SLOW_MAX_EXTRA_SECONDS,
    )
    quick = [c for c in pool if durations[c["key"]] < cutoff]

    first = best(pool)
    # 요금 규칙(P16)이 앞세울 경로는 가장 빠른 것 바로 다음에 담는다. 뒤 기준들이 칸을 다 채워도
    # 빠지지 않아야 맨 앞에 둘 수 있다.
    lead = _fare_lead(first, quick, durations)
    take(first)
    take(lead)
    take(best(pool, lambda c: c["transfers"]))
    take(best(quick, lambda c: walks[c["key"]]))
    take(best([c for c in quick if _ride_kinds(c) == {"subway"}]))
    take(best([c for c in quick if _ride_kinds(c) == {"bus"}]))
    take(best([c for c in quick if _ride_kinds(c) == {"bus", "subway"}]))
    take(best([c for c in quick if c["fare"] is not None], lambda c: c["fare"]))

    # 남는 칸.
    #
    # - 첫 차가 아직 목록에 없는 경로가 먼저다. 빠른 순이다. 출발지에서 걸어가는 정류장이 달라
    #   실제로 다른 선택지다(사용자 10-31: 5519 → 152 → 2호선만 보이고 152 정류장까지 걸어가는
    #   152 → 2호선이 없었다). 노선이 이미 다 보인다고 뒤로 밀지 않는다.
    # - 그다음은 이미 고른 경로에 없는 노선이 많은 것. 빠른 순으로만 채우면 가장 빠른 경로의
    #   뒤 버스 번호만 바꾼 것들이 들어온다.
    rest = [c for c in quick if c["key"] not in seen]
    while rest and not full():
        firsts = set().union(*(_first_rides(c) for c in picked))
        used = set().union(*(_transit_lines(c) for c in picked))

        def fill_order(c):
            if not _first_rides(c) & firsts:
                return (0, 0, *fastest(c))
            return (1, -len(_transit_lines(c) - used), *fastest(c))

        nxt = min(rest, key=fill_order)
        take(nxt)
        rest.remove(nxt)

    # 비교 배지를 받을 후보. 느린 경로는 아래에서 뒤에 붙지만 여기에는 없다. 최솟값은 앞 7개
    # (`extra: false`)로만 잰다 — 7개 상한 때와 같은 배지가 같은 카드에 붙어야 0.18.0 앱 화면이 그대로다
    # (12-01 리뷰). 그 뒤 후보는 그 최솟값과 같을 때만 같은 배지를 받는다.
    compared = list(picked)
    compared_keys = {c["key"] for c in compared}
    main = compared[:TRANSIT_MAIN_COUNT]

    # 너무 느린 경로(9). 상한이 없으면 버리지 않고 맨 뒤에 빠른 순으로 둔다(12-01).
    for item in sorted((c for c in pool if c["key"] not in seen), key=fastest):
        take(item)

    # 배지는 대표 선택과 별개다. **느리지 않은 후보끼리** 비교한다 — 64분 심야버스가 50초 덜
    # 걷는다고 "최소 도보" 를 가져가면 쓸 만한 카드에는 배지가 없다(10-31). 같은 경로가 여러 기준을
    # 만족하거나 동률이면 해당 배지를 모두 준다(카드 한 줄에 들어가게 최대 3개). 요금 미상(None)은
    # 최소 비용 비교에서 제외한다.
    fewest_transfers = min(c["transfers"] for c in main)
    least_walk = min(walks[c["key"]] for c in main)
    cheapest_fare = min((c["fare"] for c in main if c["fare"] is not None), default=None)
    for item in picked:
        badges = []
        is_compared = item["key"] in compared_keys
        if item is lead:
            # Partly AI-generated (Claude) — P16. 맨 앞에 둔 이유가 첫 배지이자 `reason` 이다.
            saving = first["fare"] - lead["fare"]
            lead["fare_saving"] = {
                "compared_key": first["key"],
                "won": saving,
                "extra_minutes": max(0, lead["minutes"] - first["minutes"]),
            }
            badges.append(TRANSIT_FARE_LEAD_BADGE.format(won=saving))
        if is_compared and durations[item["key"]] == fastest_seconds:
            badges.append("최단 시간")
        if is_compared and item["fare"] is not None and item["fare"] == cheapest_fare:
            badges.append("최소 비용")
        if is_compared and item["transfers"] == fewest_transfers:
            badges.append("최소 환승")
        if is_compared and walks[item["key"]] == least_walk:
            badges.append("최소 도보")
        # Partly AI-generated (Claude) — BE-BADGE. 비교가 아니라 그 경로의 성질이다. 버스를 타지 않고
        # 지하철로만 가면 붙인다(걷는 구간은 상관없다). 상한(3개)에 걸려도 빠지지 않게 비교 배지를
        # 하나 덜 보인다 — 시안이 이 배지를 카드에 늘 보여 준다.
        # 지도에 그리지 않는 탈것(배 등)은 구간에서 빠지고 key 에만 남는다. key 의 노선 수와 탄 구간 수가
        # 같아야 모든 탈것이 지하철이다(BADGE 리뷰).
        if _ride_kinds(item) == SUBWAY_ONLY_KINDS and len(_ride_legs(item)) == len(
            item["key"].removeprefix("transit:").split(">")
        ):
            badges = [*badges[: TRANSIT_MAX_BADGES - 1], SUBWAY_ONLY_BADGE]
        item["badges"] = badges[:TRANSIT_MAX_BADGES]
        item["reason"] = item["badges"][0] if item["badges"] else ""

    if lead is not None:
        picked.insert(0, picked.pop(next(i for i, c in enumerate(picked) if c is lead)))
    # 7개 상한 때의 목록(대표 · 남는 칸)만 `extra: false` 다. 너무 느린 경로(9)는 대표가 7개보다 적어
    # 앞 칸에 오더라도 `extra` 다(12-01 리뷰: 25·28·45분이면 0.18.0 앱이 전에 없던 45분 카드를 보였다).
    for i, item in enumerate(picked):
        item["extra"] = i >= TRANSIT_MAIN_COUNT or item["key"] not in compared_keys
    return picked, False


def _single_route_candidate(
    url: str,
    key: str,
    mode: str,
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    with_path: bool = False,
) -> dict | None:
    """도보·자전거처럼 `route` 단수 + `properties` 구조인 응답을 후보 하나로."""
    qs = urllib.parse.urlencode(
        {
            "start_x": f"{start_lng}",
            "start_y": f"{start_lat}",
            "end_x": f"{end_lng}",
            "end_y": f"{end_lat}",
            "input_coord": "WGS84",
            "output_coord": "WGS84",
        }
    )
    data, degraded = _get(f"{url}?{qs}")
    if degraded or not data or data.get("status") != "OK":
        return None

    props = ((data.get("route") or {}).get("properties")) or {}
    seconds = props.get("totalTime")
    if not seconds:
        return None

    minutes = max(1, round(seconds / 60))
    distance_m = props.get("totalDistance")
    if key == "walk" and not (
        isinstance(distance_m, (int, float))
        and not isinstance(distance_m, bool)
        and math.isfinite(distance_m)
        and distance_m > 0
    ):
        distance_m = None
    item = {
        "key": key,
        "kind": key,
        "mode": mode,
        "minutes": minutes,
        "distance_m": distance_m,
        "transfers": 0,
        "fare": 0,
        "detail": "",
        "summary": _summary_bits(minutes, distance_m, 0, None),
        "source": f"kakao_{key}",
        "reason": "",
        # 처음부터 끝까지 한 수단이다. 구간이 하나여도 내려 준다 — 앱이
        # "구간이 있는 후보" 와 "없는 후보" 를 따로 그리지 않아도 되게.
        "segments": [{"kind": key, "seconds": int(seconds), "label": mode}],
    }
    if key == "walk":
        item.update(steps=None, kcal=None)
        if distance_m is not None:
            item["steps"] = round(distance_m / METERS_PER_STEP)
            item["kcal"] = round(distance_m / 1000 * KCAL_PER_KM)
            item["summary"] += f" · {item['steps']:,}걸음 · {item['kcal']}kcal (거리 기반 추정)"
    if key == "bicycle":
        item["bike_road_percent"] = bike_road_percent(data, distance_m)
    if with_path:
        path = legs_route_path(data)
        item["path"] = path
        item["path_distance_m"] = path_length_m(path)
    return item


# Partly AI-generated (Claude)
# 자전거도로로 보는 안내 문장의 낱말(공백을 지우고 본다). 카카오 자전거 길찾기에는 자전거도로 비율
# 필드가 없고 "자전거전용도로 진입 후 도림천자전거길 1.9km 이동" 같은 문장에만 나온다(task.md 13-0).
BIKE_ROAD_WORDS = ("자전거도로", "자전거전용", "자전거우선", "자전거길")


def bike_road_percent(data: dict, total_m) -> int | None:
    """자전거 경로 중 자전거도로 비율(0~100) **추정**. 계산할 수 없으면 None(앱은 칸을 비운다).

    안내 문장(`route.legs[].steps[].properties.guidance`)에 [BIKE_ROAD_WORDS] 가 들어간 step 의
    거리(`properties.distance`)를 더해 전체 거리로 나눈다. 전체 거리는 `totalDistance`, 없으면
    step 거리의 합이다. 안내 문장이 하나도 없으면 None 이다 — 0% 와 "모름" 을 섞지 않는다.
    문장 기준이라 정확하지 않다(task.md BE-14). 경사도는 카카오에 없어 내지 않는다.
    """
    steps = [
        step.get("properties") or {}
        for leg in ((data.get("route") or {}).get("legs")) or []
        for step in leg.get("steps") or []
    ]
    known = False
    on_road = 0.0
    step_total = 0.0
    for props in steps:
        distance = _meters(props.get("distance"))
        if distance is None:
            continue
        step_total += distance
        guidance = props.get("guidance")
        if not isinstance(guidance, str) or not guidance.strip():
            continue
        known = True
        text = "".join(guidance.split())
        if any(word in text for word in BIKE_ROAD_WORDS):
            on_road += distance
    total = _meters(total_m) or step_total
    if not known or total <= 0:
        return None
    return max(0, min(100, round(on_road / total * 100)))


def _meters(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return float(value)


# Partly AI-generated (Claude)
# 자동차 후보(BE-8, US-9). 카카오 모빌리티 길찾기를 기준(`priority`)마다 한 번씩 부른다.
# (key, priority, 카드에 붙일 이름). 앞의 것이 먼저이고, 겹치면 앞의 것이 남는다.
#
# 실측(2026-11-29, 4회. 서울대입구역 → 강남역 9.2km, → 서울대 정문 1.9km, `fixtures/kakao_car_priorities.json`):
# - `alternatives=true` 는 두 구간 모두 경로를 1개만 줬다. 한 번 호출로 여러 경로를 받을 수 없다.
# - `TIME` 은 `RECOMMEND` 와 같은 경로였다(거리 · 도로 같고 1초 차이). 호출만 늘어서 넣지 않는다.
# - `DISTANCE` 는 다른 경로였다(8.2km · 26분, 과천대로 경유. 추천은 9.2km · 24분, 반포대로 경유).
# - `avoid=toll`(무료도로)은 통행료가 있는 경로에서만 다를 수 있는데 실측하지 못해 넣지 않았다.
#
# **"car" 는 전과 같이 추천 경로다.** 저장된 선택(`route_key`, `preferred_key`, 계획 개정)이 그대로 맞는다.
# 후보 조회 1번에 자동차 호출이 1번에서 2번이 된다(docs/iter5/route-fare-and-car.md 2절).
CAR_VARIANTS = (
    ("car", "RECOMMEND", ""),
    ("car:distance", "DISTANCE", "최단 거리"),
)
CAR_KEYS = frozenset(key for key, _, _ in CAR_VARIANTS)
# 같은 경로로 보는 차이. 도로 이름 순서가 같고 거리 · 시간이 이만큼 안이면 앞의 것만 남긴다
# (실측에서 TIME 과 RECOMMEND 는 거리 · 도로가 같고 1초 차이였다).
CAR_SAME_ROUTE_MAX_DISTANCE_DIFF_M = 50
CAR_SAME_ROUTE_MAX_SECONDS_DIFF = 60


def _car_candidates(
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    with_path: bool = False,
) -> list[dict]:
    """자동차 후보들. 추천 경로("car")가 먼저이고, 기준별 경로 중 이미 담은 것과 다른 것만 더한다.

    추천 경로 조회가 실패하면 다른 기준도 부르지 않는다 — 카카오가 실패하는 날 쿼터만 쓴다.
    (Partly AI-generated (Claude))
    """
    out: list[dict] = []
    for key, _, _ in CAR_VARIANTS:
        item = _car_candidate(start_lat, start_lng, end_lat, end_lng, with_path=with_path, key=key)
        if item is None:
            if not out:
                return []
            continue
        if not any(_same_car_route(item, kept) for kept in out):
            out.append(item)
    return out[: CANDIDATE_LIMITS["car"]]


def _same_car_route(a: dict, b: dict) -> bool:
    """기준만 다르고 같은 길인가. 도로 이름 순서 · 거리 · 시간으로 본다."""
    seconds = [sum(s.get("seconds") or 0 for s in c.get("segments") or []) for c in (a, b)]
    return (
        a.get("road_names") == b.get("road_names")
        and abs((a.get("distance_m") or 0) - (b.get("distance_m") or 0))
        <= CAR_SAME_ROUTE_MAX_DISTANCE_DIFF_M
        and abs(seconds[0] - seconds[1]) <= CAR_SAME_ROUTE_MAX_SECONDS_DIFF
    )


def _car_candidate(
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    with_path: bool = False,
    key: str = "car",
) -> dict | None:
    """자동차 경로 하나. 모빌리티 API 는 호스트·파라미터 이름이 다르다(origin/destination).

    `key` 는 [CAR_VARIANTS] 의 key 다. 그 기준(`priority`)으로 한 번 부른다.

    요금은 택시 예상액을 쓴다. 자기 차가 있는 사용자는 통행료만 보면 되지만
    이 앱의 맥락(늦었을 때의 대안)에서는 택시비가 판단 근거다.
    """
    variant = next((v for v in CAR_VARIANTS if v[0] == key), None)
    if variant is None:
        return None
    _, priority, label = variant
    qs = urllib.parse.urlencode(
        {
            "origin": f"{start_lng},{start_lat}",
            "destination": f"{end_lng},{end_lat}",
            "priority": priority,
        }
    )
    data, degraded = _get(f"{CAR_URL}?{qs}")
    if degraded or not data:
        return None

    routes = data.get("routes") or []
    if not routes:
        return None
    summary = routes[0].get("summary") or {}
    seconds = summary.get("duration")
    if not seconds:
        return None

    minutes = max(1, round(seconds / 60))
    taxi = (summary.get("fare") or {}).get("taxi")
    item = {
        "key": key,
        "kind": "car",
        # 이름은 기준과 상관없이 "자동차" 다. 이동 보정이 수단 이름으로 묶인다(`routing.models`).
        "mode": "자동차",
        "minutes": minutes,
        "distance_m": summary.get("distance"),
        "transfers": 0,
        "fare": taxi,
        # 카드마다 어떤 길인지 한 줄에 보인다("최단 거리 · 택시 예상액"). 추천 경로는 전과 같다.
        "detail": " · ".join(part for part in (label, "택시 예상액" if taxi else "") if part),
        "summary": _summary_bits(minutes, summary.get("distance"), 0, taxi),
        "source": "kakao_car",
        "reason": "",
        "segments": [{"kind": "car", "seconds": int(seconds), "label": "자동차"}],
        "road_names": list(dict.fromkeys(
            name
            for section in routes[0].get("sections") or []
            for road in section.get("roads") or []
            if (name := str(road.get("name") or "").strip())
        )),
    }
    if with_path:
        path = car_route_path(data)
        item["path"] = path
        item["path_distance_m"] = path_length_m(path)
    return item


def route_candidates(
    start_lat: float, start_lng: float, end_lat: float, end_lng: float
) -> tuple[list[dict], bool]:
    """사용자가 고를 만한 경로 후보 목록.

    **쿼터** — 한 번에 최대 5번 외부 호출한다(대중교통·도보·자전거·자동차 기준 2개, [CAR_VARIANTS]).
    사용자가 일정을 추가하면서 명시적으로 요청할 때만 부른다. 알람 재계산에서는
    [resolve_route] 로 선택된 경로 하나만 조회한다(자동차도 고른 기준 하나만 1번).

    도보는 오래 걸려도 목록에 둔다(11-04). 40분 넘으면 뺐더니 앱 도보 탭이 비어 눌리지
    않았다. 도보는 탭이 따로 있어 다른 수단의 자리를 차지하지 않는다. 카카오 도보 조회가
    실패할 때만 빠진다.

    **모든 후보에 경로 좌표(`path`)를 싣는다.** 경로 선택 화면이 수단마다 지도
    미리보기를 연다(도보·자전거 BE-23, 자동차·대중교통 2026-10-18). 같은 응답의 좌표라
    카카오 호출은 늘지 않는다. 응답 크기는 [preview_path] 로 줄인다.
    """
    candidates: list[dict] = []

    walk = _single_route_candidate(
        WALK_URL, "walk", "도보", start_lat, start_lng, end_lat, end_lng,
        with_path=True,
    )

    # 걸어서 갈 만한 거리면 대중교통을 조회하지 않는다. 쿼터를 아끼고,
    # 짧은 거리에서 대중교통은 대기·환승 때문에 오히려 느리다.
    if walk and (walk.get("distance_m") or 0) <= WALK_ONLY_METERS:
        walk["reason"] = "걸어갈 수 있는 거리"
        return _with_preview_paths([walk]), False

    transit, transit_degraded = _transit_candidates(
        start_lat, start_lng, end_lat, end_lng, with_path=True
    )
    candidates.extend(transit)

    if walk:
        candidates.append(walk)

    bicycle = _single_route_candidate(
        BICYCLE_URL, "bicycle", "자전거", start_lat, start_lng, end_lat, end_lng,
        with_path=True,
    )
    if bicycle:
        candidates.append(bicycle)

    candidates.extend(_car_candidates(start_lat, start_lng, end_lat, end_lng, with_path=True))

    if not candidates:
        return [], True

    # 빠른 순. 같으면 환승 적은 순. 요금 규칙(P16)이 앞세운 대중교통만 대중교통 맨 앞 자리로 옮긴다.
    # 대표 밖 대중교통(`extra`)은 맨 뒤에 따로 빠른 순이다([TRANSIT_MAIN_COUNT]). 섞어 정렬하면 0.18.0
    # 앱이 대표 7개가 아니라 가장 빠른 7개를 보여 환승 최소·지하철만 경로가 빠진다(12-01 리뷰).
    for c in candidates:
        c.setdefault("extra", False)
    candidates.sort(key=lambda c: (c["extra"], c["minutes"], c["transfers"]))
    _lead_first(candidates)

    # 대중교통 배지는 같은 수단 내 비교 결과를 유지한다. 다른 수단의 기존
    # reason 라벨만 전체 목록 기준으로 매긴다.
    for c in candidates:
        if c["kind"] != "transit" and c["reason"] == "가장 빠름":
            c["reason"] = ""
    if candidates[0]["kind"] != "transit":
        candidates[0]["reason"] = "가장 빠름"

    # 돈이 드는 수단 중 가장 싼 것에 표시. 도보·자전거(0원)는 제외한다 —
    # "가장 저렴" 이 늘 도보가 되면 정보가 없다.
    priced = [c for c in candidates if c["fare"]]
    if len(priced) > 1:
        cheapest = min(priced, key=lambda c: (c["fare"], c["minutes"]))
        if cheapest["kind"] != "transit" and not cheapest["reason"]:
            cheapest["reason"] = "가장 저렴"

    # 실시간 정보는 경로 자체와 수명이 다르다. 최종 목록을 고른 뒤에만, 대표 밖(`extra`)을 빼고 붙인다.
    # 대중교통 상한을 없앴어도(12-01) 버스·지하철 API 조회는 대표 7개분 그대로다. 외부 조회는 전체
    # 마감 없이 호출마다 4초라, 후보가 는 만큼 묶음을 늘리면 응답이 길어진다(12-01 리뷰).
    # 키가 없거나 외부 API 가 실패해도 함수가 후보를 그대로 둔다.
    from apps.routing.realtime import enrich_candidates

    enrich_candidates([c for c in candidates if not c["extra"]])
    return _with_preview_paths(candidates), transit_degraded and not transit


def _lead_first(candidates: list[dict]) -> None:
    """요금 규칙이 앞세운 대중교통(`fare_saving`)을 첫 대중교통 자리로 옮긴다. 다른 수단의 순서는
    그대로다. 앱은 수단 안에서 서버 순서를 지킨다. (Partly AI-generated (Claude))"""
    at = next((i for i, c in enumerate(candidates) if c.get("fare_saving")), None)
    if at is None:
        return
    first = next(i for i, c in enumerate(candidates) if c["kind"] == "transit")
    candidates.insert(first, candidates.pop(at))


def _with_preview_paths(candidates: list[dict]) -> list[dict]:
    """최종 후보의 경로를 [preview_path] 로 줄인다. 길이도 줄인 점으로 다시 잰다."""
    for item in candidates:
        if "path" in item:
            item["path"] = preview_path(item.get("path") or [])
            item["path_distance_m"] = path_length_m(item["path"])
    return candidates


def candidate_guide(candidate: dict, origin_label: str, destination_label: str) -> str:
    """이미 받은 경로 정보로만 안내한다. 주소·도로명을 새로 조회하거나 추측하지 않는다."""
    description = candidate["mode"]
    distance = candidate.get("distance_m")
    if (
        isinstance(distance, (int, float)) and not isinstance(distance, bool)
        and math.isfinite(distance) and distance > 0
    ):
        description += f" {distance / 1000:.1f}km"
    via = ""
    if candidate["kind"] == "car":
        roads = candidate.get("road_names") or []
        if roads:
            via = f"{', '.join(roads[:3])} 경유 "
    elif candidate["kind"] == "transit" and candidate.get("detail"):
        via = f"{candidate['detail']} 이용 "
    return (
        f"{origin_label} 출발 → {destination_label}까지 {description}, "
        f"{via}예상 소요 {candidate['minutes']}분"
    )


# 대안 만들기는 `alternatives` 에 있다(Factory, P40). 예전 이름을 그대로 둔다.
_transit_label = alternatives.transit_label
_with_alternative = alternatives.attach_faster


def resolve_route(
    route_key: str,
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
) -> tuple[dict | None, bool]:
    """선택된 경로 하나를 다시 조회한다.

    알람 재계산 때 쓴다. 후보 전체를 다시 받지 않고 **해당 수단만** 조회하므로
    호출이 1회다. 클라이언트가 보낸 소요시간을 그대로 신뢰하지 않는다 —
    조작 가능하고, 배차가 바뀌면 낡은 값이 된다.

    선택한 경로가 더 이상 없으면 `(None, True)` 를 돌려준다. 호출자가
    [best_route] 로 되돌릴지 판단한다.

    경로 폴리라인도 함께 받는다(`path`, `path_distance_m`). 후보 선택 화면은
    도보·자전거 경로를 미리 보여 주고, 이 함수는 알람 지도에 쓸 선택 경로를
    받는다. 기존 응답의 좌표를 쓰므로 카카오 호출이 늘지 않는다.

    대중교통을 고른 경우에는 `alternative` 가 함께 올 수 있다 — 같은 응답에서
    본 **더 빠른 후보**다([alternatives.attach_faster]). 도보·자전거·자동차는 후보 목록
    없이 한 번만 조회하므로 비교할 대상이 없고 `alternative` 가 없다. 대안을
    얻으려고 `best_route` 를 덧붙이면 갱신 한 번에 호출이 1회에서 3회로 늘어
    쿼터가 세 배가 된다.
    """
    if route_key == "walk":
        item = _single_route_candidate(
            WALK_URL, "walk", "도보", start_lat, start_lng, end_lat, end_lng,
            with_path=True,
        )
        return (item, False) if item else (None, True)

    if route_key == "bicycle":
        item = _single_route_candidate(
            BICYCLE_URL, "bicycle", "자전거", start_lat, start_lng, end_lat, end_lng,
            with_path=True,
        )
        return (item, False) if item else (None, True)

    if route_key in CAR_KEYS:
        # 고른 기준 하나만 부른다("car" 는 추천 경로, 전과 같다).
        item = _car_candidate(
            start_lat, start_lng, end_lat, end_lng, with_path=True, key=route_key
        )
        return (item, False) if item else (None, True)

    if route_key.startswith("transit:"):
        # 추린 5개가 아니라 카카오 응답 전부에서 찾는다. 추리는 기준(느린 경로 빼기 등)이
        # 바뀌거나 그날 순위가 밀려도, 카카오가 그 노선 조합을 아직 주면 고른 경로로
        # 계산한다. 화면 목록에서 빠졌다고 최단으로 바꾸면 사용자가 일부러 고른 느린
        # 직행 버스 대신 더 빠른 경로로 알람이 늦게 울린다.
        items, durations, degraded = _transit_pool(
            start_lat, start_lng, end_lat, end_lng, with_path=True
        )
        if degraded or not items:
            return None, True
        fastest = min(items, key=lambda c: (durations[c["key"]], c["key"]))
        for item in items:
            if route_key in item["member_keys"]:
                # 버스 번호만 다른 경로를 합친 후보라 대표 버스가 날마다 바뀔 수 있다. key 는
                # 고른 그대로 돌려준다. 바꾸면 `route_choice_honored` 가 거짓이 된다.
                found = item if item is fastest else alternatives.attach_faster(item, fastest)
                return {**found, "key": route_key}, False
        # 카카오가 그 조합을 더 주지 않는다. 그때는 가장 빠른 대중교통으로 대체한다.
        # 대체한 것이 곧 최단이므로 붙일 대안이 없다 — 화면은 대체 사실을
        # `route_choice_honored` 로 이미 알린다.
        logger.info("선택 경로 %s 가 사라졌다. 대중교통 최단으로 대체한다.", route_key)
        return fastest, False

    logger.warning("알 수 없는 route_key: %s", route_key)
    return None, True


def best_route(
    start_lat: float, start_lng: float, end_lat: float, end_lng: float
) -> tuple[dict | None, bool]:
    """도보와 대중교통 중 빠른 쪽을 고른다.

    사용자가 경로를 고르지 않았을 때의 기본값이다. 경로 선택 화면의 기본(`recommended_key`)과 같은
    규칙이다 — 몇 분 빠르지만 훨씬 비싼 대중교통 대신 요금 규칙(P16)이 앞세운 경로를 고른다
    ([recommended_candidate]). 그 경로는 더 느리므로 알람은 늦어지지 않고 그만큼 이르다.

    짧은 거리에서는 대중교통이 대기·환승 때문에 오히려 느리다. 둘을 모두
    조회해 비교하면 정확하지만 쿼터를 두 배로 쓴다. 그래서 먼저 도보를 보고,
    도보 거리가 [WALK_ONLY_METERS] 를 넘을 때만 대중교통을 조회한다.

    반환 형태는 [route_candidates] 의 항목과 같다(`key` 포함). 선택 경로와 기본
    경로가 같은 모양이어야 저장·표시 코드가 갈라지지 않는다.

    [resolve_route] 와 마찬가지로 폴리라인을 함께 받는다. **대부분의 사용자는
    경로를 직접 고르지 않으므로** 이쪽이 실제로 더 자주 쓰인다. 여기서 빠뜨리면
    경로를 고른 소수에게만 지도와 진행률이 보인다.
    """
    walk = _single_route_candidate(
        WALK_URL, "walk", "도보", start_lat, start_lng, end_lat, end_lng,
        with_path=True,
    )

    if walk and (walk.get("distance_m") or 0) <= WALK_ONLY_METERS:
        return walk, False

    transit, transit_degraded = _transit_candidates(
        start_lat, start_lng, end_lat, end_lng, with_path=True
    )

    pool = list(transit)
    if walk:
        pool.append(walk)

    if not pool:
        return None, True

    # 순위는 전처럼 분만 본다(같으면 먼저 담긴 대중교통).
    return recommended_candidate(pool, rank=lambda c: c["minutes"]), False
