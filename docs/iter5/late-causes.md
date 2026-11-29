# 지각 원인: 늦은 기상(`wake_late`) 추가

2026-11-29 · P29(원인 부분) · US-16 · 코드 `backend/apps/reports/services.py` (`LatenessCause`, `_wake_delays`)

## 무엇을 더했나

주간 리포트의 지각 원인에 **늦은 기상**을 더한다. 앱(`front-iter5`)은 이미 `cause == "wake_late"` 를 "늦게 일어났어요" 카드로 그린다(`ReportsApi.kt` `LABEL_WAKE`, `ReportMapping.kt`). 서버는 그 문자열을 그대로 내린다. 앱이 읽는 값은 `outcomes[].cause` 와 `outcomes[].planned.alarm_at` 뿐이라 앱 변경은 필요 없다.

## 네 가지 값

모두 분이다. 잴 수 없으면 `null` 이다(0 이 아니다).

| 이름 | 정의 | 잴 수 있을 때 |
| --- | --- | --- |
| `travel_over` | 실제 이동(도착 − 출발) − 계획 이동 | 출발·도착 관측이 둘 다 있을 때 |
| `depart_late` | 실제 출발 − 계획 출발마감(`depart_by`) | 출발 관측이 있을 때 |
| `prep_over` | 그 아침 블록 기록 합(병렬 제외) − 계획 준비 | 블록 기록이 있고 집에서 출발하는 일정일 때 |
| `wake_late` | 첫 끄기 − 울린 알람 시각 | 그 일정의 알람 울림·끄기 기록이 있을 때 |

`wake_late` 를 재는 규칙(`_wake_delays`):

- **울린 알람**은 그 일정의 첫 `fired` 기록이다. 기준 시각은 그 행의 `alarm_at`(기기에 등록돼 있던 시각)이고, 없으면 울린 시각이다. 사용자가 알람을 직접 늦췄다면 늦춘 시각이 기준이다. 알람을 늦게 맞춘 것은 기상 지연이 아니고, 그 영향은 `depart_late` 에 남는다.
- **끄기**는 첫 울림 뒤의 첫 `dismissed` 기록이다. 미루기(`snoozed`)는 따로 더하지 않는다. 미룬 시간은 이미 끄기가 늦어진 시간에 들어 있다.
- 울리기 전에 미리 끈 알람, 끄기 기록 없이 소리가 멈춘 알람(`silenced`)은 깬 시각을 알 수 없어 재지 않는다. 주간 `wake` 블록(`wake_stats`)과 같은 기준이다.
- 계획(`AlarmPlan`, OK)이 없는 일정은 다른 세 값처럼 재지 않는다.

## 주원인을 고르는 순서

기상 → 준비 → 출발 → 이동은 한 줄로 이어진다. 계획에서 `alarm_at = depart_by − prep_minutes` 이므로 늦게 일어난 시간은 **출발 지연 안에 들어 있다.** 그래서 `wake_late` 를 다른 값과 같은 줄에 놓고 가장 큰 값을 고르면 안 된다. `depart_late ≥ wake_late` 인 경우가 많아 기상이 거의 뽑히지 않는다. 대신 아래 순서로 고른다.

1. **늦은 기상**: 아래 셋을 모두 만족하면 `wake_late` 다.
   - `wake_share ≥ 2분`(`WAKE_LATE_MIN_MINUTES`). 울리고 1~2분 안에 끄는 것은 보통의 기상 시간이다.
   - `wake_share ≥ late_minutes`. 제때 일어났다면 그것만으로 정시였어야 한다. "지각을 설명할 만큼" 늦게 일어났다는 조건이다.
   - `wake_share ≥ prep_over`, `wake_share ≥ travel_over`(측정된 것만 비교). 준비나 이동이 더 많이 늘었으면 그쪽이 주원인이다. 같으면 앞 단계인 기상을 고른다.
2. **예전 규칙**: 1이 아니면 `prep_over`·`travel_over`·`depart_late` 중 양수이면서 가장 큰 값이다. 이 단계에서는 기존 동작을 바꾸지 않는다.
3. 초과가 없으면 예전처럼 `unknown`(재지 못한 단계가 있음) 또는 `plan_too_tight`(모두 쟀지만 초과 없음)다.

