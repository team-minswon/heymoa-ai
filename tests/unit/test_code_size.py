"""`writing-code` 규칙의 쪼개는 선을 검사로 만듭니다.

문서에만 있으면 아무도 안 잽니다. 실제로 이 레포는 `compose`가 59줄, `_events`가 36줄이
될 때까지 아무 신호도 없었습니다 (APP-296).

**예외를 금지하지 않습니다.** 규칙 자체가 "쪼개거나, 왜 안 쪼갰는지를 남긴다"입니다.
남기는 자리를 아래 `ALLOWED`로 정해서, 넘긴 것이 판단이었는지 방치였는지가 보이게 합니다.

세는 방법은 규칙과 같습니다 — **주석과 docstring을 뺀 코드 줄**입니다. 설명을 늘려서
선을 넘기는 일이 없게 하려는 것입니다.
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"

FUNCTION_LIMIT = 30
FILE_LIMIT = 250

LINEAR = "heymoa_ai/chat/adapters/tools/providers/linear.py"
LINEAR_ISSUES = "heymoa/infrastructure/tools/linear/issues.py"

ALLOWED_FUNCTIONS: dict[str, str] = {
    f"{LINEAR}::build_create_issue": "길이의 대부분이 도구 선언 서명과 인자 딕셔너리입니다",
    f"{LINEAR}::build_update_issue": "같은 이유입니다. 쪼개면 인자와 그 판정이 갈라집니다",
    f"{LINEAR_ISSUES}::build_create_issue": "여섯 인자의 기본값이 곧 계약입니다. 쪼개면 인자와 그 판정이 갈라집니다",
    f"{LINEAR_ISSUES}::build_update_issue": "같은 이유입니다. GraphQL 호출은 이미 external로 나갔습니다",
}

ALLOWED_FILES: dict[str, str] = {
    LINEAR: "70줄이 GraphQL 문서이고, 쿼리와 렌더 함수는 항상 같이 바뀝니다 (파일 상단 참고)",
}
"""**키는 `src` 기준 상대 경로입니다.** 파일명만으로 걸면 다른 폴더의 같은 이름까지
면제됩니다 — `providers/` 아래 이름은 연동 이름이라 다른 곳에서 겹치기 쉽습니다."""


def _code_lines(
    node: ast.FunctionDef | ast.AsyncFunctionDef, lines: list[str], docstrings: set[int]
) -> int:
    start = node.body[0].lineno
    end = node.end_lineno or start
    return sum(
        1
        for i in range(start, end + 1)
        if i not in docstrings and lines[i - 1].strip() and not lines[i - 1].strip().startswith("#")
    )


def _docstring_lines(tree: ast.AST) -> set[int]:
    """docstring은 코드 줄에서 뺍니다. 문자열 상수 표현식만 셉니다."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                found.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return found


def _measure(path: Path) -> tuple[int, list[tuple[str, int]]]:
    source = path.read_text()
    tree = ast.parse(source)
    lines = source.splitlines()
    docstrings = _docstring_lines(tree)
    file_size = sum(
        1
        for i, line in enumerate(lines, 1)
        if i not in docstrings and line.strip() and not line.strip().startswith("#")
    )
    functions = [
        (node.name, _code_lines(node, lines, docstrings))
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    return file_size, functions


MODULES = sorted(SRC.rglob("*.py"))
IDS = [str(p.relative_to(SRC)) for p in MODULES]


@pytest.mark.parametrize("path", MODULES, ids=IDS)
def test_함수가_쪼개는_선을_넘지_않는다(path: Path) -> None:
    module = str(path.relative_to(SRC))
    _, functions = _measure(path)
    over = [
        f"{name} ({size}줄)"
        for name, size in functions
        if size > FUNCTION_LIMIT and f"{module}::{name}" not in ALLOWED_FUNCTIONS
    ]
    assert not over, (
        f"{module}의 함수가 {FUNCTION_LIMIT}줄을 넘었습니다: {', '.join(over)}\n"
        "쪼개거나, 왜 안 쪼갰는지를 이 파일의 ALLOWED_FUNCTIONS에 한 줄로 적어 주세요."
    )


@pytest.mark.parametrize("path", MODULES, ids=IDS)
def test_파일이_쪼개는_선을_넘지_않는다(path: Path) -> None:
    module = str(path.relative_to(SRC))
    size, _ = _measure(path)
    assert size <= FILE_LIMIT or module in ALLOWED_FILES, (
        f"{module}이 {size}줄로 {FILE_LIMIT}줄을 넘었습니다.\n"
        "쪼개거나, 왜 안 쪼갰는지를 이 파일의 ALLOWED_FILES에 한 줄로 적어 주세요."
    )
