# 알파 테스트 피드백 · 서버 (iter5)

<!-- Partly AI-generated (Claude) -->

2026-12-01. 대상은 알파 테스트용으로 배포한 APK(0.18.0, 서버 `38b3a69`)에 대한 팀 피드백이다. 그중 서버가 할 일만 다룬다.
잠금 화면 권한, 알람 수정 창 버튼, 알람 화면의 큰 시각, 캘린더 체크 표시, 화면 폭, "왜 오전 XX인가요?" 박스는 앱만 고친다.

## 요약 · 배포

| 절 | 피드백 | 서버 변경 | 커밋 |
| --- | --- | --- | --- |
| 1 | 대중교통 항목 최대한 많이 | 상한 없음, 대표 7개 밖과 느린 경로는 `extra: true` | `c14302c`, `de27c0d`, `0678ddd` |
| 2 | 지금 나가도 늦으면 다시 알람 | `alarm_plan.last_depart_at`, 알람 기록 `late_fired` | `ca227c2` |
| 3 | 반복 일정 알람 시각 이 일정만 / 이후 모두 | `PUT/DELETE …/alarm/time` 의 `scope` | `8d52891` |
| 4 | 루틴 요일 체크 | 루틴 블록 `weekdays` | `f0b3203` |

- 서버 버전은 `0.23.0`이다(`APP_VERSION`).
  - [team-setup.md](../team-setup.md) 배포 1번("서버와 앱 버전을 같은 커밋에서")과 다르게 앱 `versionName`은 올리지 않았다. 이번에는 앱 코드가 바뀌지 않았기 때문이다. 앱은 앱 쪽 변경과 함께 올린다.
  - 그 전부터 서버 0.22.0, 앱 0.18.0으로 이미 어긋나 있었다. 버전을 서로 비교하는 도구는 없다. 앱은 서버가 앱보다 낮을 때만 알린다(`ServerVersion.isServerBehind`).
- **앱이 `scope`를 쓰기 전에 서버가 `0.23.0` 이상인지 본다**(`ServerVersion.isAtLeast("0.23.0")`). 0.22.0 서버는 모르는 `scope`를 버리고 그 회차만 바꾸면서도 200을 준다. 그러면 사용자는 모든 알람을 바꿨다고 믿게 된다.
- **0.18.0 앱과 그대로 맞는다.** 모두 필드와 선택 값을 더한 것이다. 기존 필드의 뜻과 기존 요청의 결과는 그대로다.
  - 대중교통 중 `extra: false`인 후보는 7개 상한 때의 목록과 같다. 순서, 배지, `fastest_key`, `recommended_key`도 같다.
  - `scope` 없는 요청은 그 회차만이다.
  - `weekdays`는 기본이 매일이다.
- 서버를 먼저 배포한다. 마이그레이션 넷은 모두 null 허용 또는 DB 기본값이 있어, 배포 중 구버전 코드가 같이 돌아도 쓰기가 깨지지 않는다(`scripts/check_db_defaults.py`).

  | 마이그레이션 | 내용 |
  | --- | --- |
  | `planning.0016` | `last_depart_at`, null |
  | `observations.0009` | 알람 기록 종류 선택지, DB 변경 없음 |
  | `events.0019` | 반복 규칙의 간격(분)과 적용 시작 날짜, null |
  | `routines.0002` | `weekdays`, DB 기본값 `[0..6]` |
- 배포 뒤 `/api/health`의 `version`이 `0.23.0`인지 본다.
- 새 칸의 모양은 `apps/common/tests/test_app_contract.py`의 `test_0_23_*`가 지킨다.

## 1. 대중교통 후보 상한 없애기

피드백: "백, 프론트에서 대중교통 항목 최대한 많이 보여주기 → 가져올 수 있는 거 다".

**전.** 카카오 대중교통 길찾기는 한 번 부르면 경로를 여러 개(실측 최대 15개 안팎) 준다. 서버는 그 경로를 두 단계로 합친다.

- 같은 노선 조합은 가장 빠른 것 하나만 남긴다.
- 버스 번호만 다른 경로는 한 카드로 묶는다.

합친 뒤 7개(`CANDIDATE_LIMITS["transit"]`)만 내렸다. 가장 빠른 경로보다 1.5배 이상 걸리거나 20분 이상 더 걸리는 경로는 환승 최소 대표가 아니면 빼 버렸다.

**후.**

