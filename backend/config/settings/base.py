"""
공통 설정. 환경별 차이는 dev.py / prod.py 에 둔다.

back-spec.md 3절 기준.
"""

from pathlib import Path

import dj_database_url
from dotenv import load_dotenv
import os
import tempfile

# backend/config/settings/base.py → backend/
BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-insecure-key")

DEBUG = False
ALLOWED_HOSTS: list[str] = []

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # 3rd party
    "rest_framework",
    # refresh 토큰 취소 목록(로그아웃·회전). 발급 기록과 취소 기록 표 두 개다(`accounts.tokens`).
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    # local
    # back-spec.md 2절은 앱 12개를 정의하지만 필요한 것부터 추가한다.
    # 나머지(weather, rooms, nlp, push)는 해당 페이즈에서 붙인다.
    "apps.accounts",
    "apps.events",
    "apps.planning",
    # 앱이 GPS 로 판별한 실제 출발·도착 시각. 분포 학습의 재료다.
    "apps.observations",
    # 아침 루틴 블록과 블록별 관측. 준비 시간 분포의 재료다.
    "apps.routines",
    # 카카오 경로·로컬 검색 클라이언트 + 경로 보정 계수(RouteCorrection).
    "apps.routing",
    # 학습 결과 아티팩트. 전역·개인 분포 모수를 담는다.
    "apps.prediction",
    # 주간 리포트·캘리브레이션. 수치는 기존 관측에서 요청 시점에 계산하고,
    # LLM 이 쓴 주간 요약 문장(`WeeklySummary`)만 저장한다.
    # (Partly AI-generated (Claude))
    "apps.reports",
    # 공통 오류 형식·헬스 체크 + API 요청 기록(`ApiRequestLog`, db-schema.md A4).
    # 모델이 생기면서 앱으로 등록한다. (Partly AI-generated (Claude))
    "apps.common",
    # 앱 안 문의하기(iter4 BE-H4b). 문의를 저장하고 팀 메일로 알린다. (Partly AI-generated (Claude))
    "apps.support",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Partly AI-generated (Claude)
    # `/api/` 요청마다 메타와 정리한 본문을 한 줄 남긴다(db-schema.md A4). 맨 뒤에 둔다 —
    # 뷰 바로 바깥이라 DRF 가 인증한 사용자가 끝난 뒤 `request.user` 에 보인다.
    # 기록이 실패해도 응답은 그대로 나간다(apps/common/middleware.py).
    "apps.common.middleware.ApiRequestLogMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# 데이터베이스
# ---------------------------------------------------------------------------
# DB 는 `DATABASE_URL` 하나로 결정된다.
#
# **팀은 Neon Postgres 하나를 쓴다.** 로컬 SQLite 를 개발용으로 두지 않는다 —
# 두면 로컬 데이터와 팀 데이터가 갈라지고 "지금 어느 DB 인가" 가 매번 질문이 된다.
# 어느 설정 모듈도 조용히 로컬 DB 로 떨어지지 않는다.
#
#   config.settings.dev   비어 있으면 **시작을 거부한다**
#   config.settings.prod  비어 있으면 **시작을 거부한다**
#   config.settings.test  DATABASES 를 메모리 SQLite 로 **무조건 덮어쓴다**
#
# 그래서 아래 기본값은 실제로 도달하지 않는다. 그럼에도 남겨 두는 이유는
# `dj_database_url.parse("")` 가 예외를 던져서, 설정 모듈을 새로 추가한 사람이
# 원인을 알기 어려운 스택 트레이스를 보게 되기 때문이다. 도달하더라도 저장소에
# 파일을 만들지 않도록 **임시 폴더**를 쓴다.
#
# dj_database_url.config() 는 쓰지 않는다. 그 함수는 DATABASE_URL 이 "빈 문자열로
# 존재"하는 경우를 값이 있는 것으로 보고 default 를 무시해 DATABASES={} 를 돌려준다.
_DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

_UNREACHABLE_FALLBACK = (
    "sqlite:///" + str(Path(tempfile.gettempdir()) / "jit_unconfigured.sqlite3").replace("\\", "/")
)

