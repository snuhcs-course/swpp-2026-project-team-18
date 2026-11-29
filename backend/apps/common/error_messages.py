"""DRF·Django·simplejwt 의 **기본** 오류 문구를 앱에 보일 해요체로 바꾼다 (P28 · N56 · AT-75).

UAT 에서 라이브러리 기본 한국어 문구가 그대로 앱에 떴다. "자격 인증 데이터가 제공되지 않았습니다.",
"Datetime의 포멧이 잘못되었습니다. 이 형식들 중 한가지를 사용하세요: YYYY-MM-DDThh:mm…" 처럼
합니다체이고 개발 용어가 섞였다. 앱은 `message` 를 그대로 보여 주고 `details` 의 필드별 문구를 그
입력칸 아래에 붙이므로(`ApiClient.parseErrorFields`), 서버가 고쳐 보내야 한다.

## 무엇을 바꾸는가

**라이브러리 기본 문구만** 바꾼다. 문구 하나하나를 그 라이브러리의 원문(영어 msgid)과 비교한다 —
지금 언어(`ko-kr`)로 번역한 원문과 영어 원문 둘 다. `{max_length}` · `%(limit_value)s` 같은 자리는
아무 값이나 받고, 그 값을 새 문구에 다시 넣을 수 있다("40자 이하로 입력해 주세요."). 원문과 다르면
그대로 둔다. 그래서 프로젝트가 직접 쓴 문구("같은 이름의 블록이 이미 있다." 등)는 건드리지 않는다.

`code` 는 바꾸지 않는다. 앱은 `code` 로 분기한다(errors.py). 표는 코드별로 묶어 두었다.

## 새 기본 문구가 생기면

DRF 를 올려 기본 문구가 늘거나 바뀌면 `tests/test_error_messages.py` 의 전수 검사가 실패한다(필드
클래스의 `default_error_messages`, 예외의 `default_detail` 을 모두 훑는다). 이 표에 한 줄을 더한다.

(Partly AI-generated (Claude))
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

from django.utils import translation
from django.utils.translation import gettext, ngettext
from rest_framework.exceptions import ErrorDetail


@dataclass(frozen=True)
class Default:
    """라이브러리 기본 문구 하나와 그 해요체.

    - `source`: 라이브러리 원문(영어 msgid). `{name}`·`%(name)s`·`%d`·`{}` 자리를 그대로 둔다.
    - `polite`: 앱에 보일 문구. 원문의 자리 이름(`{max_length}`)을 쓸 수 있다. `%d`·`{}` 처럼
      이름 없는 자리는 순서대로 `{arg0}`, `{arg1}` 이다.
    - `plural`: `ngettext` 로 고르는 문구의 복수형 원문.
    - `translated`: 원문을 번역하지 않는 문구(DRF 의 JSON 해석 오류 등)는 False.
    """

    code: str
    source: str
    polite: str
    plural: str | None = None
    translated: bool = True


# ---------------------------------------------------------------------------
# 앱에 보일 문구 (해요체 · 개발 용어 없음 · 할 일을 말한다)
# ---------------------------------------------------------------------------
LOGIN_AGAIN = "로그인이 만료됐어요. 다시 로그인해 주세요."
LOGIN_UNREADABLE = "로그인 정보를 읽지 못했어요. 다시 로그인해 주세요."
NOT_FOUND = "찾을 수 없어요. 새로 고친 뒤 다시 시도해 주세요."
UNSUPPORTED = "지원하지 않는 요청이에요. 앱을 최신 버전으로 업데이트해 주세요."
BAD_SHAPE = "보낸 내용의 형식이 맞지 않아요. 앱을 최신 버전으로 업데이트해 주세요."
UNREADABLE = "보낸 내용을 읽지 못했어요. 다시 시도해 주세요."
BAD_VALUE = "값이 올바르지 않아요. 다시 골라 주세요."
NOT_A_NUMBER = "숫자로 입력해 주세요."
GONE_ITEM = "찾을 수 없는 항목이에요. 새로 고친 뒤 다시 골라 주세요."
DUPLICATE = "이미 있는 값이에요. 다른 값을 입력해 주세요."
DUPLICATE_SET = "이미 같은 내용이 있어요. 다른 값을 입력해 주세요."
BAD_CHARACTER = "쓸 수 없는 문자가 들어 있어요. 지우고 다시 입력해 주세요."
NOT_CHOICE = "목록에 있는 값 중에서 골라 주세요."
THROTTLED_SOON = "요청이 너무 잦아요. 잠시 뒤 다시 시도해 주세요."

# 코드별로 묶었다. 같은 코드라도 필드 종류마다 원문이 다르다(`invalid` 는 숫자·날짜·이메일…).
DEFAULTS: tuple[Default, ...] = (
    # --- 인증 · 권한 (401 · 403) ------------------------------------------
    Default("not_authenticated", "Authentication credentials were not provided.",
            "로그인이 필요해요. 다시 로그인해 주세요."),
    Default("authentication_failed", "Incorrect authentication credentials.",
            "로그인 정보가 맞지 않아요. 다시 로그인해 주세요."),
    Default("permission_denied", "You do not have permission to perform this action.",
            "이 작업을 할 권한이 없어요. 로그인한 계정을 확인해 주세요."),
    # simplejwt. 코드(`token_not_valid` 등)는 그대로 나가고 문구만 바뀐다.
    Default("token_not_valid", "Given token not valid for any token type", LOGIN_AGAIN),
    Default("token_not_valid", "Token is invalid or expired", LOGIN_AGAIN),
    Default("token_not_valid", "Token is invalid", LOGIN_AGAIN),
    Default("token_not_valid", "Token is expired", LOGIN_AGAIN),
    Default("token_not_valid", "Token is blacklisted", LOGIN_AGAIN),
    Default("token_not_valid", "Token has no type", LOGIN_AGAIN),
    Default("token_not_valid", "Token has wrong type", LOGIN_AGAIN),
    Default("token_not_valid", "Token has no id", LOGIN_AGAIN),
    Default("token_not_valid", "Token has no '{}' claim", LOGIN_AGAIN),
    Default("token_not_valid", "Token '{}' claim has expired", LOGIN_AGAIN),
    Default("token_not_valid", "Token contained no recognizable user identification",
            LOGIN_UNREADABLE),
    Default("bad_authorization_header",
            "Authorization header must contain two space-delimited values", LOGIN_UNREADABLE),
    Default("user_not_found", "User not found", "계정을 찾을 수 없어요. 다시 로그인해 주세요."),
    Default("user_inactive", "User is inactive", "사용할 수 없는 계정이에요. 문의하기로 알려 주세요."),
    Default("password_changed", "The user's password has been changed.",
            "비밀번호가 바뀌었어요. 다시 로그인해 주세요."),
    Default("no_active_account", "No active account found with the given credentials",
            "이메일 또는 비밀번호가 맞지 않아요."),
    # --- 요청 자체 (404 · 405 · 406 · 415 · 400 parse) ---------------------
    Default("not_found", "Not found.", NOT_FOUND),
    # Django `get_object_or_404`. 번역하지 않는 문구이고 모델 이름이 들어 있다.
    Default("not_found", "No %s matches the given query.", NOT_FOUND, translated=False),
    Default("not_found", "No %(verbose_name)s found matching the query", NOT_FOUND),
    Default("method_not_allowed", 'Method "{method}" not allowed.', UNSUPPORTED),
    Default("not_acceptable", "Could not satisfy the request Accept header.", UNSUPPORTED),
    Default("unsupported_media_type", 'Unsupported media type "{media_type}" in request.',
            UNSUPPORTED),
    Default("parse_error", "Malformed request.", UNREADABLE),
    Default("parse_error", "JSON parse error - %s", UNREADABLE, translated=False),
    Default("parse_error", "Multipart form parse error - %s", UNREADABLE, translated=False),
    Default("parse_error",
            "FileUpload parse error - none of upload handlers can handle the stream",
            UNREADABLE, translated=False),
    # --- 그 밖의 예외 기본값 ------------------------------------------------
    Default("invalid", "Invalid input.", "입력한 내용을 다시 확인해 주세요."),
    Default("error", "A server error occurred.",
            "서버에 문제가 생겨 처리하지 못했어요. 잠시 뒤 다시 시도해 주세요."),
    # --- 필드: 빠짐 · 비어 있음 ---------------------------------------------
    Default("required", "This field is required.", "꼭 입력해 주세요."),
    Default("required", "No file was submitted.", "파일을 넣어 주세요."),
    Default("null", "This field may not be null.", "비워 둘 수 없어요. 값을 입력해 주세요."),
    Default("null", "This field cannot be null.", "비워 둘 수 없어요. 값을 입력해 주세요."),
    Default("blank", "This field may not be blank.", "비워 둘 수 없어요. 내용을 입력해 주세요."),
    Default("blank", "This field cannot be blank.", "비워 둘 수 없어요. 내용을 입력해 주세요."),
    Default("empty", "This list may not be empty.", "하나 이상 넣어 주세요."),
    Default("empty", "This selection may not be empty.", "하나 이상 골라 주세요."),
    Default("empty", "This dictionary may not be empty.", "하나 이상 넣어 주세요."),
    Default("empty", "The submitted file is empty.", "빈 파일이에요. 다른 파일을 넣어 주세요."),
    # --- 필드: 형식 (`invalid`) ---------------------------------------------
    Default("invalid", "Not a valid string.", "글자로 입력해 주세요."),
    Default("invalid", "A valid integer is required.", NOT_A_NUMBER),
    Default("invalid", "A valid biginteger is required.", NOT_A_NUMBER),
    Default("invalid", "A valid number is required.", NOT_A_NUMBER),
    Default("invalid", "Must be a valid boolean.", "예 또는 아니요 중에서 골라 주세요."),
    Default("invalid", "Enter a valid email address.", "이메일 주소를 올바르게 입력해 주세요."),
    Default("invalid", "Enter a valid URL.", "웹 주소를 올바르게 입력해 주세요."),
    Default("invalid", "Enter a valid IPv4 or IPv6 address.", "주소를 올바르게 입력해 주세요."),
    Default("invalid", "Must be a valid UUID.", BAD_VALUE),
    Default("invalid", "Invalid value.", BAD_VALUE),
    Default("invalid", "Enter a valid value.", "값이 올바르지 않아요. 다시 입력해 주세요."),
    Default("invalid", "Value must be valid JSON.", BAD_SHAPE),
    Default("invalid", "This value does not match the required pattern.",
            "형식이 맞지 않아요. 다시 입력해 주세요."),
    Default("invalid",
            'Enter a valid "slug" consisting of letters, numbers, underscores or hyphens.',
            "영문, 숫자, 밑줄(_), 하이픈(-)만 쓸 수 있어요. 다시 입력해 주세요."),
    Default("invalid_unicode",
            'Enter a valid "slug" consisting of Unicode letters, numbers, underscores, or hyphens.',
            "글자, 숫자, 밑줄(_), 하이픈(-)만 쓸 수 있어요. 다시 입력해 주세요."),
    Default("invalid", "Invalid data. Expected a dictionary, but got {datatype}.", BAD_SHAPE),
    Default("invalid",
            "The submitted data was not a file. Check the encoding type on the form.",
            "파일을 다시 넣어 주세요."),
    Default("invalid", "Datetime has wrong format. Use one of these formats instead: {format}.",
            "날짜와 시간 형식이 맞지 않아요. 다시 골라 주세요."),
    Default("invalid", "Date has wrong format. Use one of these formats instead: {format}.",
            "날짜 형식이 맞지 않아요. 다시 골라 주세요."),
    Default("invalid", "Time has wrong format. Use one of these formats instead: {format}.",
            "시간 형식이 맞지 않아요. 다시 골라 주세요."),
    Default("invalid", "Duration has wrong format. Use one of these formats instead: {format}.",
            "기간 형식이 맞지 않아요. 다시 입력해 주세요."),
    Default("date", "Expected a datetime but got a date.", "시간까지 함께 골라 주세요."),
    Default("datetime", "Expected a date but got a datetime.", "날짜만 골라 주세요."),
    Default("make_aware", 'Invalid datetime for the timezone "{timezone}".',
            "그 시각은 쓸 수 없어요. 다른 시각을 골라 주세요."),
    Default("overflow", "Datetime value out of range.", "날짜가 너무 멀어요. 다른 날짜를 골라 주세요."),
    Default("overflow", "Integer value too large to convert to float",
            "숫자가 너무 커요. 더 작은 값을 입력해 주세요."),
    Default("overflow", "The number of days must be between {min_days} and {max_days}.",
            "기간은 {min_days}일에서 {max_days}일 사이로 입력해 주세요."),
    Default("invalid_image",
            "Upload a valid image. The file you uploaded was either not an image or a corrupted image.",
            "이미지 파일을 다시 넣어 주세요."),
    Default("no_name", "No filename could be determined.", "파일 이름을 알 수 없어요. 다른 파일을 넣어 주세요."),
    # --- 필드: 고르기 · 목록 --------------------------------------------------
    Default("invalid_choice", '"{input}" is not a valid choice.', NOT_CHOICE),
    Default("invalid_choice", '"{input}" is not a valid path choice.', NOT_CHOICE),
    Default("invalid_choice", "Value %(value)r is not a valid choice.", NOT_CHOICE),
    Default("not_a_list", 'Expected a list of items but got type "{input_type}".', BAD_SHAPE),
    Default("not_a_dict", 'Expected a dictionary of items but got type "{input_type}".', BAD_SHAPE),
    # --- 필드: 길이 · 범위 ----------------------------------------------------
    Default("max_length", "Ensure this field has no more than {max_length} characters.",
            "{max_length}자 이하로 입력해 주세요."),
    Default("min_length", "Ensure this field has at least {min_length} characters.",
            "{min_length}자 이상 입력해 주세요."),
    Default("max_length", "Ensure this field has no more than {max_length} elements.",
            "{max_length}개까지 넣을 수 있어요."),
    Default("min_length", "Ensure this field has at least {min_length} elements.",
            "{min_length}개 이상 넣어 주세요."),
    Default("max_length", "Ensure this filename has at most {max_length} characters (it has {length}).",
            "파일 이름을 {max_length}자 이하로 줄여 주세요."),
    Default("max_length",
            "Ensure this value has at most %(limit_value)d character (it has %(show_value)d).",
            "{limit_value}자 이하로 입력해 주세요.",
            plural="Ensure this value has at most %(limit_value)d characters (it has %(show_value)d)."),
    Default("min_length",
            "Ensure this value has at least %(limit_value)d character (it has %(show_value)d).",
            "{limit_value}자 이상 입력해 주세요.",
            plural="Ensure this value has at least %(limit_value)d characters (it has %(show_value)d)."),
    Default("max_value", "Ensure this value is less than or equal to {max_value}.",
            "{max_value} 이하로 입력해 주세요."),
    Default("min_value", "Ensure this value is greater than or equal to {min_value}.",
            "{min_value} 이상으로 입력해 주세요."),
    Default("max_value", "Ensure this value is less than or equal to %(limit_value)s.",
            "{limit_value} 이하로 입력해 주세요."),
    Default("min_value", "Ensure this value is greater than or equal to %(limit_value)s.",
            "{limit_value} 이상으로 입력해 주세요."),
    Default("max_string_length", "String value too large.", "숫자가 너무 길어요. 더 짧게 입력해 주세요."),
    Default("max_digits", "Ensure that there are no more than {max_digits} digits in total.",
            "숫자는 {max_digits}자리까지 입력할 수 있어요."),
    Default("max_decimal_places",
            "Ensure that there are no more than {max_decimal_places} decimal places.",
            "소수점 아래는 {max_decimal_places}자리까지 입력할 수 있어요."),
    Default("max_whole_digits",
            "Ensure that there are no more than {max_whole_digits} digits before the decimal point.",
            "소수점 앞은 {max_whole_digits}자리까지 입력할 수 있어요."),
    # --- 필드: 문자 -----------------------------------------------------------
    Default("null_characters_not_allowed", "Null characters are not allowed.", BAD_CHARACTER),
    Default("surrogate_characters_not_allowed",
            "Surrogate characters are not allowed: U+{code_point:X}.", BAD_CHARACTER),
    # --- 관계 (`does_not_exist` · `incorrect_type`) --------------------------
    Default("does_not_exist", 'Invalid pk "{pk_value}" - object does not exist.', GONE_ITEM),
    Default("does_not_exist", "Object with {slug_name}={value} does not exist.", GONE_ITEM),
    Default("does_not_exist", "Invalid hyperlink - Object does not exist.", GONE_ITEM),
    Default("no_match", "Invalid hyperlink - No URL match.", GONE_ITEM),
    Default("incorrect_match", "Invalid hyperlink - Incorrect URL match.", GONE_ITEM),
    Default("incorrect_type", "Incorrect type. Expected pk value, received {data_type}.", BAD_VALUE),
    Default("incorrect_type", "Incorrect type. Expected URL string, received {data_type}.", BAD_VALUE),
    # --- 중복 (`unique`) ------------------------------------------------------
    Default("unique", "This field must be unique.", DUPLICATE),
    # ModelSerializer 가 모델 필드의 `unique` 문구에 모델·필드 이름을 넣어 쓴다.
    Default("unique", "%(model_name)s with this %(field_label)s already exists.", DUPLICATE),
    Default("unique", "The fields {field_names} must make a unique set.", DUPLICATE_SET),
    Default("unique", "%(model_name)s with this %(field_labels)s already exists.", DUPLICATE_SET),
    Default("unique", 'This field must be unique for the "{date_field}" date.', DUPLICATE),
    Default("unique", 'This field must be unique for the "{date_field}" month.', DUPLICATE),
    Default("unique", 'This field must be unique for the "{date_field}" year.', DUPLICATE),
    # --- 비밀번호 검증기(Django) ----------------------------------------------
    Default("password_too_short",
            "This password is too short. It must contain at least %d character.",
            "비밀번호를 {arg0}자 이상으로 만들어 주세요.",
            plural="This password is too short. It must contain at least %d characters."),
    Default("password_too_common", "This password is too common.",
            "너무 흔한 비밀번호예요. 다른 비밀번호를 써 주세요."),
    Default("password_entirely_numeric", "This password is entirely numeric.",
            "숫자만으로는 만들 수 없어요. 영문을 함께 넣어 주세요."),
    Default("password_too_similar", "The password is too similar to the %(verbose_name)s.",
            "다른 정보와 너무 비슷해요. 다른 비밀번호를 써 주세요."),
)


# ---------------------------------------------------------------------------
# 원문 → 정규식
# ---------------------------------------------------------------------------
# `{name}` · `{name:X}` · `{}` (str.format), `%(name)s` · `%(name)r` · `%d` (% 서식).
_PLACEHOLDER = re.compile(r"\{(\w*)(?:[:!][^}]*)?\}|%\((\w+)\)[sdrif]|%[sdrif]")


def _pattern(template: str) -> re.Pattern[str]:
    """원문의 자리를 이름 붙은 묶음으로 바꾼 정규식. 이름 없는 자리는 `arg0`, `arg1`…"""
    parts: list[str] = []
    seen: set[str] = set()
    position = 0
    unnamed = 0
    for match in _PLACEHOLDER.finditer(template):
        parts.append(re.escape(template[position : match.start()]))
        name = match.group(1) or match.group(2)
        if not name:
            name = f"arg{unnamed}"
            unnamed += 1
        if name in seen:
            parts.append(".+?")
        else:
            seen.add(name)
            parts.append(f"(?P<{name}>.+?)")
        position = match.end()
    parts.append(re.escape(template[position:]))
    return re.compile("".join(parts), re.S)


def _templates(entry: Default) -> set[str]:
    """비교할 원문들. 영어 원문과 지금 언어로 번역한 것. 번역 끝의 공백은 뗀다."""
    sources = [entry.source] + ([entry.plural] if entry.plural else [])
    found = {s.strip() for s in sources}
    if entry.translated:
        if entry.plural:
            for n in (1, 2, 5):
                found.add(ngettext(entry.source, entry.plural, n).strip())
        else:
            found.add(gettext(entry.source).strip())
    return found


@lru_cache(maxsize=8)
def _compiled(language: str | None) -> tuple[dict[str, Default], tuple[tuple[re.Pattern[str], Default], ...]]:
    """언어별로 한 번만 만든다. 자리가 없는 문구는 사전으로, 있는 문구는 정규식으로 찾는다."""
    exact: dict[str, Default] = {}
    patterns: list[tuple[re.Pattern[str], Default]] = []
    for entry in DEFAULTS:
        for template in _templates(entry):
            if _PLACEHOLDER.search(template):
                patterns.append((_pattern(template), entry))
            else:
                exact.setdefault(template, entry)
    return exact, tuple(patterns)


def match_default(text: str) -> tuple[Default, dict[str, str]] | None:
    """`text` 가 라이브러리 기본 문구이면 그 항목과 자리 값. 아니면 None."""
    stripped = str(text).strip()
    exact, patterns = _compiled(translation.get_language())
    if stripped in exact:
        return exact[stripped], {}
    for pattern, entry in patterns:
        found = pattern.fullmatch(stripped)
        if found:
            return entry, found.groupdict()
    return None


def polite_text(text: str) -> str:
    """기본 문구면 해요체로, 아니면(프로젝트가 쓴 문구) 그대로 돌려준다."""
    matched = match_default(text)
    if matched is None:
        return text
    entry, values = matched
    try:
        return entry.polite.format(**values)
    except (KeyError, IndexError, ValueError):
        # 번역이 자리를 빠뜨린 경우. 오류 응답을 만들다 죽지 않는다 — 원문을 그대로 낸다.
        return text


def polite_detail(detail):
    """DRF 오류 `detail`(문자열 · 목록 · 사전, 중첩 가능)의 기본 문구만 바꾼다.

    바꾼 문구도 `ErrorDetail` 로 두어 `code` 를 잃지 않는다. 사전의 키(필드 이름)는 그대로다.
    """
    if isinstance(detail, dict):
        return {key: polite_detail(value) for key, value in detail.items()}
    if isinstance(detail, (list, tuple)):
        return [polite_detail(value) for value in detail]
    if isinstance(detail, str):
        polite = polite_text(detail)
        if polite == detail:
            return detail
        return ErrorDetail(polite, code=getattr(detail, "code", None))
    return detail


def _throttle_defaults() -> set[str]:
    from rest_framework.exceptions import Throttled

    return {str(Throttled.default_detail).strip(), "Request was throttled."}


def polite_throttled(text: str, wait: float | None) -> str:
    """429 문구. 기본 문구("요청이 제한되었습니다. 3588 초 후에 사용 가능합니다.")일 때만 바꾼다.

    앱의 다른 화면이 쓰는 "요청이 너무 잦아요. 잠시 뒤 다시 시도해 주세요" 와 같은 말로, 기다릴
    시간을 분(1분 미만이면 초) 단위로 붙인다. 정확한 초는 `Retry-After` 헤더에 그대로 있다.
    """
    stripped = str(text).strip()
    if not any(stripped == base or stripped.startswith(base + " ") for base in _throttle_defaults()):
        return text
    if wait is None:
        return THROTTLED_SOON
    seconds = max(1, math.ceil(wait))
    if seconds < 60:
        return f"요청이 너무 잦아요. {seconds}초 뒤 다시 시도해 주세요."
    return f"요청이 너무 잦아요. {math.ceil(seconds / 60)}분 뒤 다시 시도해 주세요."