- 상한이 없다(`CANDIDATE_LIMITS["transit"] = None`). 합친 경로를 모두 내린다. 카카오를 더 부르지는 않는다. 한 번 부른 응답에 있는 것까지가 "가져올 수 있는 거"다.
- 고르는 순서는 7개일 때와 같다. 기준별 대표 → 첫 차가 새로운 경로 → 새 노선이 많은 경로 순이고, 7개에서 멈추지 않고 끝까지 간다.
- 새 필드 **`extra`**(모든 후보)가 `true`인 대중교통은 둘이다. 나머지는 모두 `false`다.
  - 대표 7개(`TRANSIT_MAIN_COUNT`) 밖의 후보
  - 7개 상한 때 버리던 너무 느린 경로. 느린 경로는 앞의 후보가 7개보다 적어 앞 칸에 와도 `extra`다(`de27c0d`).
- 그래서 **`extra: false`인 대중교통은 7개 상한 때의 목록과 같다.**
- 비교 배지(최단 시간·최소 비용·최소 환승·최소 도보)의 최솟값은 앞 7개로만 잰다. `extra` 후보는 그 값과 같을 때만 같은 배지를 받는다(`0678ddd`).
  - 그래서 드물게 `extra` 중에 더 싼 경로가 있어도 "최소 비용"은 앞 카드에 붙는다. 가장 빠른 경로가 기차처럼 버스·지하철이 아니고, 요금 규칙 경로가 있어 대표가 8개일 때다.
  - 0.18.0 화면을 그대로 두려고 이렇게 했다. `extra`를 그리는 앱에서는 이 경우 앞 카드의 "최소 비용"이 전체 최저가가 아니다.
- 기본 선택과 가장 빠른 후보(`recommended_key`·`fastest_key`, 같은 수단 대체 `same_mode_fallback`)는 `extra`를 빼고 고른다. 분은 반올림이라 같은 분에 환승이 적은 `extra` 경로가 이길 수 있었다(`0678ddd`). 알람 경로(`best_route`)는 분만 보므로 원래 영향이 없었다.
- 확인 방법:
  - 테스트: `test_seven_cap_order_is_a_prefix_of_the_uncapped_order`, `test_slow_routes_stay_extra_when_there_are_fewer_than_seven`, `test_extra_route_never_becomes_the_default`, `test_fastest_and_recommended_skip_extra_routes`
  - 경로 후보 응답을 `38b3a69` 코드와 무작위 입력으로 비교했다. 일반 입력 3000개와, 분 동률·기차 구간이 많은 입력 6000개다. 대중교통 순서·배지와 추천(`recommended_candidate`)이 모두 같았다. 같은 비교에서 `0678ddd` 전 코드는 추천이 14번 달랐다.
  - **응답 순서:** 경로 후보 응답은 전처럼 분 순으로 정렬하되, `extra`는 대표 뒤에 따로 분 순으로 둔다(앱이 그대로 그리면 7번째 뒤에서 빠른 `extra`가 느린 대표보다 아래에 온다). 섞어 정렬하면 0.18.0 앱(서버 순서대로 7개에서 자른다, `RouteMode.TRANSIT`)이 대표 7개 대신 가장 빠른 7개를 보여 준다. 그러면 환승 최소·지하철만 경로가 빠진다(리뷰에서 찾음, `test_candidates_response_keeps_the_seven_representatives_ahead`). 이렇게 두면 0.18.0 앱의 화면은 바뀌지 않는다.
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
- 기기 알람 하나를 `last_depart_at`에 건다. null이면 걸지 않는다. `last_depart_at`이 울릴 알람(`effective_alarm_at`)보다 늦지 않으면 걸지 않는다.
  - 예: 9:00 반복 일정을 8:30으로 굳혔는데 한 회차의 장소가 멀어 이동이 40분이면 `last_depart_at`이 8:20이다. 그러면 기상 알람보다 먼저 "늦어요"가 울린다.
- 울릴 때 아직 출발 기록이 없으면 "지금 나가도 늦어요"를 울린다. 출발·도착·"안 감"이면 치운다.
- `/api/routes/live`의 `late_minutes`로 거르지 않는다. 분을 올려 잡았기 때문에 이 시각에 나가면 도착은 시작 시각이거나 그 전이라 `late_minutes`가 0이다. 그러면 상황이 나빠졌을 때만 울리게 된다.

**남는 것.** `PlanRevision`에는 이 값을 남기지 않는다. 이력의 `travel_minutes`는 τ 몫이라 지난 늦음 알람 시각을 나중에 다시 만들 수 없다. 늦음 알람 평가가 필요해지면 이력에 칸을 더한다.