DATABASES = {
    "default": dj_database_url.parse(
        _DATABASE_URL or _UNREACHABLE_FALLBACK,
        conn_max_age=600,
        # **죽은 연결을 재사용하지 않게 한다. 이게 없으면 산발적으로 500 이 난다.**
        #
        # conn_max_age=600 은 연결을 10분간 재사용한다. 그런데 Neon 무료 티어는
        # 유휴 시 컴퓨트를 중단하고(scale to zero), 그러면 Django 가 들고 있던
        # 연결이 죽는다. 다음 요청이 그 죽은 연결로 쿼리를 던져 OperationalError
        # 로 500 이 되고, Django 가 연결을 버린 뒤 **그 다음** 요청은 성공한다.
        #
        # 그래서 증상이 "가끔 500, 새로고침하면 정상" 이다. 원인을 짐작하기
        # 어렵고 /api/health 는 DB 를 쓰지 않아 200 이라 더 헷갈린다. 실제로
        # 로그인·가입이 간헐적으로 500 이 나 배포 코드를 의심했다.
        #
        # CONN_HEALTH_CHECKS 는 재사용 직전에 연결이 살아 있는지 확인하고
        # 죽었으면 조용히 다시 연결한다(Django 4.1+). 비용은 요청당 가벼운
        # 핑 한 번이고, 그 대가로 사용자가 보는 500 이 사라진다.
        conn_health_checks=True,
    )
}

# ---------------------------------------------------------------------------
# 인증
# ---------------------------------------------------------------------------
# back-spec.md 4.1 은 "Django 기본"으로 적었으나 커스텀 User 로 바꿨다.
# 로그인 식별자가 이메일이고, 내장 User 의 email 은 unique 가 아니다.
# 근거는 apps/accounts/models.py 상단에 있다.
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "apps.accounts.validators.LettersAndDigitsValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

# ---------------------------------------------------------------------------
# 국제화
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True

# 시각은 UTC 로 저장하고 API 는 ISO 8601 UTC 로 내린다. 로컬 변환은 클라이언트 몫이다.
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# DRF
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_RENDERER_CLASSES": ("rest_framework.renderers.JSONRenderer",),
    # observation 은 외부 API 를 부르지 않으므로 넉넉하다. 한 아침에 출발·도착
    # 2건이지만 오프라인 큐가 재전송하면 같은 건이 여러 번 올 수 있다.
    "DEFAULT_THROTTLE_RATES": {
        "route": "120/hour",
        # pan/pinch는 사람이 짧게 여러 번 할 수 있다. 경로 계산과 같은 통을
        # 쓰면 지도 탐색 뒤 알람 계산이 429가 되므로 별도 계정 한도로 격리한다.
        "static_map": "120/hour",
        # 이동 중 1분마다 부르는 경로 조회(`RouteLiveView`). 정상 사용이 시간당
        # 60회라 `route` 와 같은 통을 쓰면 다른 경로 기능이 굶는다. 통을 나눠
        # 폭주가 재계산·장소 검색까지 막지 못하게 한다.
        #
        # 정상 주기는 앱의 `LiveRouteDecision` 이 1분으로 고정한다. 이 제한은
        # 중복 서비스나 변조 클라이언트가 그보다 빠르게 몰아치는 것을 막는 계정별
        # burst 보호 장치이며, 정상적인 시간당 60회에는 여유를 둔다.
        "route_live": "80/hour",
        # 출발 전 확인(`routes/live` 의 `context: pre_departure`, R3-11). 일정 하나에 많아야
        # 두 번이라 넉넉하다. 이동 중 1분 갱신과 통을 나눈다. (Partly AI-generated (Claude))
        "route_live_pre_departure": "30/hour",
        "nlp": "30/hour",
        "observation": "600/hour",
        # 글자마다 호출하는 비로그인 검사. 빠른 입력을 허용하되 IP별로 제한한다.
        "password_check": "600/min",
        "register": "10/hour",
        # 이메일·비밀번호 로그인(iter4 A3-2). 인증 없이 받으므로 IP 별로 센다. 성공·실패를 합친다.
        # 이메일별 잠금(5번)과 별개로, 한 IP 가 여러 이메일을 돌며 맞혀 보는 것을 막는다. 정상 사용은
        # 하루 몇 번이고, 시연처럼 여러 사람이 한 와이파이(같은 공인 IP)로 로그인해도 넉넉하게 둔다.
        # (Partly AI-generated (Claude))
        "login": "60/hour",
        # 소셜 로그인·연결. 토큰마다 서명 검증을 하고 처음 보는 키면 제공자에 공개키를 묻는다.
        # 정상 사용은 하루 몇 번이다. 가입(10/hour)보다 넉넉한 것은 로그인도 같은 통이라서다.
        "social": "60/hour",
        # 로그아웃. 인증 없이 받으므로 IP별로 센다. 정상 사용은 하루 몇 번이다.
        "logout": "60/hour",
        # 비밀번호 찾기·변경, 이메일 인증(backend-requests R3-9·R3-10). 메일을 보내는 경로는
        # IP 와 이메일(또는 사용자) 양쪽으로 센다 — 한 IP 가 여러 주소로, 여러 IP 가 한 주소로
        # 메일을 퍼붓지 못하게 한다. (Partly AI-generated (Claude))
        "password_reset": "5/hour",
        "password_reset_email": "3/hour",
        "password_reset_confirm": "10/hour",
        "password_change": "10/hour",
        "email_verify": "3/hour",
        "email_verify_confirm": "10/hour",
        # 일정 종류 만들기·고치기·지우기(BE-21). 사람이 누르는 것이라 넉넉하다. 고치거나 지우면
        # 앞으로의 알람을 다시 섞는다(카카오 0회). 목록 조회(GET)는 세지 않는다.
        # (Partly AI-generated (Claude))
        "event_tag": "60/hour",
        # 쌓인 기록 초기화(iter4 BE-RESET). 지우고 앞으로의 알람을 다시 섞는다(카카오 0회).
        # 사람이 확인 창을 거쳐 누르는 것이라 시간당 5번이면 충분하다. (Partly AI-generated (Claude))
        "learning_reset": "5/hour",
        # 앱 안 문의하기(iter4 BE-H4b). 한 건마다 팀 메일이 나간다. 사용자당 시간당 5건.
        "support_inquiry": "5/hour",
    },
    # back-spec.md 5절 공통 에러 포맷 {"error": {code, message, details}}
    "EXCEPTION_HANDLER": "apps.common.errors.api_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 20,
}

