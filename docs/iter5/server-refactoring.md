# 서버 리팩터링: 준비 시간 추정 · 알람 계산 순서 · 대안 경로 (P40)

Partly AI-generated (Claude). 브랜치 `i5/refactor`. 동작은 바꾸지 않았다. 세 군데에 팀 계획의 패턴을
하나씩 적용했다.

| 패턴 | 어디 | 무엇 |
| --- | --- | --- |
| Strategy | `apps/planning/estimators.py` | 준비 시간 출처 다섯 가지 |
| Chain of Responsibility | `apps/planning/alarm_chain.py` | 일정 → 알람 계획 계산 순서 |
| Factory | `apps/routing/alternatives.py` | "지금 더 빠른 대안" 의 여러 모양 |

## 확인한 것

- `pytest` 전체: 바꾸기 전 2756 passed, 바꾼 뒤 2756 passed. 테스트의 기댓값은 하나도 고치지 않았다.
- 알람 기준선 평가(`manage.py eval_alarm_baseline`)를 v1 세트와 v2 세트
  (`--fixture apps/prediction/eval/baseline_mornings_v2.json`)로 돌린 출력이 바꾸기 전과 바이트까지 같다.
- `makemigrations --check`: No changes. 모델은 건드리지 않았다.

## 1. 준비 시간 추정 → Strategy

### 왜

`estimate_prep` 이 사전값 함수(`_estimate_prep_prior`)를 두 번 부르고(블록 기록을 섞은 값, 섞지 않은 값),
그 안에서 블록 유무 · 온보딩 유무를 `if` 로 갈랐다. "어떤 출처를 얼마나 믿나" 가 함수 세 개에 흩어져
있어 순서를 한눈에 볼 수 없었다.

### 어떻게

출처 하나가 클래스 하나다. 모두 `estimate(inputs)` 하나만 가지며, 재료가 없으면 None 을 돌려 다음
출처로 넘긴다. 믿는 순서는 튜플 순서다.

```
PREP_SOURCES = (GpsPrepSource, BlockRecordSource, DeclaredRangeSource, OnboardingSource, FixedDefaultSource)
```

| 출처 | 답하는 조건 | `source` |
| --- | --- | --- |
| `GpsPrepSource` | 거른 GPS 표본이 1개 이상. 나머지 출처로 만든 사전값을 실측 쪽으로 끌어당긴다(k=3) | `observed` |
| `BlockRecordSource` | 고른 블록 중 하나라도 블록 기록이 있다 | `observed` |
| `DeclaredRangeSource` | 고른 블록이 있다 | `declared_range` · `declared_point` |
| `OnboardingSource` | 온보딩 준비 시간이 있다(블록이 없을 때만 닿는다) | `onboarding` |
| `FixedDefaultSource` | 늘 | `fixed` |

`PrepInputs` 는 한 번의 추정 재료다. 고른 블록 · 블록 조합 · 사전값(`prior`) · 정한 값(`declared`,
GPS 아침을 거르는 기준)을 한 번만 만들고 기억한다. 그래서 블록 기록이 있는 일정에서 블록 목록을
두 번 읽던 것이 한 번으로 줄었다(쿼리 수만 줄고 결과는 같다).

`estimate_prep(event, profile, fallback_minutes, observations=None, gps_samples=None, *, blocks=None)`
의 모양과 반환값은 그대로다.

## 2. 알람 계산 순서 → Chain of Responsibility

### 왜

`compute_and_store` 한 함수 안에서 목적지 → 출발지 → 거리 → 경로 조회 → 분포 → 시각 → 경로 칸 →
저장을 차례로 하고, 중간 네 곳에서 상태를 정해 일찍 돌아갔다. 단계를 더하거나 순서를 확인하려면
110줄을 읽어야 했다.

### 어떻게

단계 하나가 클래스 하나이고 `handle(ctx)` 하나만 가진다. 맥락(`PlanContext`)에 값을 채우고 None 을
돌려 넘기거나, 계획을 돌려 멈춘다. `services.compute_and_store` 는 `alarm_chain.run(COMPUTE_CHAIN, …)`
을 부를 뿐이다.

| 순서 | 단계 | 멈출 때 |
| --- | --- | --- |
| 1 | `ResolveDestination` | `no_home`(집 목적지) · `no_place` |
| 2 | `ResolveOrigin` | `no_home` |
| 3 | `CheckDistance` | `route_failed` |
| 4 | `LookupRoute` | 다시 계산이면 직전 계획 유지, 아니면 `route_failed` |
| 5 | `ChooseBuffer` | — |
| 6 | `EstimateComponents` | — |
| 7 | `AlarmTime`(τ 분위수 · 확률) | — |
| 8 | `RouteFields`(경로선 · 요약 · 대안) | — |
| 9 | `StorePlan` | 늘 멈춘다 |