테스트:
- `apps/planning/tests/test_services.py` `TestLastDepartAt`
- `apps/planning/tests/test_gps_prep.py` `test_late_alarm_is_not_a_wake_up`
- `apps/observations/tests/test_alarm_logs.py` `test_late_alarm_has_its_own_kind`

## 3. 반복 일정의 알람 시각: 이 일정만 / 이후 일정 모두

피드백: "알람 시각 바꿨을 때도 반복 일정이면 현재만 바꿀지 모든 알람 다 바꿀지 선택하도록".

빠르게 고르기 세 칸(τ)은 이미 일정 수정 `PATCH /api/events/{id}`의 `scope: following`으로 고를 수 있었다. 직접 정한 시각(`PUT /api/events/{id}/alarm/time`)은 그 회차에만 걸렸다. 이제 같은 `scope`를 받는다.

| 요청 | 범위 |
| --- | --- |
| `PUT …/alarm/time` `{"alarm_at", "scope": "following"}` | 이 회차와 이후 회차 모두 |
| `DELETE …/alarm/time?scope=following` | 이 회차와 이후 회차를 추천 시각으로 |
| `scope` 없음 · `"this"` | 전과 같이 그 회차만 |
| 그 밖의 값 | 400 `scope` |

**규칙.**
- 이후 회차는 **같은 간격(일정 시작 몇 분 전)** 이다. 9:00 수업에 7:30으로 정하면 간격은 90분이다. "이 일정만" 10:00으로 옮겨 둔 회차는 8:30이다. 회차가 원래 시각이면 모두 7:30이다.
- 대상은 이 회차가 보이던 날 이후에 시작하는 회차다. 묶음 전체(나눈 규칙 포함, `_family_ids`)에서 고른다.
- 앞으로 펼칠 회차에도 건다. 규칙에 간격과 시작 날짜를 남긴다(`EventRecurrence.alarm_lead_minutes`·`alarm_lead_from`, 마이그레이션 `events.0019`). 재계산 뒤 단계(`alarm_control.after_compute`)가 다음 셋일 때만 건다.
  1. 회차의 계획을 처음 만들었다. 창(7일)에 새로 들어왔거나, 창 밖으로 옮겨 계획을 지웠다.
  2. 계산하지 못하던 계획(`route_failed` 등)이 처음 계산됐다. 그사이 이 회차에 따로 정한 시각이 있으면 그것을 둔다.
  3. 회차의 시작이 바뀌었다. 시작이 바뀌면 직접 정한 시각은 버려지므로(iter4), 새 시작에서 같은 간격으로 다시 건다.

  경로 갱신·밤 학습 같은 다른 재계산은 다시 걸지 않는다. 사용자가 "이 일정만" 되돌렸을 수 있기 때문이다.
- 각 회차는 "이 일정만"으로 직접 정한 것과 같은 상태다. 직접 정한 시각, 그 시각의 정시 확률이 들어가고 확인한 것으로 둔다. 다만 **추천 시각과 같은 분이어도 직접 정한 시각으로 굳힌다.** 회차마다 추천 시각이 다르기 때문이다. "이 일정만"은 전처럼 추천 시각으로 둔다.
- 이미 지난 시각인 회차는 건너뛴다. 계산하지 못한 회차(`route_failed` 등)는 처음 계산될 때 건다(위 2).
- PUT에서 이 회차를 계산하지 못했으면 409 `alarm_unavailable`이다. 아무것도 바꾸지 않는다.
- 간격은 잠근 뒤 회차의 시작으로 한 번 더 검사한다(5분~24시간). 그사이 다른 요청이 시작을 옮겼으면 400 `alarm_at`이다.
- `DELETE …?scope=following`은 세 가지를 한다.
  - 규칙의 간격을 지운다.
  - 이 회차를 "이 일정만" 되돌리기처럼 되돌린다(빠르게 고르기 τ까지). 이 회차를 계산하지 못했으면 409 대신 직접 정한 시각과 기다리는 제안·거절 기록을 지운다(`clear_user_choice`).
  - 이후 회차 중 직접 정한 시각이 있는 회차를 추천 시각으로 되돌린다. 이후 회차의 τ는 그대로다.
- 잠그는 순서는 규칙 → 회차 → 이 회차의 계획 → 뒤 회차의 계획이다. 밤 재계산이 시작 순으로 계획을 잠그는 것과 맞춘다.
- "이 일정만"으로 한 회차를 고치거나 되돌려도 규칙의 간격은 남는다.
- 일정을 "이후 일정 모두"로 고치면(`PATCH` `scope: following`) 이후 회차의 직접 정한 알람을 지운다(iter4 A2-7). 규칙의 간격도 함께 지운다.
- 반복이 아닌 일정에 `following`을 보내면 `this`와 같다.
- 응답은 전처럼 이 회차의 일정 객체다.

