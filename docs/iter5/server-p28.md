# P28 서버 — 오류 문구 해요체 · 0.21/0.22 계약 검사 · refresh 회전 준비

2026-11-29 · `be5-p28-errors-contract-token` (기준 `4840430`) · N56 · AT-75 · N34 · N52

세 부분이 커밋 하나씩이다. `APP_VERSION` 은 바꾸지 않았고 앱 코드(`APP/`)는 건드리지 않았다. 회전 기본값(꺼짐)도 그대로다.

| 부분 | 커밋 | 요약 |
| --- | --- | --- |
| (a) | `fix(common): polite messages for DRF default errors (N56, AT-75)` | 라이브러리 기본 오류 문구만 해요체로 바꾼다. `code` 는 그대로 |
| (b) | `test(contract): field checks for the 0.21.0 and 0.22.0 APIs (N34)` | 0.21/0.22 API 를 앱 DTO 와 맞추는 검사. 살아 있는 서버 94 → 145항목, pytest 5개 |
| (c) | `fix(accounts): record rotated refresh tokens so logout-all revokes them (N52)` | 회전한 refresh 를 발급 기록에 남긴다. 회전을 켰을 때의 테스트와 판정(이 문서 3절) |

## 1. 기본 오류 문구 해요체 (N56 · AT-75)

UAT 에서 DRF 의 한국어 기본 문구가 그대로 앱에 떴다 — "자격 인증 데이터가 제공되지 않았습니다.",
"Datetime의 포멧이 잘못되었습니다. 이 형식들 중 한가지를 사용하세요: YYYY-MM-DDThh:mm…". 앱은
`error.message` 를 그대로 보여 주고 `error.details` 의 필드별 문구를 그 입력칸 아래에 붙인다
(`ApiClient.parseErrorFields`).

**무엇을 바꾸나.** `api_exception_handler`(`apps/common/errors.py`)가 응답을 만들기 전에 `message` 와
`details` 의 문구 하나하나를 라이브러리 원문과 비교해, 같으면 해요체로 바꾼다. 표와 비교 방법은
`apps/common/error_messages.py` 의 `DEFAULTS`(코드별로 묶은 약 100줄)다.

- 비교 대상: DRF 필드 · 직렬화기 · 관계 필드의 `default_error_messages`, DRF 검증기(unique 등), DRF 예외의
  `default_detail`, simplejwt 오류, Django 검증기(이메일 · 범위 · 길이 · null 문자), 모델 필드(unique · null ·
  blank · choice), Django 비밀번호 검증기.
- 원문은 지금 언어(`ko-kr`)로 번역한 것과 영어 원문 **둘 다**와 비교한다. `{max_length}` · `%(limit_value)s` ·
  `%d` 같은 자리는 아무 값이나 받고 새 문구에 다시 넣는다("40자 이하로 입력해 주세요.").
