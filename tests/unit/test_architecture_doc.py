"""`architecture.md`의 배치와 엔드포인트가 실제 코드와 맞는지 봅니다.

이 문서는 넉 달간 첫날 상태로 멈춰 있었습니다. 읽으면 틀리는 문서가 없는 것보다 나쁩니다 —
없으면 코드를 보지만 있으면 믿기 때문입니다.

**파일 목록은 안 봅니다.** 파일 하나 추가에 문서를 고치게 하면 그 규칙이 곧 무시됩니다.
폴더가 생기거나 없어질 때만 걸리게 합니다.
"""

import re
from pathlib import Path

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "design" / "architecture.md"
SRC = ROOT / "src" / "heymoa_ai"

_BRANCH = re.compile(r"^((?:[│ ]   )*)[├└]── ([a-z_]+)/")


def _tree() -> str:
    return DOC.read_text().split("```\nsrc/heymoa_ai/")[1].split("```")[0]


def _documented_dirs() -> set[str]:
    """배치 트리를 `SRC` 기준 상대 경로로 폅니다.

    **basename만 모으면 안 됩니다.** 같은 이름의 폴더가 다른 자리에 생겨도 집합이 안 바뀌어
    문서가 조용히 낡습니다 (PR #70 리뷰 2회차 P2).
    """
    paths: set[str] = set()
    stack: list[str] = []
    for line in _tree().splitlines():
        if not (match := _BRANCH.match(line)):
            continue
        depth = len(match.group(1)) // 4
        stack = [*stack[:depth], match.group(2)]
        paths.add("/".join(stack))
    return paths


def _actual_dirs() -> set[str]:
    return {
        str(p.relative_to(SRC))
        for p in SRC.rglob("*")
        if p.is_dir() and p.name != "__pycache__" and any(p.glob("*.py"))
    }


def test_문서의_폴더가_전부_실재한다() -> None:
    """없어진 폴더가 문서에 남아 있으면 읽는 사람이 없는 자리를 찾습니다."""
    assert _documented_dirs() <= _actual_dirs()


def test_실재하는_폴더가_전부_문서에_있다() -> None:
    """새 폴더가 문서에 없으면 배치 그림이 조용히 낡습니다."""
    assert _actual_dirs() <= _documented_dirs()


def _endpoint_table() -> str:
    return DOC.read_text().split("## 우리가 구현하는 엔드포인트")[1].split("\n## ")[0]


def _documented_routes() -> set[tuple[str, str]]:
    found = re.findall(r"`(GET|POST|PUT|PATCH|DELETE) ([^`]+)`", _endpoint_table())
    return {(method.lower(), path) for method, path in found}


def _actual_routes() -> set[tuple[str, str]]:
    """앱이 실제로 여는 것입니다. lifespan을 안 열어서 DB도 LLM도 안 건드립니다."""
    schema = create_app(Settings()).openapi()
    return {(method, path) for path, operations in schema["paths"].items() for method in operations}


def test_엔드포인트_표가_실제_경로와_같다() -> None:
    """**메서드까지 봅니다.** 경로만 맞추면 `POST`를 `GET`으로 잘못 적어도 안 걸립니다."""
    assert _documented_routes() == _actual_routes()


def test_엔드포인트_표에_미구현이_없다() -> None:
    """넷 다 동작합니다. '미구현'이 남아 있으면 문서가 첫날에 멈춘 신호입니다."""
    assert "미구현" not in _endpoint_table()
