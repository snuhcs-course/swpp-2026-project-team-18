# Partly AI-generated (Claude)
"""서버가 직접 쓴 사용자 문구가 해요체인지 훑는다(iter5 N56 후속).

프레임워크 기본 문구는 `test_polite_defaults.py` 가 본다. 이 파일은 **서버 코드의 문자열**을 본다 —
`ValidationError("제목을 입력해야 한다.")`, `default_detail = "없는 종류다."` 같은 것이 앱 화면(칸 아래 줄,
빨간 줄, 대화상자)에 그대로 나간다. 그런 문구가 해라체("…다.", "…할 것.")나 합니다체("…니다")로 돌아오면
실패한다.

## 무엇을 훑는가

`apps/` 아래 파이썬 파일의 문자열 리터럴(f-string 포함, 이어 붙인 것은 하나로). 빼는 것:

- 독스트링과 혼자 선 문자열, 주석(파서가 이미 뺀다)
- 로그(`logger.info(...)` 등) · `warnings.warn` 인자, `help_text` · `verbose_name` 인자(관리 화면)
- 내부 예외(`ValueError` · `TypeError` · `RuntimeError` · `AssertionError` · `ImproperlyConfigured`) 인자 — 500 으로
  가고 문구는 나가지 않는다(`errors.SERVER_ERROR_MESSAGE`)
- 관리 화면 · 관리 명령 · 시스템 검사(`admin.py` · `management/` · `checks.py`), 테스트 · 마이그레이션
- 앱에 나가지 않는 글: LLM 지시문(`reports/summary.py` 의 프롬프트는 모델에게 주는 말이다), 팀 메일
  (`support/notify.py`)

명사형 이름표("경로 조회 실패", "일정 장소 없음")는 문장이 아니라서 걸리지 않는다.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

APPS = Path(__file__).resolve().parents[2]

# 해라체 · 합니다체 문장 끝. "보다 " 같은 조사는 마침표가 없어서 걸리지 않는다.
# "없는 태그다: {key}" 처럼 마침표 대신 콜론 뒤에 값이 붙는 문장도 같은 끝으로 본다.
NOT_POLITE = re.compile(r"(?<!요)다[.:](\s|$)|니다|할 것\.(\s|$)")

SKIP_PARTS = {"tests", "migrations", "management", "__pycache__"}
SKIP_NAMES = {"admin.py", "checks.py"}
# `prediction/evaluation.py` 는 관리 명령(eval_learning_baseline)만 쓰는 개발자용 오류다.
SKIP_FILES = {"reports/summary.py", "support/notify.py", "prediction/evaluation.py"}
LOG_CALLS = {"debug", "info", "warning", "error", "exception", "critical", "log", "warn"}
INTERNAL_ERRORS = {"ValueError", "TypeError", "RuntimeError", "AssertionError", "ImproperlyConfigured",
                   "KeyError", "LookupError"}
ADMIN_KEYWORDS = {"help_text", "verbose_name", "verbose_name_plural", "help"}


def _files():
    for path in sorted(APPS.rglob("*.py")):
        rel = path.relative_to(APPS)
        if SKIP_PARTS & set(rel.parts) or rel.name in SKIP_NAMES or rel.as_posix() in SKIP_FILES:
            continue
        yield rel.as_posix(), path


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _text(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) else "{}" for part in node.values
        )
    return None


def server_strings() -> list[tuple[str, int, str]]:
    """(파일, 줄, 문구). 위에서 뺀 것을 뺀 서버 문자열 전부."""
    found = []
    for rel, path in _files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        ignored: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr) and _text(node.value) is not None:
                ignored.add(id(node.value))  # 독스트링 · 혼자 선 문자열
            elif isinstance(node, ast.Call) and _call_name(node) in LOG_CALLS | INTERNAL_ERRORS:
                ignored.update(id(sub) for sub in ast.walk(node))
            elif isinstance(node, ast.keyword) and node.arg in ADMIN_KEYWORDS:
                ignored.update(id(sub) for sub in ast.walk(node.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                ignored.update(id(part) for part in node.values)  # 조각은 f-string 하나로 본다
        for node in ast.walk(tree):
            text = _text(node)
            if text is None or id(node) in ignored or not re.search(r"[가-힣]", text):
                continue
            found.append((rel, node.lineno, text))
    return found


def test_the_rule():
    for bad in ("제목을 입력해야 한다.", "없는 종류다.", "코드가 만료됐다. 다시 요청할 것.",
                "다시 시도할 것.", "불러왔습니다.", "한 번에 {}건까지 보낼 수 있다.", "없는 태그다: {}"):
        assert NOT_POLITE.search(bad), bad
    for good in ("제목을 입력해 주세요.", "없는 종류예요.", "다음 주에는 지금보다 ", "경로 조회 실패",
                 "일정 장소 없음", "코드가 만료됐어요. 다시 요청해 주세요.", "다음",
                 "없는 종류예요: {}"):
        assert not NOT_POLITE.search(good), good


def test_the_sweep_sees_user_messages():
    """훑기가 비어서 통과하지 않게, 앱에 나가는 문구가 모였는지 먼저 본다."""
    texts = {text for _, _, text in server_strings()}
    assert "이메일 또는 비밀번호가 맞지 않아요." in texts  # accounts/serializers.py
    assert "제목을 입력해 주세요." in texts  # events/serializers.py
    assert "없는 종류예요." in texts  # events/tags.py
    assert any(text.startswith("한 번에 {}건까지") for text in texts)  # f-string
    assert len(texts) > 150


def test_server_messages_are_polite():
    bad = [f"{rel}:{line}: {text!r}" for rel, line, text in server_strings() if NOT_POLITE.search(text)]
    assert not bad, "해요체가 아닌 서버 문구가 있어요:\n" + "\n".join(bad)