# ---------------------------------------------------------------------------
# 로그인 잠금(iter4 BE-A3, apps/accounts/login_lock.py) (Partly AI-generated (Claude))
# ---------------------------------------------------------------------------
# 같은 이메일로 연속 [LOGIN_MAX_FAILURES] 번 틀리면 [LOGIN_LOCK_SECONDS] 초 동안 맞는 비밀번호도
# 받지 않는다. 마지막 시도에서 같은 시간이 지나면 실패 횟수도 잊는다.
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 15 * 60

# ---------------------------------------------------------------------------
# 메일 —비밀번호 재설정·이메일 인증 코드(apps/accounts/codes.py)
# ---------------------------------------------------------------------------
# `EMAIL_HOST` 가 있으면 SMTP, 없으면 콘솔(로그에 찍힌다). Render 에는 SMTP 값을 환경 변수로
# 둔다. 값은 저장소에 적지 않는다. `EMAIL_BACKEND` 로 직접 고를 수도 있다.
# (Partly AI-generated (Claude))
EMAIL_HOST = (os.getenv("EMAIL_HOST") or "").strip()
EMAIL_PORT = int(os.getenv("EMAIL_PORT") or "587")
EMAIL_HOST_USER = (os.getenv("EMAIL_HOST_USER") or "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD") or ""
EMAIL_USE_TLS = (os.getenv("EMAIL_USE_TLS") or "1").strip() == "1"
EMAIL_TIMEOUT = 10
EMAIL_BACKEND = (os.getenv("EMAIL_BACKEND") or "").strip() or (
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend"
)
DEFAULT_FROM_EMAIL = (os.getenv("DEFAULT_FROM_EMAIL") or "").strip() or (
    EMAIL_HOST_USER or "JustInTime <no-reply@justintime.invalid>"
)

