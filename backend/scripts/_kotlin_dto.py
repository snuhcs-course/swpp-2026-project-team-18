"""앱 Kotlin 소스에서 서버와 주고받는 **와이어 이름**을 읽는다.

`check_app_contract.py`(살아 있는 서버 상대)와 `apps/common/tests/test_app_contract.py`(pytest, 카카오를
가짜로 바꾼 서버 상대)가 같이 쓴다. 한쪽만 고치면 두 검사가 서로 다른 앱을 보게 된다.

앱은 Gson 으로 역직렬화한다. JSON 에 없는 필드는 조용히 null 이 되고, 이름이 어긋나도 예외가 나지
않는다. 그래서 "앱이 읽는 이름이 응답에 모두 있는가" 를 따로 확인해야 한다.

(Partly AI-generated (Claude))
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
APP_SRC = REPO / "APP" / "app" / "src" / "main" / "java" / "com" / "swpp" / "wakeup"
REMOTE = APP_SRC / "data" / "remote"

# `@SerializedName("wire") val kotlinName: Type` 과 `val kotlinName: Type` 를 모두 잡는다.
_SERIALIZED = re.compile(r'@SerializedName\(\s*"([^"]+)"\s*\)')
_PROPERTY = re.compile(r"\bva[lr]\s+([A-Za-z_][A-Za-z0-9_]*)\s*:")


def strip_comments(text: str) -> str:
    """블록·행 주석을 지운다. 주석 안의 예시 JSON 이 필드로 잡히면 안 된다."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def source(path: Path) -> str:
    if not path.exists():
        raise SystemExit(f"앱 소스를 찾지 못했다: {path}")
    return strip_comments(path.read_text(encoding="utf-8"))


def dto_wire_names(path: Path, class_name: str) -> list[str]:
    """`data class <class_name>(...)` 의 와이어 이름을 선언 순서대로 돌려준다."""
    text = source(path)

    anchor = re.search(rf"\bdata class\s+{re.escape(class_name)}\s*\(", text)
    if anchor is None:
        raise SystemExit(f"{path.name} 에서 data class {class_name} 를 찾지 못했다.")

    # 여는 괄호부터 짝이 맞는 닫는 괄호까지. 기본값의 `emptyList()` 때문에
    # 단순 검색으로는 끊을 수 없다.
    start = anchor.end() - 1
    depth = 0
    end = start
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    body = text[start + 1 : end]

    names: list[str] = []
    # 파라미터를 최상위 콤마로 나눈다. 기본값 안의 콤마를 피하려고 깊이를 센다.
    depth = 0
    buf: list[str] = []
    chunks: list[str] = []
    for ch in body:
        if ch in "(<[":
            depth += 1
        elif ch in ")>]":
            depth -= 1
        if ch == "," and depth == 0:
            chunks.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        chunks.append("".join(buf))

    for chunk in chunks:
        annotated = _SERIALIZED.search(chunk)
        prop = _PROPERTY.search(chunk)
        if annotated:
            names.append(annotated.group(1))
        elif prop:
            names.append(prop.group(1))
    return names


def literals(path: Path, pattern: str) -> list[str]:
    """DTO 가 아닌 곳에서 읽는 이름. `pattern` 의 첫 묶음을 모두 돌려준다.

    예: 오류 `details` 는 `Map<String, Any?>` 라 DTO 가 없다. 앱이 `details?.get("locked_until")` 로
    읽는 키를 소스에서 뽑아 서버 응답과 맞춘다.
    """
    return re.findall(pattern, source(path))


def missing(expected: list[str], payload: dict, *, ignore: set[str] = frozenset()) -> list[str]:
    """앱이 읽는 이름 중 응답에 없는 것."""
    return [name for name in expected if name not in ignore and name not in payload]
