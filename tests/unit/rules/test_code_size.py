"""`writing-code` 규칙의 쪼개는 선을 검사로 만듭니다.

문서에만 있으면 아무도 안 잽니다. 실제로 이 레포는 `compose`가 59줄, `_events`가 36줄이
될 때까지 아무 신호도 없었습니다 (APP-296).

**예외를 금지하지 않습니다.** 규칙 자체가 "쪼개거나, 왜 안 쪼갰는지를 남긴다"입니다.
남기는 자리를 아래 `ALLOWED`로 정해서, 넘긴 것이 판단이었는지 방치였는지가 보이게 합니다.
이제 선을 안 넘는데 남아 있는 면제는 `test_면제_목록이_낡지_않았다`가 알려 줍니다.

세는 방법은 규칙과 같습니다 — **주석과 docstring을 뺀 코드 줄**입니다. 설명을 늘려서
선을 넘기는 일이 없게 하려는 것입니다.
"""

import ast
from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest

from tests.paths import SRC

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

LINEAR_ISSUES = "heymoa/infrastructure/tools/linear/issues.py"

ALLOWED_FUNCTIONS: dict[str, str] = {
    f"{LINEAR_ISSUES}::build_create_issue": "여섯 인자의 기본값이 곧 계약입니다. 쪼개면 인자와 그 판정이 갈라집니다",
    f"{LINEAR_ISSUES}::build_update_issue": "같은 이유입니다. GraphQL 호출은 이미 external로 나갔습니다",
}

ALLOWED_FILES: dict[str, str] = {}
"""**키는 `src` 기준 상대 경로입니다.** 파일명만으로 걸면 다른 폴더의 같은 이름까지
면제됩니다 — `providers/` 아래 이름은 연동 이름이라 다른 곳에서 겹치기 쉽습니다."""

ALLOWED_PROSE: dict[str, str] = {}
"""설명이 코드보다 많아도 되는 파일입니다. 지금은 없습니다."""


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


def _long_functions(modules: Iterable[Path], root: Path) -> list[str]:
    over: list[str] = []
    for path in modules:
        module = str(path.relative_to(root))
        _, functions = _measure(path)
        over += [
            f"{module}::{name} ({size}줄)"
            for name, size in functions
            if size > FUNCTION_LIMIT and f"{module}::{name}" not in ALLOWED_FUNCTIONS
        ]
    return over


def _long_files(modules: Iterable[Path], root: Path) -> list[str]:
    over: list[str] = []
    for path in modules:
        module = str(path.relative_to(root))
        size, _ = _measure(path)
        if size > FILE_LIMIT and module not in ALLOWED_FILES:
            over.append(f"{module} ({size}줄)")
    return over


def _prose_heavy(modules: Iterable[Path], root: Path) -> list[str]:
    over: list[str] = []
    for path in modules:
        module = str(path.relative_to(root))
        prose, code = _prose_lines(path)
        if code < PROSE_FLOOR or module in ALLOWED_PROSE:
            continue
        if prose / code > PROSE_LIMIT:
            over.append(f"{module} (설명 {prose}줄, 코드 {code}줄)")
    return over


def _long_docstrings(modules: Iterable[Path], root: Path) -> list[str]:
    over: list[str] = []
    for path in modules:
        doc = ast.get_docstring(ast.parse(path.read_text()), clean=False)
        size = len(doc.strip().splitlines()) if doc else 0
        if size > DOCSTRING_LIMIT:
            over.append(f"{str(path.relative_to(root))} ({size}줄)")
    return over


def _stale_exemptions(
    modules: Iterable[Path],
    root: Path,
    functions: Mapping[str, str],
    files: Mapping[str, str],
    prose: Mapping[str, str],
) -> list[str]:
    """지금은 선을 안 넘는데 면제 목록에 남아 있는 키입니다."""
    long_functions: set[str] = set()
    long_files: set[str] = set()
    heavy: set[str] = set()
    for path in modules:
        module = str(path.relative_to(root))
        size, found = _measure(path)
        long_functions |= {f"{module}::{n}" for n, s in found if s > FUNCTION_LIMIT}
        if size > FILE_LIMIT:
            long_files.add(module)
        prose_lines, code = _prose_lines(path)
        if code >= PROSE_FLOOR and prose_lines / code > PROSE_LIMIT:
            heavy.add(module)
    return (
        [k for k in functions if k not in long_functions]
        + [k for k in files if k not in long_files]
        + [k for k in prose if k not in heavy]
    )


def test_함수가_쪼개는_선을_넘지_않는다() -> None:
    over = _long_functions(MODULES, SRC)
    assert not over, (
        f"{len(over)}개 함수가 {FUNCTION_LIMIT}줄을 넘었습니다: {', '.join(over)}\n"
        "쪼개거나, 왜 안 쪼갰는지를 이 파일의 ALLOWED_FUNCTIONS에 한 줄로 적어 주세요."
    )