# 앱 안 문의(iter4 BE-H4b, `apps/support`)를 알릴 팀 주소. 쉼표로 여러 개. 비어 있으면 메일은
# 건너뛰고 문의만 저장한다(관리 화면에서 본다). 값은 저장소에 적지 않는다. (Partly AI-generated (Claude))
SUPPORT_INBOX_EMAILS = [
    address.strip()
    for address in (os.getenv("SUPPORT_INBOX_EMAILS") or "").split(",")
    if address.strip()
]
# 문의 알림 메일을 응답 뒤 데몬 스레드에서 보낸다(SMTP 가 느려도 요청이 기다리지 않는다).
# 테스트는 끄고 커밋 직후 같은 스레드에서 보낸다. (Partly AI-generated (Claude))
SUPPORT_NOTIFY_IN_BACKGROUND = True

from datetime import timedelta  # noqa: E402

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=14),
    # 갱신 때 refresh 도 새로 주고 옛것은 취소한다. **기본은 꺼짐이다.** 앱은 11-02(cf75443, 0.14.0
    # 이후 빌드)부터 갱신 응답의 새 refresh 를 저장한다. 그 전 빌드는 켜면 두 번째 갱신에서
    # 로그아웃된다. 켜기 전 조건(서버에 회전한 refresh 기록이 배포됐는지, 옛 빌드가 남았는지)과 남는
    # 위험은 docs/iter5/server-p28.md 3절(N52). 켤 때 `JWT_ROTATE_REFRESH_TOKENS=1`.
    "ROTATE_REFRESH_TOKENS": (os.getenv("JWT_ROTATE_REFRESH_TOKENS") or "0").strip() == "1",
    "BLACKLIST_AFTER_ROTATION": True,
}

# ---------------------------------------------------------------------------
# 외부 API 키
# ---------------------------------------------------------------------------
KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY", "")
KAKAO_MOBILITY_KEY = os.getenv("KAKAO_MOBILITY_KEY", "")
KMA_API_KEY = os.getenv("KMA_API_KEY", "")

# 소셜 로그인 ID 토큰의 `aud` 로 받을 값(`apps.accounts.social`). 쉼표로 여러 개를 줄 수
# 있다(개발용·배포용 앱을 따로 등록했을 때). 비어 있으면 그 제공자 로그인은 503 이다.
# 둘 다 앱에 들어가는 공개 값이라 비밀은 아니지만, 다른 키와 같이 환경변수로 둔다.
#   카카오: 내 애플리케이션 → 앱 키 → 네이티브 앱 키 (앱 SDK 초기화에 쓰는 키와 같아야 한다)
#   구글: Google Cloud → 사용자 인증 정보 → OAuth 2.0 웹 클라이언트 ID
#         (앱 Credential Manager 의 serverClientId 와 같아야 한다)
KAKAO_NATIVE_APP_KEY = os.getenv("KAKAO_NATIVE_APP_KEY", "")
GOOGLE_WEB_CLIENT_ID = os.getenv("GOOGLE_WEB_CLIENT_ID", "")

# 카카오 정적 지도 무료 쿼터는 하루 1,000건이다. 앱 전체가 공유하는 안전
# 여유분을 남겨 두고, 캐시에서 찾지 못해 실제로 카카오를 부를 때만 차감한다.
STATIC_MAP_DAILY_UPSTREAM_LIMIT = int(
    os.getenv("STATIC_MAP_DAILY_UPSTREAM_LIMIT", "900")
)

