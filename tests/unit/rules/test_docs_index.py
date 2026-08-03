"""색인이 실제 문서와 같은가.

**낡은 색인은 없는 색인보다 나쁩니다.** 없으면 `ls`를 하지만, 있으면 믿고 그 목록에
없는 문서를 안 읽습니다. 그래서 목록을 손으로 지키지 않고 여기서 대조합니다.

`docs/issues/`는 뺍니다. 이슈마다 폴더가 하나씩 늘어서 색인에 적는 순간 낡습니다.
"""

import re
from pathlib import Path

from tests.paths import DOCS

INDEX = DOCS / "README.md"

_LINK = re.compile(r"\[[^\]]+\]\(([^)#]+)\)")


def _linked_paths() -> set[Path]:
    """색인이 거는 링크 중 이 리포의 파일을 가리키는 것입니다."""
    return {
        (INDEX.parent / target).resolve()
        for target in _LINK.findall(INDEX.read_text(encoding="utf-8"))
        if not target.startswith("http")
    }


def _indexable_docs() -> set[Path]:
    """색인이 담당하는 문서입니다. 이슈 폴더와 색인 자신은 뺍니다."""
    return {
        path.resolve()
        for path in DOCS.rglob("*.md")
        if path != INDEX and "issues" not in path.relative_to(DOCS).parts
    }


def test_모든_문서가_색인에_있다() -> None:
    """색인에 없는 문서는 폴더를 뒤져야만 찾힙니다."""
    assert _indexable_docs() <= _linked_paths()


def test_색인이_없는_파일을_가리키지_않는다() -> None:
    """지워지거나 이름이 바뀐 문서로 가는 링크는 읽는 사람을 빈 자리로 보냅니다."""
    assert all(path.exists() for path in _linked_paths())


_ROW = re.compile(r"^\| \d{4}-\d{2}-\d{2} \| \[[^\]]+\]\(([^)]+)\) \| (\w+) \| (\w+) \|$", re.M)


def _decision_rows() -> dict[Path, tuple[str, str]]:
    """색인의 결정 표에서 `경로 → (scope, status)`를 뽑습니다."""
    return {
        (INDEX.parent / target).resolve(): (scope, status)
        for target, scope, status in _ROW.findall(INDEX.read_text(encoding="utf-8"))
    }


def _frontmatter(path: Path) -> dict[str, str]:
    body = path.read_text(encoding="utf-8").split("---")[1]
    return {
        key.strip(): value.strip()
        for key, _, value in (line.partition(":") for line in body.splitlines())
        if key.strip()
    }


def test_모든_결정이_표에_있다() -> None:
    """ADR 하나가 표에서 빠지면 되돌리는 조건이 있는데 아무도 안 봅니다."""
    assert {p.resolve() for p in (DOCS / "decisions").glob("*.md")} == set(_decision_rows())


def test_표의_scope와_status가_문서와_같다() -> None:
    """**뒤집힌 결정이 표에서 `active`로 남는 것을 막습니다.** 그게 제일 비싼 거짓말입니다."""
    rows = _decision_rows()
    mismatched = []
    for path in sorted((DOCS / "decisions").glob("*.md")):
        front = _frontmatter(path)
        if rows[path.resolve()] != (front["scope"], front["status"]):
            mismatched.append(f"{path.name}: 표 {rows[path.resolve()]} ≠ 문서 {front}")

    assert not mismatched, f"{len(mismatched)}개 결정이 표와 다릅니다: {', '.join(mismatched)}"