def test_파일이_쪼개는_선을_넘지_않는다() -> None:
    over = _long_files(MODULES, SRC)
    assert not over, (
        f"{len(over)}개 파일이 {FILE_LIMIT}줄을 넘었습니다: {', '.join(over)}\n"
        "쪼개거나, 왜 안 쪼갰는지를 이 파일의 ALLOWED_FILES에 한 줄로 적어 주세요."
    )


def test_설명이_코드보다_많지_않다() -> None:
    """설명이 코드보다 길면 그건 주석이 아니라 문서입니다."""
    over = _prose_heavy(MODULES, SRC)
    assert not over, (
        f"{len(over)}개 파일의 설명이 코드보다 많습니다: {', '.join(over)}\n"
        "설명을 줄이거나 docs로 옮기세요. 정말 필요하면 ALLOWED_PROSE에 이유를 적어 주세요."
    )


def test_모듈_설명이_길지_않다() -> None:
    """모듈 docstring이 길면 설계 메모입니다. 근거는 `docs/`로, 경위는 git으로 보냅니다."""
    over = _long_docstrings(MODULES, SRC)
    assert not over, (
        f"{len(over)}개 모듈의 설명이 {DOCSTRING_LIMIT}줄을 넘었습니다: {', '.join(over)}\n"
        "무엇을 하는 모듈인지만 남기고 근거는 docs로 옮기세요."
    )


def test_면제_목록이_낡지_않았다() -> None:
    """면제가 방치를 감추지 않게, 이제 선을 안 넘는 키를 알려 줍니다."""
    stale = _stale_exemptions(MODULES, SRC, ALLOWED_FUNCTIONS, ALLOWED_FILES, ALLOWED_PROSE)
    assert not stale, (
        f"{len(stale)}개 면제가 낡았습니다: {', '.join(stale)}\n"
        "이제 선을 안 넘으니 면제 목록에서 지워 주세요."
    )


def _module_with_long_function(root: Path, name: str) -> Path:
    """`FUNCTION_LIMIT`을 한 줄 넘기는 함수가 든 모듈을 만듭니다."""
    body = "\n".join(f"    x{i} = {i}" for i in range(FUNCTION_LIMIT + 1))
    path = root / f"{name}.py"
    path.write_text(f"def 긴_함수() -> None:\n{body}\n", encoding="utf-8")
    return path


def test_긴_함수를_잡는다(tmp_path: Path) -> None:
    """검사가 통과하는 상태에서도 정말 잡는지는 위반을 넣어 봐야 압니다."""
    path = _module_with_long_function(tmp_path, "하나")
    assert _long_functions([path], tmp_path) == ["하나.py::긴_함수 (31줄)"]


def test_위반이_둘이면_둘_다_모은다(tmp_path: Path) -> None:
    """첫 위반에서 멈추면 나머지가 안 보입니다."""
    paths = [_module_with_long_function(tmp_path, n) for n in ("하나", "둘")]
    assert len(_long_functions(paths, tmp_path)) == 2


def test_낡은_면제를_잡는다(tmp_path: Path) -> None:
    """이제 선을 안 넘는데 면제에 남아 있는 키입니다."""
    path = tmp_path / "짧다.py"
    path.write_text("def 짧은_함수() -> None:\n    pass\n", encoding="utf-8")
    stale = _stale_exemptions([path], tmp_path, {"짧다.py::짧은_함수": "옛날 사유"}, {}, {})
    assert stale == ["짧다.py::짧은_함수"]


def test_낡은_면제를_파일과_설명에서도_잡는다(tmp_path: Path) -> None:
    """낡은 면제의 나머지 두 갈래입니다. 함수만 재면 파일·설명 면제가 영영 안 걸립니다."""
    path = tmp_path / "짧다.py"
    path.write_text("def 짧은_함수() -> None:\n    pass\n", encoding="utf-8")
    stale = _stale_exemptions(
        [path], tmp_path, {}, {"짧다.py": "옛날 사유"}, {"짧다.py": "옛날 사유"}
    )
    assert stale == ["짧다.py", "짧다.py"]


def test_실패_메시지가_위반_개수를_앞에_적는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """검사를 하나로 접은 뒤에는 `1 failed`가 규모를 감춥니다. 개수가 메시지에 있어야 합니다.

    검사 함수를 직접 불러서 목록을 정말 메시지에 담는지까지 봅니다.
    """
    paths = [_module_with_long_function(tmp_path, name) for name in ("하나", "둘")]
    monkeypatch.setitem(globals(), "MODULES", paths)
    monkeypatch.setitem(globals(), "SRC", tmp_path)

    with pytest.raises(
        AssertionError,
        match=rf"^2개 함수가 {FUNCTION_LIMIT}줄을 넘었습니다: 하나\.py::긴_함수 \(31줄\), 둘\.py::긴_함수",
    ):
        test_함수가_쪼개는_선을_넘지_않는다()
