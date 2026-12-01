# 알파 테스트 피드백 · 서버 (iter5)

<!-- Partly AI-generated (Claude) -->

2026-12-01. 대상은 알파 테스트용으로 배포한 APK(0.18.0, 서버 `38b3a69`)에 대한 팀 피드백이다. 그중 서버가 할 일만 다룬다.
잠금 화면 권한, 알람 수정 창 버튼, 알람 화면의 큰 시각, 캘린더 체크 표시, 화면 폭, "왜 오전 XX인가요?" 박스는 앱만 고친다.

## 1. 대중교통 후보 상한 없애기

피드백: "백, 프론트에서 대중교통 항목 최대한 많이 보여주기 → 가져올 수 있는 거 다".

**전.** 카카오 대중교통 길찾기는 한 번 부르면 경로를 여러 개(실측 최대 15개 안팎) 준다. 서버는 그 경로를 두 단계로 합친다.

- 같은 노선 조합은 가장 빠른 것 하나만 남긴다.
- 버스 번호만 다른 경로는 한 카드로 묶는다.

합친 뒤 7개(`CANDIDATE_LIMITS["transit"]`)만 내렸다. 가장 빠른 경로보다 1.5배 이상 걸리거나 20분 이상 더 걸리는 경로는 환승 최소 대표가 아니면 빼 버렸다.

**후.**

- 상한이 없다(`CANDIDATE_LIMITS["transit"] = None`). 합친 경로를 모두 내린다. 카카오를 더 부르지는 않는다. 한 번 부른 응답에 있는 것까지가 "가져올 수 있는 거"다.
- 고르는 순서는 7개일 때와 같다. 기준별 대표 → 첫 차가 새로운 경로 → 새 노선이 많은 경로 순이고, 7개에서 멈추지 않고 끝까지 간다. 그래서 **앞 7개는 전과 같다**(`test_seven_cap_order_is_a_prefix_of_the_uncapped_order`).
- 새 필드 **`extra`**(모든 후보): 대표 7개(`TRANSIT_MAIN_COUNT`) 밖의 대중교통이면 `true`, 나머지는 `false`다.
  - **응답 순서:** 경로 후보 응답은 전처럼 분 순으로 정렬하되, `extra`는 대표 뒤에 따로 분 순으로 둔다. 섞어 정렬하면 0.18.0 앱(서버 순서대로 7개에서 자른다, `RouteMode.TRANSIT`)이 대표 7개 대신 가장 빠른 7개를 보여 준다. 그러면 환승 최소·지하철만 경로가 빠진다(리뷰에서 찾음, `test_candidates_response_keeps_the_seven_representatives_ahead`). 이렇게 두면 0.18.0 앱의 화면은 바뀌지 않는다.
  - **지난번 경로:** 지난번에 탄 경로(`preferred_key`, `same_route`)로 `extra` 카드를 고르지 않는다. 0.18.0 앱은 그 카드를 그리지 않아 이 값을 버리고, 다른 수단일 수도 있는 `recommended_key`로 간다. 그래서 전처럼 같은 수단의 가장 빠른 후보(`same_mode_fallback`)를 준다.
  - **실시간 도착:** `extra`에는 실시간 도착 정보를 붙이지 않는다. 외부 조회는 전체 마감 없이 호출마다 4초라, 묶음이 늘면 제공처가 느릴 때 응답이 그만큼 길어진다. 그래서 조회량은 대표 7개분 그대로다.
- 느린 경로는 버리지 않고 **맨 뒤에 빠른 순으로** 둔다. 비교 배지(최단 시간·최소 비용·최소 환승·최소 도보)는 주지 않는다. 10-31에 64분 심야버스가 50초 덜 걷는다는 이유로 "최소 도보"를 가져갔던 문제를 막기 위해서다. "지하철만 이용"은 비교가 아니라 그 경로의 성질이라 느린 경로에도 붙는다.
- 다음 둘은 그대로다. 모두 분 순위를 쓰기 때문이다.
  - 기본 선택(`recommended_key`, `best_route`)
  - 요금 규칙(P16)
- `GET /api/routes/candidates`의 `transit` 묶음과 `results`도 상한 없이 내린다. 자동차 4개, 도보 1개, 자전거 1개 상한은 그대로다.

**늘어나는 것.** 응답 크기다. 후보마다 미리보기 경로 좌표가 붙는다. 카카오 호출과 실시간 조회는 그대로다.

**앱(김진호).**

