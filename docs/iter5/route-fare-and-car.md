# 요금을 보는 경로 추천 · 자동차 경로 (iter5, 서버)

<!-- Partly AI-generated (Claude) -->

일정표 P16(요금을 보는 경로 추천, 12/2)과 P29 의 자동차 부분(US-9 · BE-8 자동차 여러 경로, 12/5)이다.
앱 코드는 바꾸지 않았다. API 는 **필드만 더했고** 기존 필드의 뜻은 그대로다. 마이그레이션 없음.

구현: `backend/apps/routing/clients.py` · `RouteCandidateView`(`apps/events/views.py`) ·
`apps/events/route_preference.py`. 테스트 `apps/routing/tests/test_transit_fare.py`,
`apps/events/tests/test_route_preference.py`.

## 1. 요금을 보는 대중교통 순서 (P16)

### 왜

UAT 2차(2026-11-23): "요금도 봐야 한다 — 서울대입구에서 220동 가는데 3500 버스를 추천했다". 후보는
가장 빠른 순이고 기본 선택도 가장 빠른 후보라, 몇 분 빠른 비싼 버스가 첫 카드이자 기본 선택이 됐다.

### 규칙

가장 빠른 대중교통 F 보다 **5분 안으로 더 걸리고 500원 이상 싼** 대중교통이 있으면, 그중 가장 빠른 것
(같으면 더 싼 것) L 을 대중교통 목록 맨 앞에 두고 기본 선택으로 한다. F 는 빼지 않고 바로 뒤에 둔다.

| 상수(`clients.py`) | 값 | 근거 |
| --- | --- | --- |
| `TRANSIT_FARE_LEAD_MAX_EXTRA_SECONDS` | 300 (5분) | "몇 분" 빠른 경우만. 시간은 반올림 전 초로 잰다 |
| `TRANSIT_FARE_LEAD_MIN_SAVING_WON` | 500 | 일반 버스 요금의 3분의 1. 지하철·버스, 마을·지선, 거리 추가요금 차이(50~300원)는 넘지 않고 광역·좌석·심야버스와의 차이(1,000원 이상)는 넘는다 |

- 경계값은 포함한다(정확히 5분 · 정확히 500원이면 앞세운다).
- 요금을 모르는 경로(`fare: null`)는 비교하지 않는다. F 의 요금을 모르면 규칙을 쓰지 않는다.
- 대중교통끼리만 본다. 자동차(택시 예상액) · 도보 · 자전거의 순서는 그대로다.
- 기존 후보 고르기(느린 경로 기준, 7칸)는 그대로다. L 은 F 다음으로 먼저 담겨 칸이 모자라도 빠지지 않는다.
- 카카오 호출은 늘지 않는다(같은 응답의 요금을 본다).

예(테스트의 UAT 모양, 요금은 대표값): 3500 15분 2,800원 · 5511 18분 1,500원 · 2호선→5513 19분 1,550원 ·
관악02 21분 1,200원 → 대중교통 순서 `5511, 3500, 2호선→5513, 관악02`. 관악02 는 가장 싸지만 6분 더
걸려 앞세우지 않는다("최소 비용" 배지는 그대로 관악02).

### 기본 선택이 어떻게 바뀌나

| 어디 | 전 | 후 |
| --- | --- | --- |
| 경로 후보 `fastest_key` | 전체 최단 | **그대로** 전체 최단(3500) |
| 경로 후보 `recommended_key` (새) | — | 기록이 없을 때의 기본. 보통 `fastest_key` 와 같고, 가장 빠른 것이 대중교통 F 이고 L 이 있으면 L. L 보다 빠르거나 같은 도보·자전거가 있으면 그것(더 빠르고 더 싸다) |
| `preferred_key` 같은 경로(`same_route`) | 지난번에 탄 경로 | **그대로**. 지난번에 3500 을 탔으면 3500 이다(BE-PREF 가 이긴다) |
| `preferred_key` 수단만 정해질 때(`same_mode_fallback`, `recent_mode`) | 그 수단의 가장 빠른 후보 | 대중교통이면 L |
| 경로를 고르지 않은 일정의 알람 경로(`best_route`) | 도보·대중교통 중 가장 빠른 것 | 같은 규칙으로 L. L 이 느리므로 **알람은 늦어지지 않고 최대 5분 이르다** |
| 고른 경로의 재계산(`resolve_route`) · `routes/live` | 고른 경로 | **그대로**. 고른 경로가 L 이면 F 가 "더 빠른 대안"(`alternative`)으로 붙는 것도 전과 같다 |

규칙 한 곳: `clients.recommended_candidate`(세 곳이 같이 쓴다).

### 응답에 더한 것

```json
{
  "fastest_key": "transit:3500",
  "recommended_key": "transit:5511",
  "transit": [
    {
      "key": "transit:5511",
      "badges": ["1,300원 절약", "최소 환승", "최소 도보"],
      "reason": "1,300원 절약",
      "fare_saving": {"compared_key": "transit:3500", "won": 1300, "extra_minutes": 3},
      "...": "기존 필드 그대로"
    },
    {"key": "transit:3500", "badges": ["최단 시간", "..."], "...": "..."}
  ]
}
```

- `recommended_key`: string | null. 후보가 없으면 null(`fastest_key` 와 같다).
- `fare_saving`: L 에만 있다. `compared_key` 는 비교한 가장 빠른 경로, `won` 은 요금 차이, `extra_minutes` 는
  화면의 분 차이(0 이상)다. 다른 후보에는 키가 없다.
- 배지 "N원 절약"은 L 의 첫 배지이자 `reason` 이다. 최대 3개 · "지하철만 이용" 규칙은 전과 같다.

### 앱 개발자에게

앱을 고치지 않아도 보이는 것:

1. 대중교통 탭의 첫 카드가 L 이고 "1,300원 절약" 배지가 붙는다(앱은 배지 문구를 그대로 그린다). 탭을 바꿀
   때 첫 후보를 고르는 동작(`RouteChoiceScreen` `inTab.firstOrNull()`)도 L 을 고른다.
2. 대중교통을 자주 쓰는 사용자(`recent_mode`)는 `preferred_key` 가 L 이라 바로 L 이 골라진다.
3. 경로를 고르지 않고 만든 일정은 알람 화면 경로가 L 이다.

앱이 한 줄 고치면 되는 것: 기록이 없는 사용자의 기본 선택. 지금 `EventRepository.toChoice` 는
`preferred ?: fastestKey ?: fallback` 이라 대중교통이 전체 최단이면 F 가 골라진다.

```kotlin
// RouteCandidateResponse
@SerializedName("recommended_key") val recommendedKey: String? = null,

// toChoice — 구버전 서버는 null 이라 지금처럼 fastestKey 로 간다
selectedKey = preferred
    ?: recommendedKey?.takeIf { key -> options.any { it.key == key } }
    ?: fastestKey?.takeIf { key -> options.any { it.key == key } }
    ?: fallback?.key,
```

`fare_saving` 은 선택이다. "3분 더 걸리지만 1,300원 저렴" 같은 문장을 만들고 싶을 때 쓴다.