여기서 `wake_share = min(wake_late, depart_late)` 다. 출발 관측이 없으면 `wake_late` 를 그대로 쓴다. 늦게 일어났어도 서둘러 제때 나섰다면(`depart_late ≤ 0`) 기상 지연은 지각으로 이어지지 않았으므로 원인이 아니다. `late_minutes` 는 화면에 쓰는 지각 분(반올림, 최소 1분)이다.

`depart_late` 와는 비교하지 않는다. 기상이 주원인이면 출발 지연 대신 기상을 표시한다.

### `unmeasured` 에는 넣지 않는다

알람 기록은 알람이 울린 아침에만, 그리고 기록을 올리는 앱 버전에서만 있다. 기록이 없다고 측정 실패로 세면 준비·출발·이동을 모두 잰 지각도 `plan_too_tight` 에서 `unknown` 으로 바뀐다. 기상은 기록이 있을 때 원인을 더 정확하게 말하는 데만 쓴다. 따라서 알람 기록이 없는 사용자에게 보이는 결과는 이전과 같다.

### 예

| 지각 | wake | depart | prep | travel | 주원인 | 이유 |
| ---: | ---: | ---: | ---: | ---: | --- | --- |
| 8 | 12 | 12 | – | 0 | `wake_late` | 기상만으로 8분을 설명하고 이동보다 크다 |
| 8 | 10 | 10 | – | 15 | `travel_over` | 이동이 더 크다 |
| 8 | 15 | 3 | – | 5 | `travel_over` | 기상 뒤 따라잡아 `wake_share` 가 3분이다 |
| 12 | 6 | 12 | – | 0 | `depart_late` | 기상 6분만으로는 12분 지각을 설명하지 못한다 |
| 1 | 1.5 | 1.5 | – | 0 | `depart_late` | 2분 미만은 보통의 기상 시간이다 |
| 6 | 9 | – | – | – | `wake_late` | 출발 관측이 없으므로 `wake_late` 를 그대로 쓴다 |

## 응답에서 바뀐 것

추가만 있다. 앱의 Gson DTO는 모르는 키를 무시한다.

- `late_causes[]` 에 `wake_late`(분 또는 `null`)를 추가하고, `primary`·`label` 이 `"wake_late"` 일 수 있다.
- `outcomes[].deviation` 에 `wake_late` 를 추가하고, `outcomes[].cause` 가 `"wake_late"` 일 수 있다.
- `primary_counts` 에 `"wake_late"` 키가 생길 수 있다.
- 주간 편차 통계(`deviation` 의 평균·표준편차)에는 넣지 않았다.

## 주간 요약(LLM) 입력

다른 원인과 같은 경로로 들어간다(`summary.py`).

- `CAUSE_NAMES["wake_late"] = "늦은 기상"` 이므로 `late_causes`, `top_cause`, `top_cause_count` 에 반영된다.
- `top_cause_mean_min` 은 그 원인으로 늦은 일정들의 `deviation.wake_late` 평균이다.
- 동률 순서는 이동 초과 → **늦은 기상** → 늦은 출발 → 준비 초과 → 계획 여유 부족이다.
- 템플릿 문장은 "…알람을 늦게 끄고 일어난 것 때문이었고…", 제안은 "알람을 미루는 횟수를 줄이거나 알람 시각을 앞당겨 보세요."(앱 원인 카드의 안내와 같은 뜻)다.

`FACT_KEYS` 에 새 키(예: `wake_late_mean_min`)는 넣지 않았다. 키를 추가하면 모든 주의 `facts_digest` 가 바뀌어 저장된 요약을 전부 다시 만든다. 지금 방식에서는 늦은 기상 지각이 있는 주만 입력이 바뀐다. `PROMPT_VERSION` 은 올리지 않았다. 프롬프트 4번이 `top_cause` 를 "가장 많은 지각 원인" 으로 이미 설명한다.

## 테스트

`backend/apps/reports/tests/test_wake_late.py`: 순서 규칙(위 예 포함), 알람 기록 측정(미루기, 직접 정한 알람, 울림·끄기 누락, 다른 사용자), 주간 리포트 행·원인 집계, 블록 기록이 더 클 때 준비 우선, 요약 입력과 템플릿 검사를 다룬다.
