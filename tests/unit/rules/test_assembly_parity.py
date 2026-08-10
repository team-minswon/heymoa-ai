"""테스트 조립이 프로덕션 조립과 같은 것을 엮는가.

**대역은 테스트가 갖는 것이 맞습니다.** 그래서 `container()`에 갈아끼우기 인자를 안
두고 `tests/doubles/assembly.py`를 따로 뒀습니다. 대신 둘이 갈라질 수 있습니다 —
프로덕션에 배선이 하나 늘었는데 테스트 조립이 모르면, 통합 테스트가 초록인 채로
그 배선을 한 번도 안 지나갑니다.
"""

import ast
from pathlib import Path

from tests.paths import ROOT, SRC

PRODUCTION = SRC / "heymoa" / "infrastructure" / "container.py"
DOUBLE = ROOT / "tests" / "doubles" / "assembly.py"

SUBSTITUTED = {
    "observability": "trace도 로그 설정도 안 켭니다",
    "LangfusePrompts": "Langfuse를 안 부릅니다",
    "ProductionPrompts": "Langfuse를 안 부릅니다",
    "PromptSource": "정적 프롬프트만 씁니다",
    "drift": "Langfuse를 안 켜서 프롬프트 대조가 돌 자리가 없습니다",
    "build_embeddings": "가짜 벡터를 씁니다",
    "DatabaseSettings": "URL을 인자로 받습니다",
    "LlmSettings": "모델을 인자로 받습니다",
    "ObservabilitySettings": "관측을 안 켭니다",
    "RuntimeSettings": "상한을 인자로 받습니다",
    "ServerSettings": "주소를 상수로 둡니다",
}
"""프로덕션만 쓰는 것과 그 이유입니다. **이유 없이 빠지는 것을 막는 것이 이 표의 일입니다.**"""


def _imported(path: Path) -> set[str]:
    """그 파일이 `heymoa`에서 가져오는 이름 전부입니다. 조립은 그것들을 엮는 일입니다."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("heymoa")
        for alias in node.names
    }


def test_프로덕션이_엮는_것을_테스트도_엮는다() -> None:
    """빠지면 그 배선이 통합 테스트를 한 번도 안 지나갑니다."""
    missing = _imported(PRODUCTION) - _imported(DOUBLE) - set(SUBSTITUTED)

    assert not missing, f"테스트 조립이 안 엮는 것: {sorted(missing)}"


def test_대역으로_바꾼_것에_이유가_적혀_있다() -> None:
    """목록이 낡으면 대조가 조용히 헐거워집니다."""
    stale = set(SUBSTITUTED) - _imported(PRODUCTION)

    assert not stale, f"프로덕션이 이제 안 쓰는 것: {sorted(stale)}"