- **원문과 정확히 같을 때만** 바꾼다. 프로젝트가 직접 쓴 문구("같은 이름의 블록이 이미 있다.", "문의 내용을
  적어 주세요")와 기본 코드(`required` 등)에 단 자기 문구(`error_messages=`)는 그대로다.
- `code` 는 하나도 바꾸지 않았다(앱이 분기한다). `details` 의 키와 모양(필드 → 목록, 중첩)도 그대로다.
- 429 는 기다릴 시간을 다시 쓴다: "요청이 너무 잦아요. 60분 뒤 다시 시도해 주세요."(1분 미만이면 초).
  정확한 초는 `Retry-After` 헤더에 그대로 있다. [server-login-lock.md](../iter4/server-login-lock.md) 의 예도 고쳤다.
- Django `Http404`(`get_object_or_404`)는 전에 `detail` 이 없어 "요청을 처리하지 못했어요." 가 나갔다. 이제
  DRF 가 바꿔 주는 `NotFound` 의 문구("찾을 수 없어요. 새로 고친 뒤 다시 시도해 주세요.")를 쓴다. **`code` 는
  전처럼 `error`** 다(앱이 `not_found` 로 분기하지 않으므로 바꾸지 않았다).
- 비밀번호 확인(`POST /api/auth/password/check`)의 `messages` 도 같은 표를 쓴다. 앱이 두 점(8자 · 영문과
  숫자) 밖의 이유로 첫 줄을 보여 준다("너무 흔한 비밀번호예요. 다른 비밀번호를 써 주세요.").

대표 문구:

| 코드 | 전(DRF · Django · simplejwt) | 후 |
| --- | --- | --- |
| `not_authenticated` | 자격 인증 데이터가 제공되지 않았습니다. | 로그인이 필요해요. 다시 로그인해 주세요. |
| `token_not_valid` | Given token not valid for any token type / Token is invalid or expired | 로그인이 만료됐어요. 다시 로그인해 주세요. |
| `permission_denied` | 이 작업을 수행할 권한이 없습니다. | 이 작업을 할 권한이 없어요. 로그인한 계정을 확인해 주세요. |
| `not_found` · `error`(404) | 찾을 수 없습니다. / No Event matches the given query. | 찾을 수 없어요. 새로 고친 뒤 다시 시도해 주세요. |
| `method_not_allowed` · `not_acceptable` · `unsupported_media_type` | 메서드 "DELETE"는 허용되지 않습니다. 등 | 지원하지 않는 요청이에요. 앱을 최신 버전으로 업데이트해 주세요. |
| `parse_error` | JSON parse error - Expecting … | 보낸 내용을 읽지 못했어요. 다시 시도해 주세요. |
| `throttled` | 요청이 제한되었습니다. 3588 초 후에 사용 가능합니다. | 요청이 너무 잦아요. 60분 뒤 다시 시도해 주세요. |
| `required` | 이 필드는 필수 항목입니다. | 꼭 입력해 주세요. |
| `null` · `blank` | 이 필드는 null일 수 없습니다. / blank일 수 없습니다. | 비워 둘 수 없어요. 값을(내용을) 입력해 주세요. |
| `invalid`(날짜·시간) | Datetime의 포멧이 잘못되었습니다. 이 형식들 중 … | 날짜와 시간 형식이 맞지 않아요. 다시 골라 주세요. |
| `invalid`(숫자) | 유효한 정수를 입력하세요. | 숫자로 입력해 주세요. |
| `invalid_choice` | "zzz"은 유효하지 않은 선택입니다. | 목록에 있는 값 중에서 골라 주세요. |
| `max_length` · `min_length` | 이 필드의 글자 수가 40 이하인지 확인하세요. | 40자 이하로 입력해 주세요. |
| `max_value` · `min_value` | 이 값이 240보다 작거나 같은지 확인하세요. | 240 이하로 입력해 주세요. |
| `does_not_exist` | 유효하지 않은 pk "99" - 객체가 존재하지 않습니다. | 찾을 수 없는 항목이에요. 새로 고친 뒤 다시 골라 주세요. |
| `unique` | 사용자의 이메일은/는 이미 존재합니다. | 이미 있는 값이에요. 다른 값을 입력해 주세요. |
| `password_too_short` · `password_too_common` | 이 비밀번호는 너무 짧습니다. … / 너무 흔히 사용되는 비밀번호입니다. | 비밀번호를 8자 이상으로 만들어 주세요. / 너무 흔한 비밀번호예요. … |

**테스트**(`apps/common/tests/test_error_messages.py`, 290개): 표의 모든 문구가 해요체이고 영문(개발 용어)이
없는지, 새 문구가 쓰는 자리가 원문에 있는지; DRF 필드 클래스 · 검증기 · 예외, simplejwt 소스의 `_("…")`,
Django 검증기 · 비밀번호 검증기의 기본 문구를 **전부 훑어** 한국어 · 영어 모두 해요체로 나오는지(DRF 를 올려 새
기본 문구가 생기면 여기서 실패한다 — 표에 한 줄 더할 것); 401 · 404 · 405 · 415 · 400 · 429 의 실제 HTTP 응답;
프로젝트 문구 · 자기 `error_messages` · `extra_details` 가 그대로인지.

**남은 것(이번 범위 밖).** 프로젝트가 직접 쓴 문구 가운데 아직 한다체로 앱까지 가는 것이 있다. 예:
가입 "이미 가입된 이메일이다." · "닉네임을 입력해야 한다." · "약관에 동의해야 가입할 수 있다." · "비밀번호가
일치하지 않는다." · 비밀번호 검증기 "비밀번호에는 영문과 숫자가 모두 포함되어야 한다."(`accounts`),
"일정을 찾을 수 없다."(`observations`), "같은 이름의 블록이 이미 있다."(`routines`), "dest_lat 과 dest_lng 가
필요하다."(`routes/candidates`), "client_request_id 는 영문·숫자·-·_ 8~64자여야 한다."(`events`). 규칙대로 이번에는
건드리지 않았다. 고치려면 `grep -rn '다\."' backend/apps --include=*.py` 로 찾아 문구만 바꾸면 된다(코드는 그대로).

## 2. 0.21.0 · 0.22.0 계약 검사 (N34)

N34: 앱과 서버의 필드 이름이 어긋나면 CI 가 잡아야 한다. 앱은 Gson 이라 이름이 어긋나도 예외 없이 null 이 된다.

**전.** `check_app_contract.py` 는 일정 · 알람 계획 · 준비 블록 · 루틴 블록 · 블록 관측 · 캘린더 가져오기 ·
주간 리포트 · 캘리브레이션 · 오류 `details` 를 앱 DTO 와 맞췄다. `AlarmPlanDto` 와 `CalibrationDto` 는 DTO 전체를
비교하므로 거기 더해진 0.21/0.22 필드(`effective_alarm_at` · `user_alarm_*` · `alarm_confirmed*` ·
`alarm_proposal` 키 · `effective_prep_minutes` · `prep_margin_minutes`, 캘리브레이션의 BE-LLM1 칸)는 이미 잡혔다.
나머지 0.21/0.22 API 는 하나도 보지 않았다. 경로 후보(`check_route_api.py`, 0a66637 의 "지하철만 이용" 배지
포함)는 카카오 키가 있을 때만 돌아서 **CI 에서는 늘 건너뛴다**(키를 넣지 않는다).

**이제 두 곳에서 본다.** 둘 다 앱 Kotlin 소스를 읽는 같은 파서(`backend/scripts/_kotlin_dto.py`)를 쓴다. 비교
규칙도 같다: 앱 DTO 의 와이어 이름(`@SerializedName`)이 응답에 **모두** 있어야 한다. 서버가 이름을 바꾸거나 빼도,
앱이 DTO 이름을 바꿔도 실패한다. DTO 가 아닌 곳에서 읽는 이름(오류 `details` 키, 반복 범위 `scope`, 오류 코드)은
앱 소스의 문자열을 뽑아 맞춘다.

1. `check_app_contract.py` 8~16절 — CI `contract` 잡(`run_local_suite.py`), 살아 있는 서버, 카카오 없음.
2. `apps/common/tests/test_app_contract.py` — CI `backend` 잡(pytest). 계산된 알람 계획 · 경로 후보가 있어야 하는
   응답을, 다른 테스트처럼 카카오를 가짜로 바꿔(`services.clients.best_route` · `resolve_route`, `clients._get`) 본다.

| API (요청 번호) | 앱 DTO · 이름 | 어디서 |
| --- | --- | --- |
| 프로필 본 시각 (BE-H4) | `ProfileDto`(`intro_seen_at` · `coachmark_seen_at`), `ProfileUpdateRequest`, 보내지 않은 칸 보존 | 1 |
| 저장한 집 이름 (BE-H9) | `SavedPlaceDto` · `SavedPlacesListDto`(`renamed`) · `SavedPlaceRenamedDto` · `SavedPlaceInput`, 409 `saved_place_label_duplicate`(앱 상수), `details.label` | 1 |
| 반복 범위 (BE-A2) | 본문 `scope: "following"`(`RecurrenceScope.kt`) · `DELETE ?scope=following`(`EventsApi`), `recurrence_id` · `repeat_weekdays`, 앞 회차 보존 · 뒤 회차 변경/삭제, 400 `details.scope` | 1 |
| 알람 직접 제어 (BE-H3a/b/d) | `AlarmTimeRequest` · `AlarmConfirmRequest` · `AlarmProposalAnswer` 이름, 계획 없을 때 409 `alarm_unavailable` | 1 |
|  | 계산된 계획의 `EventDto` · `AlarmPlanDto`, 직접 정하기 · 확인 · 되돌리기, `AlarmProposalDto` 10칸 · 수락 | 2 |
| 위험 옵션 (BE-H3c/e) | `RiskOptionsDto`(`recommended_key` · `probability_table` · `unavailable_reason`) | 1 |
|  | `RiskOptionDto` · `ProbabilityTableDto`(`whole` 0~99) · `RiskDistributionDto` · `RiskBinDto`, 추천 칸이 고를 수 있는 칸 | 2 |
| 기록 초기화 (BE-RESET) | `LearningResetResponse`(`deleted` 이름 → 정수 · `skipped_plans` · `reset_at`) | 1 |
| 문의하기 (BE-H4b) | `InquiryRequest`(4칸 정확히) · `InquiryResponse`, 400 `details.message` | 1 |
| 다녀온 경로 (0.21.0) | `RouteHistoryResponse`, 400 `details.sort` | 1 |
|  | `RouteHistoryItemDto` · 도착지 `RouteHistoryEndpointDto` | 2 |
| 로그인 잠금 (BE-A3) | `AuthRepository.kt` 가 읽는 `details` 키(`remaining_attempts` · `locked_until` · `retry_after_seconds`), 423 `account_locked`, `Retry-After` | 1 |
| 경로 후보 (BE-PREF · BADGE · FARE · BE-11) | `RouteCandidateResponse`(`preferred_key` · `preferred_mode` · `preferred_basis` · `preferred_match`), `RouteOriginDto`, `RouteCandidateDto`(`depart_at` · `arrive_at` · `fare` · 대중교통 `badges`), 탈것 `RouteSegmentDto` | 2 |
| 오류 문구 (N56) | 토큰 없는 401 · 틀린 비밀번호 401 · 409 문구가 해요체 | 1 |

`check_app_contract.py` 는 94 → 145항목(건너뜀 4 → 5: 계산된 계획이 없어 알람 직접 제어 응답 필드를 2 로
넘긴다)이다. 카카오 키가 있는 PC 에서는 1 의 알람 직접 제어도 끝까지 돈다.

**보지 않는 것.**
- 실시간으로만 붙는 구간 칸: `RouteSegmentDto.arrivals`(`RouteArrivalDto`) · `headway_minutes` · `guidance`. 서울
  열린데이터 · 카카오 안내가 있을 때만 온다. pytest 는 실시간 조회를 끄고 이 칸을 뺀다.
- 자동차 후보: pytest 의 가짜 카카오에 자동차 응답을 넣지 않았다(같은 때 `clients.py` 의 자동차 경로가 바뀌고
  있다). 대중교통 · 도보 · 자전거만 본다. 자동차는 `check_route_api.py`(키가 있을 때)와 `test_candidate_contract.py`.
- 후보마다만 오는 칸: `minutes_max`(합친 대중교통), `bike_road_percent`(자전거). 앱은 없으면 null 로 받는다.
- 앱이 읽지 않는 서버 칸(`on_time_probability_precise` 등)은 경고만 찍는다(실패 아님).

**CI.** 워크플로는 바꾸지 않았다. `backend` 잡이 pytest 전체(새 테스트 포함)를, `contract` 잡이
`run_local_suite.py`(→ `check_app_contract.py`)를 이미 돌린다. 저장소 전체를 checkout 하므로 `APP/` 소스가 있다.

로컬에서 다른 작업과 겹쳐 돌릴 때: 오래된 검사 스크립트는 포트 8000 에 고정이고 일회용 DB 가 임시 폴더의
`jit_verify.sqlite3` 다. 여러 작업 폴더에서 동시에 돌리면 `TMPDIR=<나만의 폴더>` 로 DB 를 나눈다.

## 3. refresh 토큰 회전 준비 (N52)

### 3.1 지금 서버

`SIMPLE_JWT`(`config/settings/base.py`): access 30분, refresh 14일. `ROTATE_REFRESH_TOKENS` 는
`JWT_ROTATE_REFRESH_TOKENS=1` 일 때만 켜진다(기본 꺼짐, `true` 는 꺼짐으로 읽는다). `BLACKLIST_AFTER_ROTATION=True`,
`rest_framework_simplejwt.token_blacklist` 설치됨. 로그인 · 가입 · 소셜 로그인은 `RefreshToken.for_user` 로 발급
기록(`OutstandingToken`)을 남긴다. 로그아웃은 보낸 refresh 를(`tokens.revoke`), 모든 기기 로그아웃 · 비밀번호 변경 ·
재설정은 그 사용자의 발급 기록 전부를(`tokens.revoke_all`) 취소한다.

### 3.2 발견 — 회전한 refresh 가 발급 기록에 남지 않았다 (고침)

SimpleJWT 5.3.1 의 갱신 serializer 는 회전할 때 옛 refresh 를 취소하고 새 refresh 를 만들지만, **새 refresh 를
`OutstandingToken` 에 넣지 않는다.** `revoke_all` 은 발급 기록만 보므로, 회전을 켜면 한 번이라도 갱신한 기기(로그인
30분 뒤 전부)가 **모든 기기 로그아웃 · 비밀번호 변경 · 비밀번호 재설정 뒤에도 로그인된 채 남는다.** 테스트로
재현했다(고치기 전 `test_logout_all_revokes_rotated_refresh_tokens` · `test_password_change_logs_out_devices_that_rotated`
실패). iter3 계획([token-security-api.md](../iter3/token-security-api.md) 1절 3단계)은 "코드 변경 없음" 이었지만 이것
때문에 서버 변경이 필요했다.

고친 것: `token/refresh` 를 `accounts.views.RefreshView`(serializer `RefreshSerializer`)로 바꿨다. SimpleJWT 와 같고,
응답에 새 refresh 가 있으면(회전이 켜졌을 때만) `tokens.record` 로 발급 기록에 남긴다. 옛 refresh 취소와 새 기록은 한
트랜잭션이다. **회전이 꺼져 있으면(지금) 하는 일이 전과 같다**(응답 `{access}`, 기록 없음).

### 3.3 앱 — 이 브랜치(0.18.0)와 ONE 스토어 0.16.0

`TokenRefreshAuthenticator`(`APP/.../data/remote/AuthInterceptor.kt`):

- **회전한 refresh 를 저장한다.** `RefreshResponse.refresh` 를 읽고 `tokenStore.updateTokens(access, refresh)` 로
  바꾼다. 저장에 실패하면 토큰을 지우고 다시 로그인하게 한다. 11-02 `cf75443` 에서 들어왔다.
- **동시 갱신은 한 번만 한다.** `synchronized(lock)` 안에서, 401 을 받은 요청이 보낸 access 와 지금 저장된 access 가
  다르면 이미 다른 요청이 갱신한 것으로 보고 새 access 로 재시도만 한다. 그래서 같은 refresh 를 두 번 보내지 않는다.
  갱신 요청은 별도 디스패처로 보내고(`forTokenRefresh`) 갱신 경로의 401 은 락 전에 돌려보낸다 — 0a15bc5 의 교착 수정
  (`origin/fix/iter4-token-refresh-deadlock`, 0.16.0 부터. 0.15.1 에는 없다).
- 앱은 한 프로세스다(`android:process` 없음). `TokenStore` 는 SharedPreferences 라 `apply()` 직후 같은 프로세스의 다음
  읽기가 새 값을 본다. 워커 · 화면이 같은 OkHttp 클라이언트와 같은 락을 쓴다.
- 갱신 응답 분류(`RefreshOutcome`): 400 · 401 · 403 이면 토큰을 지우고 로그인 화면, 네트워크 실패 · 5xx 면 토큰을
  **그대로 둔다**. `ColdStartRetryInterceptor` 는 GET 만 다시 보내므로 갱신(POST)을 되풀이하지 않는다.
- 로그아웃은 저장한(회전한) refresh 를 `POST /api/auth/logout` 으로 보낸다(`HomeViewModel.logout` → `ServerLogout`).

`1179ab8`(0.16.0 (17), ONE 스토어) 의 `AuthInterceptor.kt` · `RefreshOutcome.kt` · `RefreshResponse` 도 위와 같다
(`updateTokens(outcome.access, outcome.refresh)`, 0a15bc5 포함). **0.16.0 은 회전을 켜도 정상 사용에서 로그아웃되지 않는다.**

### 3.4 옛 빌드에서 깨지는 것

`cf75443`(2026-11-02) 전 빌드는 갱신 응답에서 access 만 저장하고 처음 받은 refresh 를 계속 쓴다. 회전을 켜면:
로그인 → (30분 뒤) 첫 갱신은 된다(옛 refresh 가 취소되고 새것은 버려진다) → **두 번째 갱신에서 401 → 토큰을 지우고
로그인 화면.** 다시 로그인해도 같은 일이 되풀이된다 — 대략 로그인 1시간 뒤(또는 다음 날 두 번째 갱신)마다 로그아웃된다.
테스트 `test_an_app_that_keeps_the_first_refresh_is_logged_out_at_the_second_refresh`.

해당 빌드: 0.14.0 (14) 이하. **0.14.0 (14) 는 10-28 ~ 11-19 동안 같은 이름으로 빌드돼 11-02 전후를 `X-App-Version`
으로 가를 수 없다.** 안전한 것은 0.15.1 (16) 이상이다. 10-13(`fdcf0dc`) 전 빌드는 `X-App-Version` 을 보내지 않아 요청
기록의 `app_version` 이 비어 있다.

### 3.5 켜도 남는 위험 (지금 앱 포함)

1. **응답을 잃으면 로그아웃된다.** 서버는 회전했는데(옛 refresh 취소) 응답이 앱에 닿지 않으면(지하철, 시간 초과,
   콜드 스타트 중 끊김) 앱은 옛 refresh 를 그대로 둔다(`Undecided`). 다음 갱신은 401 이고 다시 로그인해야 한다.
   SimpleJWT 에는 유예 시간이 없다. 회전이 꺼져 있으면 이 경우가 아무 일도 아니다. 테스트
   `test_a_lost_refresh_response_logs_the_app_out_next_time`. 줄이려면 서버에 짧은 유예(방금 회전한 refresh 를 N초
   동안 다시 받으면 같은 새 쌍을 돌려준다)를 따로 만들어야 한다 — 이번에는 만들지 않았다.
2. 새 refresh 를 받은 직후 앱 프로세스가 죽어 `apply()` 가 디스크에 쓰지 못하면 같은 결과다. 드물다.
3. 같은 refresh 를 두 곳에서 동시에 보내면(토큰을 복사한 경우 등) 한쪽은 401, 드물게 취소 기록 경합으로 500 이다.
   앱은 한 프로세스 · 한 락이라 정상 사용에서는 생기지 않는다.
4. 표가 자란다. 갱신마다 발급 기록 · 취소 기록이 한 줄씩 는다(지금은 로그인마다 한 줄). 만료된 행을 지우는 작업이 없다.
   SimpleJWT 의 `python manage.py flushexpiredtokens` 를 하루 한 번 돌리면 된다(예: `purge_logs` 옆). 막는 조건은 아니다.
5. 회전의 효과: 새어 나간 refresh 는 앱이 한 번 갱신하면 쓸 수 없다(먼저 쓴 쪽이 이기고 다른 쪽은 로그아웃된다 —
   SimpleJWT 는 재사용을 감지해 묶음 전체를 끊지 않는다). 또 새 refresh 의 만료가 갱신 시각부터 14일이라, 쓰는 동안은
   14일마다 다시 로그인하지 않는다(지금은 마지막 로그인에서 14일). 테스트 `test_the_new_refresh_lives_fourteen_days_from_the_refresh`.

### 3.6 판정

**지금은 켜지 않는다(No-go).** 다음이 모두 맞으면 켠다(Go):

1. 이 브랜치의 (c) 커밋(`RefreshView` · `tokens.record`)이 Render 에 배포됐다. 배포 전 서버에서 켜면 3.2 의 문제로
   모든 기기 로그아웃 · 비밀번호 변경이 회전한 기기를 놓친다 — **이것만으로도 지금은 켜면 안 된다.**
2. 최근 14일(refresh 수명) 요청 기록에 0.14.0 (14) 이하 · 버전 없는 앱이 없다. 있으면 그 사용자는 3.4 처럼 되풀이해
   로그아웃되므로 업데이트를 먼저 받게 한다. 읽기만 하는 확인(운영 DB 에서 팀이 직접):

   ```python
   from datetime import timedelta
   from django.db.models import Count
   from django.utils import timezone
   from apps.common.models import ApiRequestLog

   since = timezone.now() - timedelta(days=14)
   (ApiRequestLog.objects.filter(created_at__gte=since)
       .values("app_version").annotate(requests=Count("id"), users=Count("user", distinct=True))
       .order_by("app_version"))
   ```

   `api/auth/token/refresh` 는 인증 헤더 없이 오므로 `user` 가 비어 있다. 사용자 수는 다른 경로의 행으로 센다.
3. 3.5-1(응답을 잃으면 로그아웃)을 팀이 받아들이거나 유예를 먼저 만든다.

**언제.** 조건 1 · 2 를 확인한 뒤, 베타(12/7~11) 주간은 피한다. 베타 지표(정시율 · 사용 시간)에 "갑자기 로그아웃" 이
섞이면 원인을 가를 수 없다. 베타 시작 전에 켜려면 적어도 2~3일 지켜볼 시간을 두고(12/3~4 무렵), 아니면 베타 뒤(12/12~)다.

### 3.7 켜는 법 · 지켜볼 것 · 되돌리기

- 켜기: Render 환경 변수 `JWT_ROTATE_REFRESH_TOKENS=1` → 재시작. 코드 변경 없음(1 이 배포된 뒤).
- 지켜볼 것: 요청 기록에서 `route = "api/auth/token/refresh"` 의 401 비율과 `app_version`, 관리 화면 "Token Blacklist" 의
  행 수. 켜기 전 며칠과 비교한다. 401 이 0.15.1 이상에서 늘면 3.5-1 이다.
- 되돌리기: 변수를 지우거나 `0` → 재시작. 서명 키가 같아 켜져 있는 동안 받은 refresh 는 그대로 쓰인다. 앱은 가장 최근
  refresh 를 들고 있고 그것은 취소되지 않았으므로 되돌려도 로그아웃되지 않는다.

### 3.8 테스트

`apps/accounts/tests/test_refresh_rotation.py`(11개, 회전을 켠 상태는 `test_logout.TestRotation` 처럼
`serializers.api_settings` 를 바꿔 만든다):

- 기본(꺼짐): 응답이 `{access}` 뿐이고 같은 refresh 를 계속 쓸 수 있다. 취소 기록이 생기지 않는다.
- 켜짐: 갱신마다 새 쌍이 오고 받은 access 로 인증되며 옛 refresh 는 401 `token_not_valid`(해요체 문구); 새 refresh
  만료가 갱신 시각부터 다시 센다; 회전한 refresh 가 발급 기록에 남는다; 회전한 refresh 로 로그아웃 · 이미 회전된 옛
  refresh 로 로그아웃(204); **모든 기기 로그아웃 · 비밀번호 변경이 회전한 기기도 끊는다**; `BLACKLIST_AFTER_ROTATION`
  을 끄면 옛것이 계속 통한다(그래서 켜 둔다).
- 켜면 생기는 일(문서 근거): 옛 앱은 두 번째 갱신에서 401, 응답을 잃은 앱은 다음 갱신에서 401.

`test_logout.py` 의 기존 회전 테스트 2개(옛것 거절 · 회전한 refresh 로 로그아웃)와 설정 테스트(`1` 만 켜짐, 블랙리스트
켜짐)는 그대로 통과한다.

살아 있는 서버 검사: `check_auth_api.py` 의 "같은 refresh 재사용 200" 은 회전이 꺼진 것을 전제로 했다. 이제 갱신 응답에
`refresh` 가 있으면 회전으로 보고 "옛 refresh 401 · 새 refresh 200" 을 본다. 로컬 스위트 전체가 두 상태 모두 통과한다
(`JWT_ROTATE_REFRESH_TOKENS=1 python scripts/run_local_suite.py` → 스크립트 8개 실패 0, `check_auth_api.py` 27/27).
켤 때 검사 스크립트를 따로 고칠 것은 없다.
