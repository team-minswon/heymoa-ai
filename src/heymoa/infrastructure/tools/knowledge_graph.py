from typing import Literal

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from heymoa.application.dto.knowledge_graph import GraphTraversal
from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.dto.project_knowledge import KnowledgeReadError
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.knowledge_graph import GraphRetriever
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection
from heymoa.infrastructure.rendering.knowledge_graph import render_traversal
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.project_knowledge import INVALID_REQUEST, failure_text, reader_for
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["StartItem", "build_traverse", "tool_specs"]


class StartItem(BaseModel):
    """모델이 넘기는 시작 항목입니다. `project_knowledge_list` 가 돌려준 reference 그대로입니다."""

    item_id: str
    revision: int


def build_traverse(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    graph = _graph(deps)

    @tool("project_knowledge_graph", response_format="content_and_artifact")
    async def traverse_graph(
        project_id: str,
        approval_version: int,
        start: list[StartItem],
        depth: int,
        runtime: ToolRuntime[AgentContext],
        direction: Literal["OUTGOING", "INCOMING", "BOTH"] = "BOTH",
    ) -> tuple[str, ToolResult]:
        """시작 항목에서 승인된 관계를 depth 단계까지 따라가 연결된 항목과 관계를 한 번에 읽습니다. 결정·할 일·이슈가 몇 단계로 이어진 배경이 필요할 때 씁니다. start 는 앞에 실린 승인 항목 목록의 id 와 revision 입니다. depth 는 직접 관계만이면 1, 배경까지면 2~3 입니다. partial=true 면 상한에 잘린 결과이고 unread 가 읽지 못한 항목입니다. 근거 본문은 project_knowledge_detail 로 따로 읽습니다."""
        try:
            reader, project = reader_for(runtime.context, project_id)
            request = GraphTraversal(
                project,
                approval_version,
                tuple(ApprovedReference(parse_tsid(x.item_id), x.revision) for x in start),
                TraversalDirection(direction),
                depth,
            )
            result = await graph.traverse(reader, request)
            text = render_traversal(result, limits.tool_result_chars)
            return succeeded_with(text, found=len(result.items))
        except KnowledgeReadError as error:
            return failed_with(failure_text(error.code))
        except ValueError:
            return failed_with(INVALID_REQUEST)

    return traverse_graph


def _graph(deps: ToolDeps) -> GraphRetriever:
    if deps.graph is None:
        raise ValueError("승인 지식 탐색 도구에는 Graph Retriever 가 필요합니다")
    return deps.graph


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            "project.knowledge_graph",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_traverse(deps, limits),
            limits.tool_result_chars,
            summarize=lambda _: "승인 지식 여러 단계 읽기",
        ),
    )
