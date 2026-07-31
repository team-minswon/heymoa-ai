"""프리필 순서. 지시 → 근거 → 이력 순입니다.

캐시가 앞에서부터 일치하는 구간만 먹어서 순서가 곧 지연입니다. 뒤집혀도 오류가 안 나고
요금과 지연만 오르기에, 부르는 쪽이 고를 수 없게 갈라 받습니다.
"""

from collections.abc import Sequence

from langchain_core.messages import BaseMessage

__all__ = ["prefill"]


def prefill(
    instructions: Sequence[BaseMessage], grounding: Sequence[BaseMessage]
) -> list[BaseMessage]:
    """이력 앞에 붙는 부분입니다. 이력은 이 뒤에 옵니다."""
    return [*instructions, *grounding]
