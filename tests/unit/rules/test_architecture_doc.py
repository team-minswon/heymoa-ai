"""`architecture.md`의 배치와 엔드포인트가 실제 코드와 맞는지 봅니다.

이 문서는 넉 달간 첫날 상태로 멈춰 있었습니다. 읽으면 틀리는 문서가 없는 것보다 나쁩니다 —
없으면 코드를 보지만 있으면 믿기 때문입니다.

**파일 목록은 안 봅니다.** 파일 하나 추가에 문서를 고치게 하면 그 규칙이 곧 무시됩니다.
폴더가 생기거나 없어질 때만 걸리게 합니다.
"""

import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from heymoa.presentation.app import create_app
from tests.paths import DOCS
from tests.paths import SRC as SRC_ROOT

DOC = DOCS / "design" / "architecture.md"
SRC = SRC_ROOT / "heymoa"

_BRANCH = re.compile(r"^((?:[│ ]   )*)[├└]── ([a-z0-9_]+)/")


@asynccontextmanager
async def _nothing() -> AsyncGenerator[Any]:
    """조립 없이 라우트만 세웁니다. 엔드포인트 표만 보므로 서비스가 필요 없습니다."""
    yield None


def _tree() -> str:
    return DOC.read_text().split("```\nsrc/heymoa/")[1].split("```")[0]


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


_ROW = re.compile(r"`(GET|POST|PUT|PATCH|DELETE) ([^`]+)`\s*\|\s*`(\d{3})`")


def _documented_routes() -> set[tuple[str, str, str]]:
    """표 한 줄에서 `(메서드, 경로, 성공 상태코드)`를 뽑습니다."""
    return {
        (method.lower(), path, status) for method, path, status in _ROW.findall(_endpoint_table())
    }


def _actual_routes() -> set[tuple[str, str, str]]:
    """앱이 실제로 여는 것입니다. lifespan을 안 열어서 DB도 LLM도 안 건드립니다.

    **성공 응답만 봅니다.** 에러 응답까지 여기서 대조하면 계약 대조 테스트와 두 벌이 됩니다.
    """
    # lifespan을 안 엽니다. 조립을 안 해서 DB도 LLM도 안 건드립니다.
    schema = create_app(_nothing).openapi()
    return {
        (method, path, status)
        for path, operations in schema["paths"].items()
        for method, spec in operations.items()
        for status in spec["responses"]
        if status.startswith("2")
    }


def test_엔드포인트_표가_실제와_같다() -> None:
    """**메서드와 성공 상태코드까지 봅니다.**

    경로만 맞추면 `POST`를 `GET`으로 적어도, `202`를 `200`으로 바꿔도 안 걸립니다.
    """
    assert _documented_routes() == _actual_routes()


def test_엔드포인트_표에_미구현이_없다() -> None:
    """넷 다 동작합니다. '미구현'이 남아 있으면 문서가 첫날에 멈춘 신호입니다."""
    assert "미구현" not in _endpoint_table()
