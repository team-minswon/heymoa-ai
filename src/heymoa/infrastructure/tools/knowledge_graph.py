import logging
from typing import Literal

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.knowledge_graph import GraphTraversal
from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.dto.project_knowledge import KnowledgeReadError
from heymoa.application.interfaces.knowledge_graph import GraphTraverser
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection
from heymoa.infrastructure.external.http import FailureError
from heymoa.infrastructure.rendering.knowledge_graph import render_traversal
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.project_knowledge import (
    INVALID_REQUEST,
    UNKNOWN_REFERENCE,
    UnknownReferenceError,
    failure_text,
    invalid_request,
    reader_for,
    rejected,
    require_handle,
)
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["build_traverse", "tool_specs"]

logger = logging.getLogger(__name__)

_NAME = "project_knowledge_graph"


def build_traverse(graph: GraphTraverser, limits: RenderingLimits) -> BaseTool:

    @tool(_NAME, response_format="content_and_artifact")
    async def traverse_graph(
        start: list[str],
        depth: int,
        runtime: ToolRuntime[AgentContext],
        direction: Literal["OUTGOING", "INCOMING", "BOTH"] = "BOTH",
    ) -> tuple[str, ToolResult]:
        """승인 항목 사이의 관계를 여러 단계 따라가 이어진 항목과 관계를 한 번에 읽습니다.

        언제 부르나: 「이 결정이 왜 나왔나」「이 이슈 때문에 바뀐 것」처럼 결정·할 일·이슈가 몇 단계로
        이어진 배경을 물을 때입니다. 항목 하나의 직접 관계만이면 project_knowledge_read(item) 로 충분합니다.

        인자:
        - start: 시작 항목 번호들. 한 프로젝트의 것이어야 합니다. 예: start=["K7"]
        - depth: 몇 단계까지 따라가나. 직접 관계만이면 1, 배경까지면 2~3. 예: depth=2
        - direction: OUTGOING(이 항목이 가리키는 쪽), INCOMING(이 항목을 가리키는 쪽), BOTH(기본)

        결과 읽기: 관계는 시간순으로 읽고, 나중 관계가 앞의 것을 바꿨으면 나중 것이 지금 기준입니다.
        머리에 「일부입니다」가 있으면 상한에 잘린 것이니 「더 따라가지 못한 항목」을 start 로 주어 이어
        읽습니다. 근거 본문은 실리지 않으니 project_knowledge_read(item) 로 따로 읽습니다.
        """
        context = runtime.context
        try:
            project_id, version, frontier = _frontier(context, start)
            reader, project = reader_for(context, project_id)
            request = GraphTraversal(
                project, version, frontier, TraversalDirection(direction), depth
            )
            result = await graph.traverse(reader, request)
            text = render_traversal(
                result,
                project_id,
                limits.tool_result_chars,
                limits.relation_item_chars,
                context.references,
            )
            return succeeded_with(text, found=len(result.items))
        except KnowledgeReadError as error:
            logger.debug(
                "승인 지식을 못 읽어 모델에게 돌려줍니다: code=%s %s",
                error.code,
                failure_where(error),
            )
            return failed_with(failure_text(error.code))
        except UnknownReferenceError as error:
            return rejected(_NAME, error, UNKNOWN_REFERENCE)
        except FailureError as error:
            return rejected(_NAME, error, str(error))
        except ValueError as error:
            return rejected(_NAME, error, INVALID_REQUEST)

    return traverse_graph


def _frontier(
    context: AgentContext, start: list[str]
) -> tuple[str, int, tuple[ApprovedReference, ...]]:
    """시작 번호들을 한 프로젝트·한 승인 버전의 항목 참조로 되돌립니다. 섞이면 요청 오류입니다."""
    handles = [require_handle(context, label) for label in start]
    projects = {handle.project_id for handle in handles}
    versions = {handle.approval_version for handle in handles}
    if len(projects) != 1 or len(versions) != 1:
        raise invalid_request("시작 항목은 한 프로젝트, 한 승인 버전의 것이어야 합니다")
    return projects.pop(), versions.pop(), tuple(handle.reference for handle in handles)


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            "project.knowledge_graph",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_traverse(deps.graph, limits),
            limits.tool_result_chars,
            summarize=lambda _: "승인 지식 여러 단계 읽기",
        ),
    )