# 일일 카운터는 지도 이미지 캐시와 분리한다. 배포 이미지 캐시는 용량 때문에
# 항목을 퇴출하는데, 그때 카운터까지 사라지면 같은 날 한도가 0부터 다시 센다.
# 개발·테스트는 한 프로세스라 LocMemCache면 충분하고, prod.py가 워커 공용
# FileBasedCache로 덮어쓴다.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "jit-default",
    },
    # DRF 스로틀 기록(모든 `SimpleRateThrottle` — `apps.common.apps` 가 붙인다). 배포에서는 지도
    # 이미지 캐시(300장 상한)와 나눈다 — 섞이면 이미지가 들어올 때 "5/hour" 기록이 퇴출돼 한도가
    # 0 부터 다시 센다(iter4 X-1, prod.py). 개발·테스트는 `default` 와 **같은 LocMem 저장소**
    # (`LOCATION` 이 같다)라서 스로틀 테스트의 `cache.clear()` 가 그대로 기록을 비운다.
    # (Partly AI-generated (Claude))
    "throttle": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "jit-default",
    },
    "static_map_budget": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "jit-static-map-budget",
        # 일부 백엔드의 incr()는 원래 TTL 대신 기본 TTL로 다시 저장한다.
        # 키에 KST 날짜도 들어가므로 하루보다 조금 길게 남아도 다음 날과 섞이지 않는다.
        "TIMEOUT": 25 * 60 * 60,
    },
    # Partly AI-generated (Claude)
    # 주간 요약 LLM 의 사용자별 일일 호출 수였다. **지금은 쓰지 않는다** — 호출 수는 DB 의
    # `reports_llm_call` 로 센다(db-schema.md A5). 별칭 정리는 P3(§8)에서 한다.
    "llm_budget": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "jit-llm-budget",
        "TIMEOUT": 25 * 60 * 60,
    },
}

# ---------------------------------------------------------------------------
# 실시간 도착 정보
# ---------------------------------------------------------------------------
#
# **카카오 경로 API 에는 실시간 정보가 없다.** 응답의 step 속성은 distance,
# guidance, stops, time, type, vehicles 뿐이고 실시간 지연·배차 간격이 전혀
# 없다(checklist "API 호출 검증 결과", BE-P0-06). 정류장에 차가 언제 오는지를
# 보여 주려면 별도 데이터원이 필요해서 둘을 더 쓴다.
#
# 두 키 모두 **비어 있어도 동작한다.** 그때는 도착 시간 줄이 뜨지 않고
# 체크포인트 목록만 보인다. 키가 없다고 경로 조회가 실패하면 안 된다.

# 서울시 버스도착정보 (공공데이터포털 data.go.kr).
#
# 서비스는 서울시 자체 서버(ws.bus.go.kr)가 한다 — 포털의 End Point 칸이 비어
# 있는 이유다. **승인 후 그 서버로 전파되는 데 시간이 걸린다**(몇 시간~익일).
# 전파 전에는 401 "등록되지 않은 서비스키" 가 온다.
#
# 정류소 ARS 번호가 필요한데 카카오는 정류소 **이름만** 준다. 좌표로 근처
# 정류소를 찾아 번호를 얻는 단계가 한 번 더 들어간다.
#
# ## 왜 키를 두 개 두는가
#
# data.go.kr 은 같은 키를 **Encoding 본과 Decoding 본** 두 가지로 보여 준다.
# Decoding 본이 원문이고 Encoding 본은 그것을 URL 인코딩한 것이다. 포털도
# "둘을 적용해 보고 구동되는 키를 쓰라" 고 안내한다 — 서비스마다 어느 쪽을
# 받는지가 다르기 때문이다.
#
# 키에 `+` `/` `=` 가 없으면 두 값이 같아서 아무 쪽이나 통한다. 그런데 있으면
# **한쪽만 통하고 다른 쪽은 401 이 난다.** 그때 "키가 아직 전파되지 않았다" 와
# 구분이 안 돼서 원인을 엉뚱한 데서 찾게 된다. 그래서 둘을 따로 받아 두고
# 클라이언트가 순서대로 시도한다.
SEOUL_BUS_API_KEY_ENCODING = os.getenv("SEOUL_BUS_API_KEY_ENCODING", "")
SEOUL_BUS_API_KEY_DECODING = os.getenv("SEOUL_BUS_API_KEY_DECODING", "")

# 서울시 지하철 실시간 도착정보 (서울 열린데이터광장).
#
# 버스보다 조건이 좋다 — **역 이름으로 바로 조회된다.** 카카오가 주는
# stops[0] 을 그대로 넣을 수 있어 ID 해석이 필요 없고, barvlDt 가 초 단위라
# "3분 30초 뒤" 를 파싱 없이 만든다.
#
# 주의: 한 역의 응답에 **여러 노선과 양방향이 섞여** 온다. subwayId(노선 코드)
# 와 trainLineNm(방면)으로 두 겹으로 걸러야 한다. 안 걸르면 반대 방향 열차
# 시각을 보여 준다.
SEOUL_SUBWAY_API_KEY = os.getenv("SEOUL_SUBWAY_API_KEY", "")

