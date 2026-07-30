"""분석 그래프. **섹션이 `START`에서 갈라져 독립으로 돕니다.**

```
        ┌──→ generate-overview ──────┐
START ──┼──→ generate-action-items ──┼──→ END
        └──→ generate-insights ──────┘
```

전체 시간이 "가장 느린 섹션 하나"입니다. 사슬로 이으면 "합"이 되고, 15~30초 예산이
그 차이에서 갈립니다. 그래서 `depends_on`을 비우는 것이 기본입니다(`sections.yml`).

**재시도가 섹션마다 독립입니다.** `retry_policy`를 노드에 답니다. 흔들린 섹션 하나만
다시 부르고, 이미 성공한 섹션의 돈은 다시 쓰지 않습니다. 횟수와 시간도 섹션마다
다르게 둘 수 있습니다 — Langfuse가 어느 섹션이 흔들리는지 알려주면 `sections.yml`의
그 블록에 `retry:` 한 줄을 적습니다. 전체를 올리지 않습니다.

**부분 성공이 없습니다.** 재시도까지 실패한 섹션은 분석 전체 실패입니다. callback 계약에
부분이라는 상태가 없고, server 워치독의 재요청이 복구 경로입니다.
"""

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy

from heymoa.application.policies.sections import AnalysisLimits, AnalysisPolicy
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.section import build_section_node, node_name
from heymoa.infrastructure.agent.analysis.state import AnalysisState
from heymoa.infrastructure.agent.analysis.timeouts import worth_retrying
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry

__all__ = ["AnalysisGraph", "build_analysis_graph", "retry_policy"]

type AnalysisGraph = CompiledStateGraph[
    AnalysisState, AnalysisContext, AnalysisState, AnalysisState
]


def build_analysis_graph(
    policy: AnalysisPolicy,
    models: ModelRegistry,
    prompts: PromptSource,
) -> AnalysisGraph:
    graph = StateGraph(AnalysisState, context_schema=AnalysisContext, input_schema=AnalysisState)
    dependents = {key for section in policy.sections for key in section.depends_on}
    for section in policy.sections:
        limits = policy.limits_for(section)
        name = node_name(section.key)
        graph.add_node(
            name,
            build_section_node(section, models.chat_model(section), prompts, limits),
            retry_policy=retry_policy(limits),
        )
        # 의존이 없으면 START에 답니다. 체인으로 이으면 순차가 됩니다.
        for dependency in section.depends_on:
            graph.add_edge(node_name(dependency), name)
        if not section.depends_on:
            graph.add_edge(START, name)
        # 뒤에 오는 것이 있으면 END로 안 잇습니다. 잇는 것은 잎뿐입니다.
        if section.key not in dependents:
            graph.add_edge(name, END)
    return graph.compile()


def retry_policy(limits: AnalysisLimits) -> RetryPolicy | None:
    """`max_attempts`는 첫 시도를 포함합니다. 재시도 0이면 정책을 아예 안 답니다.

    `retry_on`을 우리 것으로 주는 이유는 기본값이 **타임아웃을 거르기** 때문입니다.
    `worth_retrying`의 docstring에 그 이유가 있습니다.
    """
    if limits.retry == 0:
        return None
    return RetryPolicy(
        max_attempts=limits.retry + 1,
        backoff_factor=2.0,
        jitter=True,
        retry_on=worth_retrying,
    )
