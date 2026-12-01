# Iteration 5 일정표와 서버 · 앱 이행 기록

기준일 2026-11-30 · 브랜치 `back-iter5`

원본은 [프로젝트 일정표의 Schedule 107~150행](https://docs.google.com/spreadsheets/d/1LFg4T2rs36rvV3eB_Dtr5b3RHpFELxXHylDz4j4qbN8/edit#gid=1533464390)과 [11-23 회의록](https://github.com/snuhcs-course/swpp-2026-project-team-18/wiki/Nov-23-Meeting-Log)이다. 프론트엔드 화면 쪽 기록은 [schedule-frontend-status.md](schedule-frontend-status.md)에 있다. 일정표의 상태·시간 칸은 고치지 않았다. 이 표의 "됨"은 코드와 테스트가 있다는 뜻이다. 공용 서버 배포는 아직이다.

## 합친 방법

박준하 님의 `back-iter5`(`b37ff4e`)를 기준으로 삼았다. 같은 항목을 김진호 쪽에서도 만든 경우(P16 요금, P29 자동차, N56 기본 오류 문구, N52 토큰 회전, N34 계약 검사, S-6 베타 집계, AT-21 기준선 평가)는 **박준하 님 것을 쓰고 우리 것은 넣지 않았다.** 박준하 님이 다루지 않은 항목만 그 위에 올렸다.

## 일정표 항목

| 작업 | 내용 | 누구 · 커밋 |
| --- | --- | --- |
| P3 | 좌표 없는 GPS 관측 수신, 저장된 관측 좌표 삭제 마이그레이션 | 김진호 `0f8f2ef` |
| P14 | 빠른 선택 세 칸의 알람이 서로 5분 이상 떨어지도록 τ 를 바깥으로 벌린다. 앱은 벌린 τ 도 제 이름(여유 있게 · 보통 · 빠듯하게)으로 부른다 | 김진호 `b71ee84`, 앱 `cb33731` |
| P15 | 기본 추천 복원 | 김진호 `4840430` |
| P16 | 요금 반영: 5분 안으로 더 걸리고 500원 이상 싼 대중교통을 앞세우고 `recommended_key` · `fare_saving` 을 준다. 앱은 `recommended_key` 를 기본 선택으로 쓰고 "3분 더 걸리지만 1,500원 싸요" 를 보인다 | 박준하 `ad1328b`, 앱 `ba66da3` ([route-fare-and-car.md](route-fare-and-car.md)) |
| P17 | 완료 정의: GPS 도착이나 확인한 직접 도착이 있으면 완료(시작 전이어도). 시작 전 도착이 리포트에서 빠지던 원인 수정. 목적지 밖 직접 도착은 `arrival_position=far` | 김진호 `96285ae`, `43369bf` ([event-completion.md](event-completion.md)) |
| P26 | `close_open_trips`: 시작 + 1시간이 지나도 도착이 없는 이동을 "도착 미확인"으로 닫는다. 밤 학습 직전에 돈다 | 김진호 `6b0ea77`, `b2908cb` |
| P27 | QA 계정 학습·집계 제외 | 김진호 `bda0e72` |
| P28 | DRF 기본 오류 문구 해요체(박준하), 서버 자체 오류 문구 해요체와 되돌아오지 않게 훑는 테스트(김진호), refresh 토큰 회전 기록(박준하), 0.21/0.22 API 계약 검사(박준하) | 박준하 `f81ed81`, `4925cfa`, `284a209` · 김진호 `27e7b13`, `35eb67c` |
| P29 | 자동차 경로 두 가지(`car` 추천, `car:distance` 최단 거리 — 카카오가 대안을 한 번에 주지 않는다는 실측). "늦게 일어남"(`wake_late`) 지각 원인 | 박준하 `b37ff4e` · 김진호 `c86077a` |
| P32 | 일별 핵심 이벤트 집계, p50/p95 | 김진호 `bda0e72` |
| P33 | 주간 요약 평가 세트와 `eval_weekly_summary` | `c3ea88f` (LLM 첫 실행은 아직) |
| P35 | 학습 vs 고정 버퍼 기준선 `eval_learning_baseline` | 박준하 `b658276`, `815f340` ([learning-baseline-eval.md](learning-baseline-eval.md)) |
| P38 | 베타 집계 `beta_summary` | 박준하 `6a559dc` ([beta-summary.md](beta-summary.md)) |
| P40 | 준비 시간 추정 = Strategy, 알람 계산 = Chain of Responsibility(`alarm_chain.py`), 대안 경로 = Factory(`routing/alternatives.py`). 동작 불변: `eval_learning_baseline` 결과가 합치기 전후로 같다 | 김진호 `43bb75d`, `70ee14d`, `061d6c3`, `8e424be`, `cd2e906` ([server-refactoring.md](server-refactoring.md)) |

## 일정표 밖에서 함께 한 것 (김진호)

- AT-20 (US-17): 아침 준비가 계획보다 밀리면 기기에서 정시 확률을 다시 계산하고, 일어났을 때보다 10%p 이상 떨어지면 알림을 보낸다 (`7df5fd7`, [morning-late-warning.md](morning-late-warning.md)).
- N31: 남아 있던 12sp 미만 글자 51곳을 12sp로 (`894785f`).
- 목적지 100m 밖이 확실한 직접 도착은 리포트에는 남기고 안전 버퍼 학습에서만 뺀다 (`cf66d96`).
- 테스트 계정으로 QA 앱을 로컬 서버에 붙여 쓰다가 찾은 것 (`2994464`): 홈에서 [이 알람 확인]을 눌러도 버튼이 남던 것, 제목이 장소 이름인 일정의 "수원역 · 수원역", 캘린더 연동 제목의 반말.
- 서버 문구가 해요체로 바뀐 데 맞춰 앱 테스트의 가짜 오류 문구를 고쳤다 (`4462f12`).
- 박준하 님 코드와 맞춘 것 (`3543f72`): 앱이 읽는 `member_keys` 를 계약 검사의 선택 칸으로, 토큰 오류 문구 두 개를 해요체로.
- Figma: 코드로 먼저 만든 화면(AT-20 지연 경고, P16 요금 반영 추천, P29 자동차 두 경로)을 [Iteration 5 · 추가 반영 · 2026-11-29](https://www.figma.com/design/FoiB0Q7bTIjUsjhiQLefJQ?node-id=743-3046)에 그렸다.

## 알파 테스트 피드백 (12-01, 박준하)

0.18.0 APK(`38b3a69`)로 한 알파 테스트 피드백 중 서버 몫이다. 서버 `0.23.0`이다. 앱 몫과 함께 [alpha-feedback-server.md](alpha-feedback-server.md)에 있다.

| 피드백 | 서버 | 커밋 |
| --- | --- | --- |
| 대중교통 항목 최대한 많이 | 상한 없음, 대표 7개 밖과 느린 경로는 `extra` | `c14302c`, `de27c0d`, `0678ddd` |
| 지금 나가도 늦으면 다시 알람 | `last_depart_at`, 알람 기록 `late_fired` | `ca227c2` |
| 반복 일정 알람 시각 범위 | `…/alarm/time` 의 `scope` | `8d52891` |
| 루틴 요일 체크 | 루틴 블록 `weekdays` | `f0b3203` |

## 배포 순서 (서버 먼저)

1. 공용 서버에 이 브랜치를 배포하고 `migrate` (`observations` 좌표 삭제, `events.0018`).
2. `close_open_trips --dry-run` 으로 처음 닫힐 이동 수를 본 뒤 밤 작업에 맡긴다.
3. 앱 배포. 앱은 좌표 없이 관측을 보내므로 서버가 먼저여야 한다.
4. refresh 토큰 회전 켜는 조건은 [server-p28.md](server-p28.md)를 따른다.

## 검증 (2026-11-30, 합친 상태)

- 서버 pytest 3023개 통과, 마이그레이션 누락 없음.
- 앱 JVM 테스트 1841개 통과, 계측 테스트 컴파일, lint 오류 0개.
- `eval_learning_baseline` 결과가 박준하 님 `b37ff4e` 와 합친 뒤에 같다(커밋 줄만 다르다).
- 11-29에 우리 쪽 코드로 한 확인: 로컬 일회용 서버 + 실제 카카오 키로 `run_local_suite.py` 8개 통과, `qa/e2e-iter5` 64개 통과(실패 1개는 로컬에 소셜 키가 없어서), 에뮬레이터 기기 테스트 111개 통과.