# Partly AI-generated (Claude)
# OpenAI 호환 LLM. 주간 리포트 줄글 요약(P6, apps/reports/summary.py) · F12 자연어
# 파싱(미착수)이 쓴다.
#
# **셋 다 비어 있어도 서버는 돈다.** 리포트 요약은 같은 수치로 만든 고정 문장
# (템플릿)으로 나간다. 키는 서버에만 둔다 — 앱(APK)에 넣지 않는다(N20).
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "")
# chat completions 주소의 앞부분. 끝의 /chat/completions 는 서버가 붙인다.
# **빈 문자열도 기본값으로 읽는다.** Render 는 값이 빈 변수를 둘 수 있고, 그러면
# getenv 의 기본값이 듣지 않는다(위 DATABASE_URL 주석과 같은 함정).
OPENAI_BASE_URL = (os.getenv("OPENAI_BASE_URL") or "").strip() or "https://api.openai.com/v1"


# Partly AI-generated (Claude)
def _env_int(name: str, default: int) -> int:
    """정수 환경변수. 비었거나 숫자가 아니면 기본값이다(Render 의 빈 변수, 위 주석)."""
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


# 서버 전체의 하루 LLM 요약 호출 상한(db-schema.md A5). 사용자별 상한(30회,
# apps/reports/summary.py)과 함께 `reports_llm_call` 의 오늘 행 수로 센다. 계정을 여러 개
# 만들어도 이 이상은 부르지 않는다. 넘으면 고정 문장(템플릿)으로 나간다. 0 이면 부르지 않는다.
LLM_GLOBAL_DAILY_LIMIT = _env_int("LLM_GLOBAL_DAILY_LIMIT", 100)

# API 요청 기록(db-schema.md A4)과 기록 표의 보존 일수(§9-2). 0 이하면 그 표는 지우지
# 않는다. 오래된 행은 미들웨어가 프로세스마다 하루 한 번, 또는 `manage.py purge_logs` 가 지운다.
API_REQUEST_LOG_ENABLED = (os.getenv("API_REQUEST_LOG_ENABLED") or "1").strip() != "0"
API_REQUEST_LOG_RETENTION_DAYS = _env_int("API_REQUEST_LOG_RETENTION_DAYS", 30)
LLM_CALL_RETENTION_DAYS = _env_int("LLM_CALL_RETENTION_DAYS", 90)
# 로그인하지 않은 요청을 프로세스마다 하루 몇 건까지 남기나(Phase C 리뷰 #2). 전역 요청
# 빈도 제한이 없어서, 상한이 없으면 로그인 없이 보낸 요청으로 공용 DB 를 채울 수 있다.
# 0 이하면 익명 요청은 남기지 않는다. 로그인한 요청에는 상한이 없다. (Partly AI-generated (Claude))
API_REQUEST_LOG_ANON_DAILY_CAP = _env_int("API_REQUEST_LOG_ANON_DAILY_CAP", 2000)

FCM_CREDENTIALS_PATH = os.getenv("FCM_CREDENTIALS_PATH", "")
REDIS_URL = os.getenv("REDIS_URL", "")

