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

PROSE_LIMIT = 1.0
"""설명 줄 ÷ 코드 줄입니다. 규칙이 "코드보다 많으면"이라 1.0입니다."""

PROSE_FLOOR = 20
"""이 아래는 안 봅니다. 필드 선언만 있는 파일은 비율이 항상 넘습니다."""

DOCSTRING_LIMIT = 10
"""모듈 docstring의 줄 수입니다.

**비율로는 안 잡히는 것을 잡습니다.** 코드 45줄짜리 모듈에 ASCII 그림과 예산 계산과
나중에 튜닝하는 방법이 20줄로 들어 있어도 비율은 0.44입니다. 그건 `docs/`의 몫입니다.
"""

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


def _prose_lines(path: Path) -> tuple[int, int]:
    """설명 줄과 코드 줄. docstring과 `#` 주석이 설명입니다."""
    source = path.read_text()
    lines = source.splitlines()
    docstrings = _docstring_lines(ast.parse(source))
    prose = code = 0
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            continue
        if i in docstrings or stripped.startswith("#"):
            prose += 1
        else:
            code += 1
    return prose, code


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


OLD_PACKAGE = "heymoa_ai/"
"""옛 패키지는 제거 예정입니다. 새로 쓰지 않는 코드에 산문 규칙을 뒤늦게 걸지 않습니다."""

ALLOWED_PROSE: dict[str, str] = {}
"""설명이 코드보다 많아도 되는 파일입니다. 지금은 없습니다."""


@pytest.mark.parametrize("path", MODULES, ids=IDS)
def test_설명이_코드보다_많지_않다(path: Path) -> None:
    """설명이 코드보다 길면 그건 주석이 아니라 문서입니다."""
    module = str(path.relative_to(SRC))
    prose, code = _prose_lines(path)
    if code < PROSE_FLOOR or module.startswith(OLD_PACKAGE) or module in ALLOWED_PROSE:
        return

    assert prose / code <= PROSE_LIMIT, (
        f"{module}의 설명이 {prose}줄, 코드가 {code}줄입니다.\n"
        "설명을 줄이거나 docs로 옮기세요. 정말 필요하면 ALLOWED_PROSE에 이유를 적어 주세요."
    )


@pytest.mark.parametrize("path", MODULES, ids=IDS)
def test_모듈_설명이_길지_않다(path: Path) -> None:
    """모듈 docstring이 길면 설계 메모입니다. 근거는 `docs/`로, 경위는 git으로 보냅니다."""
    module = str(path.relative_to(SRC))
    if module.startswith(OLD_PACKAGE):
        return
    doc = ast.get_docstring(ast.parse(path.read_text()), clean=False)
    size = len(doc.strip().splitlines()) if doc else 0

    assert size <= DOCSTRING_LIMIT, (
        f"{module}의 모듈 설명이 {size}줄입니다 (상한 {DOCSTRING_LIMIT}줄).\n"
        "무엇을 하는 모듈인지만 남기고 근거는 docs로 옮기세요."
    )
