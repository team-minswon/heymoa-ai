"""벤치마크가 늘 레포 프롬프트로 도는지 구조로 봅니다.

제품은 조립(`heymoa.infrastructure.container`)에서 Langfuse 키가 있으면 `LangfusePrompts` 를 고릅니다.
벤치마크는 그 조립을 거치지 않고 `StaticPrompts(정책의 프롬프트)` 를 직접 세우므로 Langfuse 원천이 끼어들
길이 없습니다. 누가 그 길을 열면 여기서 걸립니다.
"""

import ast

from tests.paths import ROOT

BENCHMARKS = ROOT / "benchmarks"


def _imported_names() -> set[str]:
    """`benchmarks/` 가 가져가는 모듈과 `모듈.이름` 전부입니다."""
    found: set[str] = set()
    for path in BENCHMARKS.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                found |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    return found


def test_벤치마크는_Langfuse_를_직접_가져가지_않는다() -> None:
    assert not {name for name in _imported_names() if name.split(".")[0] == "langfuse"}


def test_벤치마크는_Langfuse_프롬프트_원천을_가져가지_않는다() -> None:
    sources = {
        "heymoa.infrastructure.llm.prompts.LangfusePrompts",
        "heymoa.infrastructure.llm.prompts.ProductionPrompts",
    }
    assert not _imported_names() & sources


def test_벤치마크는_프롬프트_원천을_고르는_제품_조립을_거치지_않는다() -> None:
    assert not {
        name for name in _imported_names() if name.startswith("heymoa.infrastructure.container")
    }
