"""프리필 순서. **캐시는 앞에서부터 일치하는 구간만 먹습니다.**

```
[지시 + 도구 스키마]   고정. 흔들리면 뒤가 전부 미스입니다
[근거(전사·노트)]      회의 중에는 뒤에만 붙습니다. 앞부분은 삽니다
[대화 이력]            매 턴 자랍니다. 어디 둬도 그 뒤는 미스라 맨 뒤가 맞습니다
[이번 질문]            이력의 마지막입니다
```

순서가 곧 TTFT라 정하는 자리를 하나만 둡니다. 뒤집혀도 아무 오류가 안 나고 요금과
지연만 조용히 오르는 실패라, 부르는 쪽이 순서를 고를 수 없어야 합니다.
"""

from collections.abc import Sequence

from langchain_core.messages import BaseMessage

__all__ = ["prefill"]


def prefill(
    instructions: Sequence[BaseMessage], grounding: Sequence[BaseMessage]
) -> list[BaseMessage]:
    """이력 앞에 붙는 부분입니다. 이력은 이 뒤에 옵니다."""
    return [*instructions, *grounding]
