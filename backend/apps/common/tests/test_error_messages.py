# Partly AI-generated (Claude)
"""라이브러리 기본 오류 문구의 해요체 (P28 · N56 · AT-75). 표는 `apps/common/error_messages.py`.

- 전수 검사: DRF 필드·검증기·예외, simplejwt, Django 검증기의 기본 문구가 **모두** 해요체로 나온다.
  DRF 를 올려 새 기본 문구가 생기면 여기서 실패한다(표에 한 줄 더할 것).
- 실제 경로: 401 · 404 · 405 · 415 · 400(형식 · 필드) · 429 응답의 `message`·`details`.
- 프로젝트가 직접 쓴 문구와 `code` 는 그대로다.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.contrib.auth import password_validation
from django.core import validators as django_validators
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models
from django.http import Http404
from django.utils import translation
from rest_framework import exceptions, fields, relations, serializers
from rest_framework import validators as drf_validators
from rest_framework.test import APIClient

from apps.common import error_messages
from apps.common.error_messages import DEFAULTS, polite_detail, polite_text, polite_throttled
from apps.common.errors import FALLBACK_MESSAGE, api_exception_handler

# 해요체가 아닌 끝맺음·명령형. "해 주세요" 의 "세요" 는 괜찮고 "하세요"·"입력하세요" 는 안 된다.
NOT_POLITE = re.compile(r"(습니다|입니다|합니다|됩니다|십시오|하세요|하시오|한다\.|이다\.|없다\.)")
LATIN = re.compile(r"[A-Za-z]")


def assert_polite(text: str, *, source: str = "") -> None:
    where = f" (원문: {source!r})" if source else ""
    assert text.endswith("요.") or text.endswith("요"), f"해요체로 끝나지 않는다: {text!r}{where}"
    assert not NOT_POLITE.search(text), f"합니다체·한다체가 섞였다: {text!r}{where}"
    assert not LATIN.search(text), f"개발 용어(영문)가 섞였다: {text!r}{where}"


class _Sample(dict):
    """원문 자리에 넣을 아무 값. `{code_point:X}` 처럼 서식이 붙은 자리도 받도록 정수다."""

    def __missing__(self, key):
        return 7


def _fill(template: str) -> str:
    text = template.format_map(_Sample()) if "{" in template else template
    if "%(" in text:
        text = text % _Sample()
    return text


def _walk(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _walk(sub)


def _drf_field_messages() -> list[tuple[str, object]]:
    """DRF 필드 클래스(직렬화기 · 관계 필드 포함)의 기본 문구 전부. 프로젝트 필드는 뺀다."""
    assert serializers and relations  # 하위 클래스를 등록하려고 불러 둔다.
    found: dict[str, tuple[str, object]] = {}
    for cls in [fields.Field, *_walk(fields.Field)]:
        for klass in cls.__mro__:
            if not klass.__module__.startswith("rest_framework"):
                continue
            for code, message in klass.__dict__.get("default_error_messages", {}).items():
                with translation.override("en"):
                    key = str(message)
                found.setdefault(key, (code, message))
    assert len(found) >= 50, f"DRF 필드 문구를 {len(found)}개밖에 못 찾았다"  # 훑기가 실제로 돌았다
    return list(found.values())


def _drf_validator_messages() -> list[object]:
    return [
        drf_validators.UniqueValidator.message,
        drf_validators.UniqueTogetherValidator.message,
        drf_validators.UniqueTogetherValidator.missing_message,
        drf_validators.ProhibitSurrogateCharactersValidator.message,
        drf_validators.UniqueForDateValidator.message,
        drf_validators.UniqueForMonthValidator.message,
        drf_validators.UniqueForYearValidator.message,
    ]


def _drf_exception_classes() -> list[type[exceptions.APIException]]:
    found = []
    for name in dir(exceptions):
        obj = getattr(exceptions, name)
        if isinstance(obj, type) and issubclass(obj, exceptions.APIException):
            found.append(obj)
    return found


# simplejwt 소스의 `_("…")` 중 설정 오류처럼 응답으로 나가지 않는 것. 모두 `TokenError("Token is
# invalid or expired")` 로 바뀌거나 서버 시작 때 터진다.
SIMPLEJWT_INTERNAL = {
    "Cannot create token with no type or lifetime",
    "Unrecognized algorithm type '{}'",
    "You must have cryptography installed to use {}.",
    "Invalid algorithm specified",
    "Unrecognized type '{}', 'leeway' must be of type int, float or timedelta.",
}


def _simplejwt_messages() -> list[str]:
    import rest_framework_simplejwt

    root = Path(rest_framework_simplejwt.__file__).parent
    found: set[str] = set()
    for name in ("authentication.py", "tokens.py", "exceptions.py", "serializers.py", "backends.py"):
        source = (root / name).read_text(encoding="utf-8")
        found.update(re.findall(r'_\(\s*"([^"]+)"\s*\)', source))
    return sorted(found - SIMPLEJWT_INTERNAL)


# ---------------------------------------------------------------------------
# 표 자체
# ---------------------------------------------------------------------------


class TestTable:
    @pytest.mark.parametrize("entry", DEFAULTS, ids=lambda e: f"{e.code}:{e.source[:30]}")
    def test_every_polite_message_is_haeyo_without_developer_terms(self, entry):
        assert_polite(entry.polite.format_map(_Sample()), source=entry.source)

    @pytest.mark.parametrize("entry", DEFAULTS, ids=lambda e: f"{e.code}:{e.source[:30]}")
    def test_polite_uses_only_the_slots_of_its_source(self, entry):
        """`{max_length}` 처럼 새 문구가 쓰는 자리는 원문(과 그 번역)에 있어야 한다."""
        wanted = set(re.findall(r"\{(\w+)\}", entry.polite))
        for template in error_messages._templates(entry):
            slots = set(error_messages._pattern(template).groupindex)
            assert wanted <= slots, f"{template!r} 에 {wanted - slots} 자리가 없다"

    def test_no_source_is_listed_twice(self):
        sources = [entry.source for entry in DEFAULTS]
        assert len(sources) == len(set(sources))


# ---------------------------------------------------------------------------
# 전수 검사 — 라이브러리 기본 문구가 모두 해요체로 나온다
# ---------------------------------------------------------------------------


class TestEveryLibraryDefaultComesOutPolite:
    @pytest.mark.parametrize("language", ["ko-kr", "en"])
    def test_drf_field_defaults(self, language):
        with translation.override(language):
            for code, message in _drf_field_messages():
                text = _fill(str(message))
                assert_polite(polite_text(text), source=f"{code}: {text}")

    @pytest.mark.parametrize("language", ["ko-kr", "en"])
    def test_drf_validator_defaults(self, language):
        with translation.override(language):
            for message in _drf_validator_messages():
                text = _fill(str(message))
                assert_polite(polite_text(text), source=text)

    @pytest.mark.parametrize("language", ["ko-kr", "en"])
    def test_drf_exception_defaults(self, language):
        with translation.override(language):
            for cls in _drf_exception_classes():
                text = _fill(str(cls.default_detail))
                if cls is exceptions.Throttled:
                    text = polite_throttled(text, None)
                assert_polite(polite_text(text), source=f"{cls.__name__}: {text}")

    @pytest.mark.parametrize("language", ["ko-kr", "en"])
    def test_simplejwt_defaults(self, language):
        messages = _simplejwt_messages()
        assert "Given token not valid for any token type" in messages  # 소스를 실제로 읽었다
        with translation.override(language):
            for msgid in messages:
                text = translation.gettext(msgid).replace("{}", "exp")
                assert_polite(polite_text(text), source=msgid)

    def test_django_validators_and_model_field_defaults(self):
        cases = [
            (django_validators.EmailValidator(), "nope"),
            (django_validators.URLValidator(), "nope"),
            (django_validators.MaxValueValidator(100), 101),
            (django_validators.MinValueValidator(0), -1),
            (django_validators.MaxLengthValidator(3), "abcd"),
            (django_validators.MinLengthValidator(3), "a"),
            (django_validators.RegexValidator(r"^a$"), "b"),
            (django_validators.ProhibitNullCharactersValidator(), "a\x00"),
        ]
        for validator, value in cases:
            with pytest.raises(DjangoValidationError) as raised:
                validator(value)
            for message in raised.value.messages:
                assert_polite(polite_text(message), source=message)

        field = models.CharField("이메일", max_length=10, unique=True, choices=[("a", "A")])
        for code in ("null", "blank", "unique", "invalid_choice"):
            message = str(field.error_messages[code])
            text = message % {"model_name": "사용자", "field_label": "이메일", "value": "'x'"}
            assert_polite(polite_text(text), source=message)

    def test_django_password_validators(self):
        class Someone:
            email = "junha@example.com"
            _meta = type("Meta", (), {"get_field": staticmethod(
                lambda name: type("F", (), {"verbose_name": "이메일"})()
            )})()

        cases = [
            (password_validation.MinimumLengthValidator(8), "ab1"),
            (password_validation.CommonPasswordValidator(), "password"),
            (password_validation.NumericPasswordValidator(), "12345678"),
            (password_validation.UserAttributeSimilarityValidator(["email"]), "junha@example.com"),
        ]
        for validator, password in cases:
            with pytest.raises(DjangoValidationError) as raised:
                validator.validate(password, Someone())
            for message in raised.value.messages:
                assert_polite(polite_text(message), source=message)


# ---------------------------------------------------------------------------
# 대표 문구 — UAT 에서 본 것과 자주 나가는 것
# ---------------------------------------------------------------------------


class TestMapping:
    @pytest.mark.parametrize(
        ("library", "polite"),
        [
            ("자격 인증 데이터가 제공되지 않았습니다.", "로그인이 필요해요. 다시 로그인해 주세요."),
            (
                "Datetime의 포멧이 잘못되었습니다. 이 형식들 중 한가지를 사용하세요: "
                "YYYY-MM-DDThh:mm[:ss[.uuuuuu]][+HH:MM|-HH:MM|Z].",
                "날짜와 시간 형식이 맞지 않아요. 다시 골라 주세요.",
            ),
            ("이 필드는 필수 항목입니다.", "꼭 입력해 주세요."),
            ("이 필드는 null일 수 없습니다.", "비워 둘 수 없어요. 값을 입력해 주세요."),
            ("이 필드는 blank일 수 없습니다.", "비워 둘 수 없어요. 내용을 입력해 주세요."),
            ("이 필드의 글자 수가 40 이하인지 확인하세요.", "40자 이하로 입력해 주세요."),
            ("이 값이 1보다 크거나 같은지 확인하세요.", "1 이상으로 입력해 주세요."),
            ("이 값이 240보다 작거나 같은지 확인하세요.", "240 이하로 입력해 주세요."),
            ("유효한 정수를 입력하세요.", "숫자로 입력해 주세요."),
            ('"zzz"은 유효하지 않은 선택입니다.', "목록에 있는 값 중에서 골라 주세요."),
            (
                '유효하지 않은 pk "99" - 객체가 존재하지 않습니다.',
                "찾을 수 없는 항목이에요. 새로 고친 뒤 다시 골라 주세요.",
            ),
            ("이 필드는 반드시 고유해야 합니다.", "이미 있는 값이에요. 다른 값을 입력해 주세요."),
            ("사용자의 이메일은/는 이미 존재합니다.", "이미 있는 값이에요. 다른 값을 입력해 주세요."),
            ("이 비밀번호는 너무 짧습니다. 최소 8자 이상이어야 합니다.", "비밀번호를 8자 이상으로 만들어 주세요."),
            ("너무 흔히 사용되는 비밀번호입니다.", "너무 흔한 비밀번호예요. 다른 비밀번호를 써 주세요."),
            ("Given token not valid for any token type", "로그인이 만료됐어요. 다시 로그인해 주세요."),
            ("No Event matches the given query.", "찾을 수 없어요. 새로 고친 뒤 다시 시도해 주세요."),
            (
                "JSON parse error - Expecting value: line 1 column 1 (char 0)",
                "보낸 내용을 읽지 못했어요. 다시 시도해 주세요.",
            ),
            # 영어로 나와도(언어가 바뀌어도) 같다.
            ("This field is required.", "꼭 입력해 주세요."),
            ("Ensure this field has no more than 40 characters.", "40자 이하로 입력해 주세요."),
        ],
    )
    def test_library_default_becomes_polite(self, library, polite):
        with translation.override("ko-kr"):
            assert polite_text(library) == polite

    def test_translation_trailing_space_is_ignored(self):
        # Django 번역 "null 문자는 사용할 수 없습니다. " 는 끝에 공백이 있다.
        assert polite_text("null 문자는 사용할 수 없습니다. ") == error_messages.BAD_CHARACTER

    @pytest.mark.parametrize(
        ("wait", "polite"),
        [
            (None, "요청이 너무 잦아요. 잠시 뒤 다시 시도해 주세요."),
            (12.2, "요청이 너무 잦아요. 13초 뒤 다시 시도해 주세요."),
            (3588, "요청이 너무 잦아요. 60분 뒤 다시 시도해 주세요."),
            (61, "요청이 너무 잦아요. 2분 뒤 다시 시도해 주세요."),
        ],
    )
    def test_throttled_says_how_long_to_wait(self, wait, polite):
        exc = exceptions.Throttled(wait=wait)
        assert polite_throttled(str(exc.detail), exc.wait) == polite


# ---------------------------------------------------------------------------
# 프로젝트 문구는 그대로
# ---------------------------------------------------------------------------


class TestCustomMessagesAreUntouched:
    @pytest.mark.parametrize(
        "custom",
        [
            "같은 이름의 블록이 이미 있다.",
            "일정을 찾을 수 없다.",
            "문의 내용을 적어 주세요",
            "이름을 입력해 주세요.",
            "이메일 또는 비밀번호가 맞지 않아요.",
            FALLBACK_MESSAGE,
            "client_request_id 는 영문·숫자·-·_ 8~64자여야 한다.",
            # 기본 문구와 비슷하지만 다르다 — 원문과 정확히 같을 때만 바꾼다.
            "이 필드는 필수 항목입니다. 다시 확인해 주세요.",
            "This field is required for recurring events.",
        ],
    )
    def test_project_message_passes_through(self, custom):
        assert polite_text(custom) == custom

    def test_custom_message_with_a_default_code_is_untouched(self):
        """`code` 가 기본 코드(`required`)여도 문구가 프로젝트 것이면 그대로다."""
        detail = {"message": [exceptions.ErrorDetail("문의 내용을 적어 주세요", code="required")]}
        assert polite_detail(detail) == detail

    def test_nested_details_keep_keys_and_codes(self):
        detail = {
            "events": [{"start_at": [exceptions.ErrorDetail("이 필드는 필수 항목입니다.", code="required")]}],
            "name": [exceptions.ErrorDetail("같은 이름의 블록이 이미 있다.", code="invalid")],
        }
        polite = polite_detail(detail)
        assert polite["events"][0]["start_at"] == ["꼭 입력해 주세요."]
        assert polite["events"][0]["start_at"][0].code == "required"
        assert polite["name"] == ["같은 이름의 블록이 이미 있다."]

    def test_custom_throttle_text_is_untouched(self):
        assert polite_throttled("잠깐 쉬어 갈게요.", 30) == "잠깐 쉬어 갈게요."


# ---------------------------------------------------------------------------
# 핸들러 — code 는 그대로, message·details 만 바뀐다
# ---------------------------------------------------------------------------


def handle(exc):
    response = api_exception_handler(exc, {"view": None, "request": None})
    return response.status_code, response.data["error"]


class TestHandler:
    @pytest.mark.parametrize(
        ("exc", "status", "code", "message"),
        [
            (exceptions.NotAuthenticated(), 401, "not_authenticated", "로그인이 필요해요. 다시 로그인해 주세요."),
            (exceptions.AuthenticationFailed(), 401, "authentication_failed", "로그인 정보가 맞지 않아요. 다시 로그인해 주세요."),
            (exceptions.PermissionDenied(), 403, "permission_denied", "이 작업을 할 권한이 없어요. 로그인한 계정을 확인해 주세요."),
            (exceptions.NotFound(), 404, "not_found", error_messages.NOT_FOUND),
            (exceptions.MethodNotAllowed("DELETE"), 405, "method_not_allowed", error_messages.UNSUPPORTED),
            (exceptions.NotAcceptable(), 406, "not_acceptable", error_messages.UNSUPPORTED),
            (exceptions.UnsupportedMediaType("text/plain"), 415, "unsupported_media_type", error_messages.UNSUPPORTED),
            (exceptions.ParseError(), 400, "parse_error", error_messages.UNREADABLE),
            (exceptions.Throttled(wait=3588), 429, "throttled", "요청이 너무 잦아요. 60분 뒤 다시 시도해 주세요."),
            # Django 예외는 `detail` 이 없다. 문구는 DRF 가 바꿔 주는 예외의 것, code 는 전처럼 `error`.
            (Http404(), 404, "error", error_messages.NOT_FOUND),
            (Http404("No Event matches the given query."), 404, "error", error_messages.NOT_FOUND),
        ],
    )
    def test_default_exception(self, exc, status, code, message):
        assert handle(exc) == (status, {"code": code, "message": message, "details": {}})

    def test_bare_validation_error_keeps_its_list_shape(self):
        assert handle(exceptions.ValidationError()) == (
            400,
            {
                "code": "invalid",
                "message": "입력한 내용을 다시 확인해 주세요.",
                "details": {"errors": ["입력한 내용을 다시 확인해 주세요."]},
            },
        )

    def test_simplejwt_invalid_token_keeps_its_code_and_shape(self):
        from rest_framework_simplejwt.exceptions import InvalidToken

        status, error = handle(
            InvalidToken(
                {
                    "detail": "Given token not valid for any token type",
                    "messages": [
                        {"token_class": "AccessToken", "token_type": "access",
                         "message": "Token is invalid or expired"}
                    ],
                }
            )
        )
        assert status == 401
        assert error["code"] == "token_not_valid"
        assert error["message"] == error_messages.LOGIN_AGAIN
        assert error["details"]["detail"] == error_messages.LOGIN_AGAIN
        assert error["details"]["code"] == "token_not_valid"
        assert error["details"]["messages"] == [
            {"token_class": "AccessToken", "token_type": "access", "message": error_messages.LOGIN_AGAIN}
        ]

    def test_custom_detail_and_extra_details_are_kept(self):
        exc = exceptions.ValidationError({"name": ["같은 이름의 블록이 이미 있다."]})
        exc.extra_details = {"remaining_attempts": 2}
        assert handle(exc) == (
            400,
            {
                "code": "invalid",
                "message": "같은 이름의 블록이 이미 있다.",
                "details": {"name": ["같은 이름의 블록이 이미 있다."], "remaining_attempts": 2},
            },
        )

    def test_custom_not_found_text_is_kept(self):
        assert handle(exceptions.NotFound("일정을 찾을 수 없다."))[1]["message"] == "일정을 찾을 수 없다."

    def test_real_field_errors_from_a_serializer(self):
        class Probe(serializers.Serializer):
            title = serializers.CharField(max_length=5)
            short = serializers.CharField(min_length=3)
            blank = serializers.CharField()
            nullable = serializers.CharField()
            missing = serializers.CharField()
            count = serializers.IntegerField(min_value=1, max_value=10)
            big = serializers.IntegerField(max_value=10)
            ratio = serializers.FloatField()
            amount = serializers.DecimalField(max_digits=4, decimal_places=1)
            flag = serializers.BooleanField()
            when = serializers.DateTimeField()
            day = serializers.DateField()
            at = serializers.TimeField()
            kind = serializers.ChoiceField(choices=["a", "b"])
            email = serializers.EmailField()
            items = serializers.ListField(child=serializers.IntegerField(), min_length=1)
            tags = serializers.ListField(max_length=1)
            uid = serializers.UUIDField()

        data = {
            "title": "toolong", "short": "a", "blank": "", "nullable": None, "count": 0,
            "big": 11, "ratio": "x", "amount": "123.45", "flag": "maybe", "when": "nope",
            "day": "2026-13-40", "at": "25:99", "kind": "z", "email": "x", "items": [],
            "tags": [1, 2], "uid": "x",
        }
        probe = Probe(data=data)
        assert not probe.is_valid()
        status, error = handle(exceptions.ValidationError(probe.errors))
        assert status == 400 and error["code"] == "invalid"
        assert set(error["details"]) == set(data) | {"missing"}
        for field, messages in error["details"].items():
            for message in messages:
                assert_polite(message, source=field)
        assert error["details"]["title"] == ["5자 이하로 입력해 주세요."]
        assert error["details"]["short"] == ["3자 이상 입력해 주세요."]
        assert error["details"]["missing"] == ["꼭 입력해 주세요."]
        assert error["details"]["count"] == ["1 이상으로 입력해 주세요."]
        assert error["details"]["big"] == ["10 이하로 입력해 주세요."]
        assert error["details"]["when"] == ["날짜와 시간 형식이 맞지 않아요. 다시 골라 주세요."]
        assert error["details"]["tags"] == ["1개까지 넣을 수 있어요."]
        assert error["message"] == "5자 이하로 입력해 주세요."


@pytest.mark.django_db
class TestModelSerializerDefaults:
    def test_unique_and_related_defaults(self, django_user_model):
        existing = django_user_model.objects.create_user(email="taken@example.com", password="x")

        class UserProbe(serializers.ModelSerializer):
            class Meta:
                model = django_user_model
                fields = ["email"]

        class RelationProbe(serializers.Serializer):
            owner = serializers.PrimaryKeyRelatedField(queryset=django_user_model.objects.all())

        unique = UserProbe(data={"email": "taken@example.com"})
        assert not unique.is_valid()
        assert polite_detail(unique.errors)["email"] == [error_messages.DUPLICATE]

        gone = RelationProbe(data={"owner": existing.pk + 1000})
        assert not gone.is_valid()
        assert polite_detail(gone.errors)["owner"] == [error_messages.GONE_ITEM]

        wrong = RelationProbe(data={"owner": ["x"]})
        assert not wrong.is_valid()
        assert polite_detail(wrong.errors)["owner"] == [error_messages.BAD_VALUE]


# ---------------------------------------------------------------------------
# 실제 HTTP 경로
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.integration
class TestOverHttp:
    @pytest.fixture
    def user(self, django_user_model):
        return django_user_model.objects.create_user(email="polite@example.com", password="x")

    @pytest.fixture
    def authed(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_missing_and_bad_tokens(self):
        client = APIClient()
        error = client.get("/api/events").json()["error"]
        assert error == {"code": "not_authenticated", "message": "로그인이 필요해요. 다시 로그인해 주세요.", "details": {}}

        error = client.get("/api/events", HTTP_AUTHORIZATION="Bearer abc").json()["error"]
        assert error["code"] == "token_not_valid"
        assert error["message"] == error_messages.LOGIN_AGAIN
        assert error["details"]["code"] == "token_not_valid"
        assert error["details"]["messages"][0]["token_class"] == "AccessToken"
        assert error["details"]["messages"][0]["message"] == error_messages.LOGIN_AGAIN

        error = client.post("/api/auth/token/refresh", {"refresh": "abc"}, format="json").json()["error"]
        assert error["code"] == "token_not_valid"
        assert error["message"] == error_messages.LOGIN_AGAIN

    def test_request_level_errors(self, authed):
        res = authed.get("/api/events/999999")
        assert (res.status_code, res.json()["error"]["code"]) == (404, "error")
        assert res.json()["error"]["message"] == error_messages.NOT_FOUND

        res = authed.delete("/api/events")
        assert (res.status_code, res.json()["error"]["code"]) == (405, "method_not_allowed")
        assert res.json()["error"]["message"] == error_messages.UNSUPPORTED

        res = authed.post("/api/events", "x", content_type="text/plain")
        assert (res.status_code, res.json()["error"]["code"]) == (415, "unsupported_media_type")
        assert res.json()["error"]["message"] == error_messages.UNSUPPORTED

        res = authed.post("/api/events", "{bad", content_type="application/json")
        assert (res.status_code, res.json()["error"]["code"]) == (400, "parse_error")
        assert res.json()["error"]["message"] == error_messages.UNREADABLE

    def test_field_errors_on_event_and_block_forms(self, authed):
        error = authed.post("/api/events", {"start_at": "nope", "title": ""}, format="json").json()["error"]
        assert error["code"] == "invalid"
        assert error["details"]["title"] == ["비워 둘 수 없어요. 내용을 입력해 주세요."]
        assert error["details"]["start_at"] == ["날짜와 시간 형식이 맞지 않아요. 다시 골라 주세요."]
        assert error["message"] == "비워 둘 수 없어요. 내용을 입력해 주세요."

        error = authed.post(
            "/api/routines/blocks",
            {"name": "x" * 200, "default_min_minutes": "a", "drop_cost": "zzz"},
            format="json",
        ).json()["error"]
        assert error["details"]["name"] == ["40자 이하로 입력해 주세요."]
        assert error["details"]["default_min_minutes"] == ["숫자로 입력해 주세요."]
        assert error["details"]["default_max_minutes"] == ["꼭 입력해 주세요."]
        assert error["details"]["drop_cost"] == ["목록에 있는 값 중에서 골라 주세요."]

    def test_project_messages_are_untouched_over_http(self, authed):
        body = {"name": "샤워", "default_min_minutes": 5, "default_max_minutes": 10}
        assert authed.post("/api/routines/blocks", body, format="json").status_code == 201
        error = authed.post("/api/routines/blocks", body, format="json").json()["error"]
        # 서버 문구 자체는 해요체로 바뀌었다(N56, 8a6cca7). 처리기는 그 문구를 고치지 않고 그대로 낸다.
        assert error["details"]["name"] == ["같은 이름의 블록이 이미 있어요."]

        # 문의하기는 `blank` 에 자기 문구를 단다. 기본 문구 표가 덮어쓰지 않는다.
        error = authed.post(
            "/api/support/inquiries", {"message": "", "reply_email": ""}, format="json"
        ).json()["error"]
        assert error["details"]["message"] == ["문의 내용을 적어 주세요"]
        assert error["details"]["reply_email"] == ["답 받을 이메일을 적어 주세요"]

    def test_password_check_messages_are_polite(self):
        res = APIClient().post("/api/auth/password/check", {"password": "password1"}, format="json")
        assert res.status_code == 200
        assert res.json()["messages"] == ["너무 흔한 비밀번호예요. 다른 비밀번호를 써 주세요."]