**앱(김진호).**
- `scope`는 서버 0.23.0부터 받는다. 일정 수정 범위의 `RecurrenceScope.SINCE_SERVER`(0.21.0)를 그대로 쓰면 0.22.0 서버에 보내게 되므로, 따로 0.23.0을 확인한다(요약 참고).
- 알람 시각 시트에서 반복 회차면 일정 수정과 같은 "이 일정만 / 이후 일정 모두" 선택을 띄우고 `scope`를 보낸다.
- 되돌리기도 같다.
- 이후 회차의 바뀐 시각은 목록(`GET /api/events`)의 각 회차 `alarm_plan.user_alarm_at`으로 온다. 기기 알람은 지금처럼 `effective_alarm_at`으로 건다.

테스트: `apps/events/tests/test_recurrence_alarm_time.py`.

## 4. 루틴 블록의 요일

피드백(부수): "아침 루틴 적을 때 무슨 요일에 할지를 체크하면 자동으로 계산되니깐 좀 더 편리할 듯".

루틴 블록에 **`weekdays`** 를 더했다(`RoutineBlock.weekdays`, 마이그레이션 `routines.0002`). 값은 하는 요일의 숫자 목록이다(월=0 … 일=6, 반복 일정 `repeat_weekdays`와 같은 번호).

| 값 | 뜻 |
| --- | --- |
| 기본 `[0,1,2,3,4,5,6]` | 매일. 이 칸 전에 만든 블록과 구버전 앱이 만든 블록도 이 값이라 전과 같다 |
| `[0,1,2,3,4]` | 평일 일정에서만 기본으로 포함 |
| `[]` | 어느 요일에도 기본으로 넣지 않음 |

- 일정에 이 블록이 들어가는지는 다음 순서로 정한다(`RoutineBlock.included_on`). 알람 계산(`_selected_blocks`)과 일정별 블록 화면(`GET /api/events/{id}/blocks`의 `checked`)이 같은 규칙을 쓴다.
  1. 일정마다 직접 바꾼 체크(`EventBlockSelection`, `explicit: true`)가 있으면 그것을 따른다.
  2. 없으면 **기본 포함(`included_by_default`)이고 그 일정의 요일이 `weekdays`에 있을 때** 넣는다.
- 요일은 일정 시작을 현지 시각으로 바꾼 날의 요일이다. 반복 회차는 **회차를 놓는 규칙의 시간대**(`EventRecurrence.timezone`)를 쓴다. "월 08:00" 반복은 프로필 시간대를 바꿔도 월요일 회차다. 그 밖의 일정은 **프로필 시간대**를 쓴다.
- 저장은 겹친 값을 하나로 줄이고 요일 순으로 한다.
- 0~6 밖의 수, 숫자가 아닌 값, 참·거짓, 목록이 아닌 값은 400 `weekdays`다.
- 블록을 고치면(요일 포함) 전처럼 앞으로의 알람을 경로 조회 없이 다시 계산한다(`refresh_upcoming`, ROUTINE).

**한계(후속).** GPS 출발 기준 준비 표본(`prep_observations`)은 요일과 관계없이 모든 아침을 한데 모은다. 그런데 그 표본이 블록 추정보다 앞선다. 그래서 GPS 기록이 쌓인 사용자는 요일별 차이가 줄어든다. 리뷰에서 잰 값은 다음과 같다.

| 조건 | 주말 준비 시간 |
| --- | --- |
| 평일 블록 40분, 주말 블록 55분, GPS 기록 없음 | 55분 |
| 같은 블록, 40분 안팎인 GPS 아침 10번 | 43.5분 |

일정마다 직접 체크한 블록도 원래 같은 문제가 있었다. 고치려면 GPS 표본을 그날 고른 블록 합과의 차이로 보정하는 식으로 학습을 바꿔야 한다. 이번 범위 밖이다.

**앱(김진호).**
- 루틴 편집 화면에 요일 체크를 두고 `PATCH /api/routines/blocks/{id}` `{"weekdays": [...]}`로 보낸다.
- 일정 없이 블록 합을 보이는 곳(루틴 편집의 "더하면 N분", `RoutineRepository`의 `checked ?: includedByDefault`)은 요일을 모른다. 요일별 합을 보이려면 같은 규칙(기본 포함 + 그 요일)으로 센다.

테스트: `apps/routines/tests/test_api.py` `TestBlockWeekdays`.
