"""계정 시리얼라이저.

back-spec.md 5.1 인증. 요청·응답은 snake_case JSON 이다.
"""

from __future__ import annotations

import math
from datetime import timedelta

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import exceptions, serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer

# 집도 출발지다. 일정의 `origin_*` 과 같은 범위 규칙을 써야 한다.
from apps.events.geo import in_service_area
from apps.common import request_log

from . import login_lock, tokens
from .models import Profile, User

# 앱(`AuthRepository.login`)은 401 에서 이 문구를 그대로 보인다(문자열을 비교하지는 않는다).
# 다른 새 문구와 같은 해요체다(iter4 A3-6). code `authentication_failed` · 본문 모양은 그대로다.
LOGIN_FAILED_MESSAGE = "이메일 또는 비밀번호가 맞지 않아요."


class UserSerializer(serializers.ModelSerializer):
    # Partly AI-generated (Claude) — 설정 화면의 "카카오 연결됨" 과 연결 끊기 가능 여부에 쓴다.
    login_methods = serializers.SerializerMethodField()
    # 이메일 인증(R3-10, 선택). 로그인과 다른 API 는 이 값을 보지 않는다.
    email_verified = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "email", "nickname", "date_joined", "login_methods", "email_verified")
        read_only_fields = fields

    def get_email_verified(self, obj) -> bool:
        return obj.email_verified_at is not None

    def get_login_methods(self, obj) -> list[str]:
        from .social import login_methods

        return login_methods(obj)