# /api/health 가 반환하는 값. 클라이언트가 서버 버전을 확인하는 데 쓴다.
#
# **배포할 때마다 올린다.** 이 값이 고정이면 "새 코드가 떴는지" 를 알 방법이
# 없다. 실제로 그 때문에 막혔다 — 마이그레이션은 적용됐는데 코드는 구버전이라
# INSERT 가 500 나는 상태였고, /api/health 는 200 이고 version 도 그대로여서
# 원인을 좁히는 데 시간이 걸렸다.
#
#   0.1.0  P1 — 고정 규칙 알람
#   0.2.0  P2 — 분포 기반 확신도 알람, 루틴 블록, 경로 보정
#   0.3.0  프로토타입 완성 — 캘린더 가져오기, 주간 리포트·캘리브레이션
#   0.4.0  경로 구간·체크포인트와 버스·지하철 실시간 도착정보
#   0.5.0  장소 검색·정적 지도, 고른 경로의 폴리라인 보존(route_path)
#   0.6.0  집에서 출발하지 않는 일정의 준비 시간 제외, 재계산 throttle,
#          JSON 기본값이 문자열로 들어가던 결함 수정
#   0.7.0  지금 더 빠른 대안 경로를 알람 계획에 함께 담는다(alt_route_*).
#          고른 경로는 바꾸지 않고 앱이 지도에 겹쳐 보여 준다
#   0.8.0  이동 중 현재 위치부터 목적지까지의 최단 경로를 1분마다 다시 계산한다.
#          앱이 백그라운드여도 추적 서비스가 경로를 최신 상태로 유지한다
#   0.9.0  지도 핀치 줌·GPS 재중심·장소 마커/목록 동기화.
#   0.11.0 주간 리포트 줄글 요약·상세 리포트(outcomes)
#   0.12.0 GPS 출발로 전체 준비 시간 학습, 수동 도착 기록, 루틴 수정·밤 학습 뒤
#          경로 조회 없는 알람 재계산, 경로 선택 기본값(preferred_key)
#   0.13.0 지각 이력으로 안전 버퍼 조정, 일정 수정 때 시각·τ만 바뀌면 경로 조회 없이
#          재계산, 카카오·구글 로그인, 일정별 준비 시간 포함 여부(include_prep),
#          로그아웃 때 refresh 취소
#   0.14.0 일정 "안 감" 표시(리포트·학습·알람에서 뺌), 블록 신고 범위 밖 기록 거르기
#          대중교통 후보 3 → 5개(기준별 대표 + 안 겹치는 노선, "최소 도보" 배지),
#          버스 번호만 다른 경로는 한 후보(`member_keys`, 대체 버스별 실시간),
#          준비 시간 학습은 정한 값의 0.5~1.5배 안의 아침·블록 기록만
#   0.14.1 고른 아침을 준비 학습에서 빼는 표시(`prep_learning_excluded_at`)와
#          `manage.py exclude_prep_mornings`
#   0.15.0 이동 예측에 시간대 계수(출근·낮·퇴근·밤)와 사용자별 걷는 속도를 곱한다.
#          둘 다 1.0 에서 n / (n + 5) 만큼 기록 쪽으로 옮긴다. 경로 보정은 시 단위로 나누지 않는다
#   0.16.0 이동 중 지금 경로로 늦으면 더 일찍 닿는 경로를 제안(`routes/live` switch_suggestion),
#          `POST /api/events/{id}/reroute`(이번 이동만, 바꾼 이동은 이동 학습에서 뺌)
#   0.17.0 대중교통 후보 5 → 7개. 느린 경로는 환승 최소 말고는 기준 대표로도 넣지 않고, 남는 칸은
#          첫 차가 아직 없는 경로부터. 배지는 보이는 후보끼리 비교(앱 `RouteMode.TRANSIT` 7)
#   0.18.0 비밀번호 찾기·변경, 이메일 인증(선택), 리포트 요약 LLM 전체 15초 마감, 출발 전 확인
#          (`routes/live` context·스로틀)과 출발 전 바꾸기를 새 경로 기준으로 학습(backend-requests R3)
#   0.18.1 자전거 후보에 `bike_road_percent`(안내 문장으로 추정한 자전거도로 비율, BE-14)
#   0.23.0 알파 테스트 피드백(12-01, docs/iter5/alpha-feedback-server.md): 대중교통 후보 상한 없음
#          (대표 7개 뒤 `extra`), 버퍼 없는 마지막 출발 시각(`last_depart_at`)과 알람 기록 `late_fired`,
#          반복 일정 알람 시각 `scope`(이 일정만 / 이후 일정 모두), 루틴 블록 요일(`weekdays`)
#
# 버전만으로 판별하지 않는 것이 더 확실하다. `scripts/check_deployed.py` 와
# 같은 방식으로 **새 엔드포인트의 404 여부**를 보면 버전을 올리는 것을
# 잊었더라도 드러난다 — 인증이 필요한 경로는 배포됐으면 401, 미배포면 404 다.
APP_VERSION = "0.23.0"
