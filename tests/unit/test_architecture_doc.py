"""`architecture.md`의 배치가 실제 코드와 맞는지 봅니다.

이 문서는 넉 달간 첫날 상태로 멈춰 있었습니다. 읽으면 틀리는 문서가 없는 것보다 나쁩니다 —
없으면 코드를 보지만 있으면 믿기 때문입니다.

**파일 목록은 안 봅니다.** 파일 하나 추가에 문서를 고치게 하면 그 규칙이 곧 무시됩니다.
폴더가 생기거나 없어질 때만 걸리게 합니다.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "design" / "architecture.md"
SRC = ROOT / "src" / "heymoa_ai"


def _documented() -> set[str]:
    """배치 트리에 적힌 폴더 이름을 뽑습니다. 주석과 트리 문자는 버립니다."""
    tree = DOC.read_text().split("```\nsrc/heymoa_ai/")[1].split("```")[0]
    names = set()
    for line in tree.splitlines():
        stripped = re.sub(r"^[│├└─\s]+", "", line)
        if match := re.match(r"([a-z_]+)/", stripped):
            names.add(match.group(1))
    return names


def _actual() -> set[str]:
    return {
        p.name
        for p in SRC.rglob("*")
        if p.is_dir() and p.name != "__pycache__" and any(p.glob("*.py"))
    }


def test_문서의_폴더가_전부_실재한다() -> None:
    """없어진 폴더가 문서에 남아 있으면 읽는 사람이 없는 자리를 찾습니다."""
    assert _documented() <= _actual()


def test_실재하는_폴더가_전부_문서에_있다() -> None:
    """새 폴더가 문서에 없으면 배치 그림이 조용히 낡습니다."""
    assert _actual() <= _documented()


def _documented_routes() -> set[str]:
    """엔드포인트 표의 경로를 뽑습니다. 백틱 안의 `METHOD /path` 꼴입니다."""
    table = DOC.read_text().split("## 우리가 구현하는 엔드포인트")[1].split("\n## ")[0]
    return set(re.findall(r"`(?:GET|POST|PUT|PATCH|DELETE) ([^`]+)`", table))


def _actual_routes() -> set[str]:
    """앱이 실제로 여는 경로입니다. lifespan을 안 열어서 DB도 LLM도 안 건드립니다."""
    from heymoa_ai.infrastructure.config import Settings
    from heymoa_ai.presentation.app import create_app

    return set(create_app(Settings()).openapi()["paths"])


def test_엔드포인트_표가_실제_경로와_같다() -> None:
    """**문자열 부재만 보면 다섯째가 생겨도 안 걸립니다.** 앱이 여는 경로와 직접 맞춥니다."""
    assert _documented_routes() == _actual_routes()


def test_엔드포인트_표에_미구현이_없다() -> None:
    """넷 다 동작합니다. '미구현'이 남아 있으면 문서가 첫날에 멈춘 신호입니다."""
    table = DOC.read_text().split("## 우리가 구현하는 엔드포인트")[1].split("\n## ")[0]

    assert "미구현" not in table