- `RouteMode.TRANSIT`의 `candidateLimit` 7을 없애야 8번째부터 보인다. 목록은 이미 세로 스크롤이다.
- `extra` 카드는 "더 보기" 아래에 두는 것도 방법이다.
- `extra` 카드에는 실시간 도착(`arrivals`)이 없다. 비교 배지가 없는 카드(맨 뒤 느린 경로)도 그려져야 한다.

테스트:
- `apps/routing/tests/test_transit_variety.py`
- `apps/routing/tests/test_transit_fare.py`
- `apps/routing/tests/test_transit_display.py`
- `apps/routing/tests/test_candidate_contract.py`
- `apps/events/tests/test_route_preference.py`

## 2. 마지막 출발 시각 (`last_depart_at`)

피드백: "버퍼 빼고 이동시간만 고려했을 때 지금 출발해도 늦으면 다시 알람 울리도록 하기".

알람 계획(`alarm_plan`)에 **`last_depart_at`** 을 더했다. 계산은 일정 시작 − 이동 예상(분, 올림)이다.
- 이동 예상은 이동 분포의 평균이다. 카카오 원값에 경로·시간대·걷는 속도 보정을 곱한 값이다.
- `/api/routes/live`의 "지금 출발하면 언제 닿나"와 같은 기준이다.
- 버퍼도 τ 분위수도 빼지 않는다.
- 이때까지 출발하지 않았으면 지금 나가도 늦는다.

`depart_by`(계획한 출발 시각)는 버퍼와 τ 분위수까지 빼서 `last_depart_at`보다 이르다. 예를 들어 9:00 일정, 이동 20분, 버퍼 5분이면 다음과 같다.

| 필드 | 값 |
| --- | --- |
| `depart_by` | 8:35 |
| `last_depart_at` | 8:40 |

- 모든 계산 경로(`alarm_fields`)가 채운다.
- 계산하지 못한 계획(`no_home`·`no_place`·`route_failed`)은 null이다.
- 임박한 일정은 앱이 15분마다 경로를 다시 계산하므로(`RouteRefreshWorker`) 그때마다 새 이동 예상으로 바뀐다.
- 마이그레이션은 `planning.0016_alarmplan_last_depart_at`(null 허용 칸 하나, 배포 중 구버전이 같이 돌아도 안전)이다. 배포 전에 만든 계획은 다음 재계산까지 null이다. 밤 학습 재계산(`refresh_upcoming`)이 채우고, 결정값이 그대로면 이력(`PlanRevision`)은 늘지 않는다.

**알람 기록 종류 `late_fired`.** 이 알람이 울린 것은 알람 기록(`POST /api/alarm-logs/batch`)에 `kind: "late_fired"`로 올린다(`AlarmLog.Kind.LATE_FIRED`, 마이그레이션 `observations.0009`). **`fired`·`dismissed`로 올리면 안 된다.** 이유는 셋이다.
- 준비 학습(`prep_observations`)은 출발 전 마지막 `dismissed`를 일어난 시각으로 본다. 7:30에 일어나 8:41에 늦음 알람을 끄고 8:50에 나가면 준비가 80분이 아니라 9분으로 잡힌다. 그 표본은 걸러지거나 알람을 늦춘다.
- 리포트의 기상 통계는 `fired`를 기상 울림으로 센다.
- 베타 집계(`APP_KINDS`)도 이 종류를 세지 않는다.

이 알람의 끄기·미루기는 올리지 않는다. 일별 집계(`telemetry_daily`)는 `alarm_late_fired`로 센다.

**앱(김진호).**
- 기기 알람 하나를 `last_depart_at`에 건다. null이면 걸지 않는다.
- 울릴 때 아직 출발 기록이 없으면 "지금 나가도 늦어요"를 울린다. 출발·도착·"안 감"이면 치운다.
- `/api/routes/live`의 `late_minutes`로 거르지 않는다. 분을 올려 잡았기 때문에 이 시각에 나가면 도착은 시작 시각이거나 그 전이라 `late_minutes`가 0이다. 그러면 상황이 나빠졌을 때만 울리게 된다.

**남는 것.** `PlanRevision`에는 이 값을 남기지 않는다. 이력의 `travel_minutes`는 τ 몫이라 지난 늦음 알람 시각을 나중에 다시 만들 수 없다. 늦음 알람 평가가 필요해지면 이력에 칸을 더한다.

테스트:
- `apps/planning/tests/test_services.py` `TestLastDepartAt`
- `apps/planning/tests/test_gps_prep.py` `test_late_alarm_is_not_a_wake_up`
- `apps/observations/tests/test_alarm_logs.py` `test_late_alarm_has_its_own_kind`