멈추는 단계도 저장은 `services._upsert` 로 한다. 계산 불가 상태여도 이력이 남고, 직접 정한 시각 ·
확인 · "바꿀까요" 제안(`alarm_control.after_compute`)이 전과 똑같이 돈다.

### 하지 않은 것

- `alarm_control.Control.after_compute`(직접 정한 시각 · 제안 · 마감 처리의 1~6 단계)는 그대로 두었다.
  1과 2가 `if/elif` 로 서로를 건너뛰고, 3에서 일찍 끝나고, 4와 5가 갈린 뒤 6이 늘 돈다. "넘기거나
  멈추거나" 사슬로 옮기면 건너뛰기 표시가 단계 사이에 새로 생겨 오히려 읽기 어렵다. 이미 DB 를 만지지
  않는 상태 전이 하나이고 테스트가 촘촘하다. 사슬에서는 마지막 단계(`StorePlan` → `_upsert`)가 부른다.
- 경로를 다시 조회하지 않는 재계산(`refresh._refresh`, `_remix`)은 이번 범위 밖이다. 건너뛰는 이유
  다섯 가지가 같은 모양이라 다음에 같은 방식으로 옮길 수 있다.

## 3. 대안 경로 → Factory

### 왜

"지금 더 빠른 대안" 은 한 곳(대중교통을 다시 풀 때 같은 응답의 최단 후보)에서 생기는데, 쓰는 곳마다
dict 를 따로 만들었다. `clients`(경로 응답), `services`(계획 칸 · 빈 칸 두 곳), `live_switch`(이동 중
판정 후보), `events.views`(`routes/live` 응답). 칸 이름과 "대안이 있다" 의 조건이 파일마다 흩어져 있었다.

### 어떻게

`apps/routing/alternatives.py` 가 모양마다 만드는 함수를 둔다. 경로 앱(아래층)에 두어 `planning` 을
import 하지 않는다.

| 함수 | 만드는 것 | 쓰는 곳 |
| --- | --- | --- |
| `faster_transit` · `attach_faster` | 경로 응답의 `alternative` | `clients.resolve_route`(대중교통) |
| `plan_fields` · `blank_plan_fields` | `AlarmPlan.alt_route_*` | `alarm_chain.RouteFields`, `services._blank_fields` |
| `live_candidate` | 이동 중 바꾸기 판정 후보 | `live_switch.assess` |
| `live_route` | `routes/live` 응답 `route`(이동 중 · 출발 전 확인 같음) | `events.views.RouteLiveView` |

"대안이 있다" 의 조건은 쓰는 곳마다 원래 규칙 그대로 옮겼다(계획 칸은 `faster_minutes > 0`, 판정 후보는
원값이 있을 때). 하나로 합치면 손으로 만든 경로에서 결과가 달라질 수 있어 합치지 않았다.

### 하지 않은 것

- 자동차 여러 경로(`car:<주요 도로>`, `clients._car_pool`)는 경로 **후보**다. 고른 경로에 붙는 대안이
  아니라 손대지 않았다. 자동차 · 도보 · 자전거에는 대안이 붙지 않는 것도 그대로다.
- 바꾸기 직전 원값 기억(`live_switch.remember_routes`)은 `services.walk_raw_minutes` 가 필요해 경로 앱으로
  옮기지 않았다.

## 함수 지도 (전 → 후)

| 전 | 후 | 비고 |
| --- | --- | --- |
| `estimators.estimate_prep` | 같은 이름. `PrepInputs` 를 만들고 `PREP_SOURCES` 에 묻는다 | 모양 그대로 |
| `estimators._estimate_prep_prior` (블록 없음) | `OnboardingSource` · `FixedDefaultSource` | |
| `estimators._estimate_prep_prior` (블록 있음) | `BlockRecordSource` · `DeclaredRangeSource` → `_combine_blocks` | |
| `estimators._with_gps_samples` | `GpsPrepSource`(거르기) + `_blend_gps_samples`(섞기) | |
| `services.compute_and_store` 본문 1)~5) | `alarm_chain` 의 단계 클래스 9개 | `compute_and_store` 는 그대로 부른다 |
| `services._alternative_fields` | `alternatives.plan_fields` | 예전 이름은 별칭으로 남김 |
| `services._blank_fields` 의 `alt_*` 네 칸 | `alternatives.blank_plan_fields` | |
| `clients._with_alternative` | `alternatives.attach_faster`(+ `faster_transit`) | 예전 이름은 별칭으로 남김 |
| `clients._transit_label` | `alternatives.transit_label` | 예전 이름은 별칭으로 남김 |
| `live_switch.assess` 안의 대안 dict | `alternatives.live_candidate` | |
| `RouteLiveView.post` 안의 `live_route` dict | `alternatives.live_route` | |

바깥에서 쓰던 이름(`services.compute_and_store`, `services.prep_inputs`, `services.estimate_components`,
`services.alarm_fields`, `services.clients`, `estimators.estimate_prep`, `estimators.block_distribution` 등)은
모두 그대로 있다.