class RegisterSerializer(serializers.Serializer):
    """회원가입.

    Figma ⑩ 회원가입 화면의 입력과 1:1로 맞춘다.
    닉네임 / 이메일 / 비밀번호 / 비밀번호 확인 / 약관 동의.
    """

    email = serializers.EmailField()
    nickname = serializers.CharField(max_length=20)
    # trim_whitespace=False — 비밀번호 앞뒤 공백도 사용자가 의도한 문자다.
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    password_confirm = serializers.CharField(write_only=True, trim_whitespace=False)
    terms_agreed = serializers.BooleanField(write_only=True)

    def validate_email(self, value: str) -> str:
        email = value.strip().lower()
        if User.objects.filter(email=email).exists():
            raise serializers.ValidationError("이미 가입된 이메일이에요.")
        return email

    def validate_nickname(self, value: str) -> str:
        nickname = value.strip()
        if not nickname:
            raise serializers.ValidationError("닉네임을 입력해 주세요.")
        return nickname

    def validate_terms_agreed(self, value: bool) -> bool:
        if self.initial_data.get("terms_agreed") is not True:
            raise serializers.ValidationError("약관에 동의해야 가입할 수 있어요.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            # 어느 필드의 문제인지 클라이언트가 알 수 있게 필드에 붙인다.
            raise serializers.ValidationError(
                {"password_confirm": "비밀번호가 일치하지 않아요."}
            )

        try:
            password_validation.validate_password(attrs["password"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        validated_data.pop("password_confirm", None)
        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
            nickname=validated_data["nickname"],
            terms_agreed_at=timezone.now(),
            registration_app_version=request_log.app_version(self.context.get("request")),
        )
        # 프로필은 `signals.create_profile_for_new_user` 가 같은 트랜잭션 안에서
        # 만든다. 여기서 또 만들지 않는다. 시그널로 옮긴 이유는
        # createsuperuser·admin·shell 등 이 경로를 타지 않는 생성에서도 프로필이
        # 보장돼야 하기 때문이다. signals.py 주석에 근거를 적어 두었다.
        return user


class SocialTokenSerializer(serializers.Serializer):
    """소셜 연결. SDK 가 준 ID 토큰만 받는다. (Partly AI-generated (Claude))"""

    # JWT 는 수 KB 다. 끝없이 긴 문자열을 서명 검증까지 보내지 않는다.
    id_token = serializers.CharField(max_length=8192, trim_whitespace=True)


class SocialLoginSerializer(SocialTokenSerializer):
    """소셜 로그인. 새 계정을 만들 때만 약관 동의·닉네임을 본다."""

    terms_agreed = serializers.BooleanField(required=False, default=False)
    nickname = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default=""
    )

    def validate_terms_agreed(self, value: bool) -> bool:
        # 가입과 같다. 문자열 "true" 가 아니라 JSON true 일 때만 동의로 본다.
        return self.initial_data.get("terms_agreed") is True


class PasswordCheckSerializer(serializers.Serializer):
    password = serializers.CharField(
        write_only=True, trim_whitespace=False, allow_blank=True
    )


# Partly AI-generated (Claude)
class LoginFailed(exceptions.AuthenticationFailed):
    """틀린 이메일·비밀번호. 전과 같은 401 `authentication_failed` 에 `details.remaining_attempts` 를 더한다."""

    default_detail = LOGIN_FAILED_MESSAGE

    def __init__(self, remaining: int):
        super().__init__(LOGIN_FAILED_MESSAGE)
        # `common.errors` 가 `details` 에 그대로(숫자로) 싣는다.
        self.extra_details = {"remaining_attempts": remaining}


class AccountLocked(exceptions.APIException):
    """잠긴 이메일. 비밀번호가 맞아도 423 `account_locked` + `Retry-After`.

    429 가 아니라 423 인 이유 — 429 는 이미 스로틀(`throttled`, IP·사용자 단위 "요청이 많음")에 쓴다.
    앱의 다른 화면은 429 를 코드와 관계없이 "요청이 많음" 으로 바꾼다(`AuthRepository.passwordFlowMessage`).
    로그인을 그 규칙에 태우면 잠금 해제 시각이 사라진다. 지금 앱의 로그인은 상태 코드와 관계없이
    `error.message` 를 보이므로 423 도 아래 문구가 그대로 뜬다. 근거는 `docs/iter4/server-login-lock.md`.
    """

    status_code = 423
    default_code = "account_locked"
    default_detail = "비밀번호를 여러 번 틀려서 잠시 로그인할 수 없어요."

    def __init__(self, attempt: login_lock.Attempt):
        now = timezone.now()
        seconds = attempt.retry_after_seconds(now)
        minutes = max(1, math.ceil(seconds / 60))
        super().__init__(
            f"비밀번호를 {login_lock.max_failures()}번 틀려서 로그인할 수 없어요. "
            f"{minutes}분 뒤에 다시 해 주세요. 비밀번호를 재설정하면 바로 풀려요."
        )
        # 초 단위로 올림한다. 내리면 앱이 그 시각에 다시 눌러도 1초 모자라 또 잠김이 뜬다.
        locked_until = attempt.locked_until
        if locked_until.microsecond:
            locked_until = (locked_until + timedelta(seconds=1)).replace(microsecond=0)
        self.wait = seconds  # DRF 가 `Retry-After` 헤더로 싣는다
        self.extra_details = {
            "locked_until": serializers.DateTimeField().to_representation(locked_until),
            "retry_after_seconds": seconds,
        }


class LoginSerializer(TokenObtainPairSerializer):
    """이메일·비밀번호 로그인.

    `USERNAME_FIELD` 가 email 이므로 입력 필드명이 자동으로 `email` 이 된다.
    back-spec 5.1 의 `{email, password}` 와 일치한다.

    기본 응답 `{access, refresh}` 에 `user` 를 더한다. 로그인 직후 클라이언트가
    닉네임을 표시하려고 `/api/auth/me` 를 한 번 더 부르는 왕복을 없앤다.
    """

    default_error_messages = {
        "no_active_account": LOGIN_FAILED_MESSAGE,
    }

    def validate(self, attrs):
        """이메일을 정규화한 뒤 인증한다.

        **가입은 소문자로 저장하는데 로그인은 정규화하지 않았다.**
        `RegisterSerializer.validate_email` 이 `.strip().lower()` 를 하므로
        `New@Example.COM` 으로 가입하면 `new@example.com` 이 저장된다. 그런데
        로그인에서 같은 문자열을 입력하면 조회가 실패해 401 이 났다.

        모바일 키보드가 첫 글자를 대문자로 바꾸는 일이 흔하다. 사용자는
        자기가 쓴 이메일을 그대로 입력했는데 로그인이 안 되는 상태가 된다.
        저장 규칙과 조회 규칙이 같아야 한다.

        비밀번호는 정규화하지 않는다 — 앞뒤 공백도 사용자가 의도한 문자다
        (`RegisterSerializer` 의 `trim_whitespace=False` 와 같은 이유).
        """
        field = self.username_field  # USERNAME_FIELD 가 email 이다
        if isinstance(attrs.get(field), str):
            attrs[field] = login_lock.normalize(attrs[field])

        # 연속 5번 틀리면 15분 잠금(iter4 BE-A3). 시도를 먼저 센 뒤 비밀번호를 본다 — 이유는
        # `login_lock` 문서. 없는 이메일도 같은 길을 탄다(계정이 있는지 드러나지 않게).
        email = attrs[field]
        attempt = login_lock.begin(email)
        if attempt.was_locked:
            raise AccountLocked(attempt)
        try:
            data = super().validate(attrs)
        except exceptions.AuthenticationFailed:
            if attempt.locked_until is not None:
                raise AccountLocked(attempt) from None
            raise LoginFailed(attempt.remaining) from None
        login_lock.succeed(email)
        request_log.bind_authenticated_user(self.context.get("request"), self.user)
        data["user"] = UserSerializer(self.user).data
        return data


class ProfileSerializer(serializers.ModelSerializer):
    """프로필. 집 위치가 알람 계산의 출발지다.

    `home_lat`/`home_lng` 는 짝이다. 하나만 설정하면 좌표가 되지 않으므로
    함께 오거나 함께 비어야 한다.
    """

    has_home = serializers.SerializerMethodField()

    class Meta:
        model = Profile
        fields = (
            "home_lat",
            "home_lng",
            "home_label",
            "has_home",
            "default_tau",
            "onboarding_prep_min",
            "shadow_started_at",
            "timezone",
            # 첫 실행 안내 · 홈 코치마크를 본 시각(iter4 BE-H4). `null` 을 보내면 지운다.
            "intro_seen_at",
            "coachmark_seen_at",
        )
        read_only_fields = ("shadow_started_at",)
        extra_kwargs = {
            "onboarding_prep_min": {"min_value": 5, "max_value": 240},
        }

    def get_has_home(self, obj) -> bool:
        return obj.home_lat is not None and obj.home_lng is not None

    def validate(self, attrs):
        # 집 좌표를 보낸 PATCH 만 본다(BE-H4 리뷰 H4-2). 전에는 안내를 본 시각만 보내도 저장된 집을
        # 다시 검사해서, 예전 규칙으로 국외 집이 저장된 계정은 안내를 닫을 때마다 400 을 받았다.
        # (Partly AI-generated (Claude))
        if "home_lat" not in attrs and "home_lng" not in attrs:
            return attrs

        # 부분 수정이므로 인스턴스의 현재 값과 합쳐서 판단한다.
        lat = attrs.get("home_lat", getattr(self.instance, "home_lat", None))
        lng = attrs.get("home_lng", getattr(self.instance, "home_lng", None))
        if (lat is None) != (lng is None):
            raise serializers.ValidationError(
                {"home_lat": "집 위도와 경도는 함께 설정해야 해요."}
            )

        # **범위 검증이 없었다.** `home_lat=999, home_lng=999` 가 200 으로
        # 저장됐고, 그 값이 `Event.resolve_origin` 을 통해 알람 계산으로 흘러
        # 카카오를 국외(라기보다 불가능한) 좌표로 불렀다. 쿼터를 쓰고 실패한다.
        #
        # 일정의 `origin_*` 과 같은 규칙을 쓴다 — 집도 출발지이므로 다를 이유가 없다.
        if lat is not None and lng is not None:
            if not (-90 <= lat <= 90):
                raise serializers.ValidationError({"home_lat": "위도 범위를 벗어났어요."})
            if not (-180 <= lng <= 180):
                raise serializers.ValidationError({"home_lng": "경도 범위를 벗어났어요."})
            if not in_service_area(lat, lng):
                raise serializers.ValidationError(
                    {"home_lat": "국내 좌표만 집으로 설정할 수 있어요."}
                )
        return attrs

    def update(self, instance, validated_data):
        """보낸 칸만 저장한다(`update_fields`, BE-H4 리뷰 H4-1).

        `ModelSerializer.update` 는 `instance.save()` 로 모든 칸을 쓴다. gunicorn 워커 둘이 같은
        프로필을 거의 동시에 고치면(안내 닫기 PATCH 와 집 변경, 첫 실행 안내와 코치마크 PATCH) 늦게
        끝난 쪽이 먼저 읽은 옛 값으로 다른 칸을 되돌렸다. 행 잠금은 `ProfileView` 가 한다.
        (Partly AI-generated (Claude))
        """
        for name, value in validated_data.items():
            setattr(instance, name, value)
        if validated_data:
            instance.save(update_fields=list(validated_data))
        return instance


class RefreshSerializer(TokenRefreshSerializer):
    """`POST /api/auth/token/refresh`. SimpleJWT 와 같고, 회전한 refresh 를 발급 기록에 남긴다 (N52).

    회전이 꺼져 있으면(기본) 응답에 `refresh` 가 없고 하는 일도 SimpleJWT 와 같다. 켜져 있으면 옛 refresh
    취소와 새 refresh 기록을 한 트랜잭션에서 한다 — 기록하지 못하면 옛것도 취소하지 않는다.
    (Partly AI-generated (Claude))
    """

    def validate(self, attrs):
        with transaction.atomic():
            data = super().validate(attrs)
            if data.get("refresh"):
                tokens.record(data["refresh"])
        return data


class LogoutSerializer(serializers.Serializer):
    """`POST /api/auth/logout` 본문. 로그인 응답의 `refresh` 를 그대로 보낸다."""

    refresh = serializers.CharField(max_length=4096)
