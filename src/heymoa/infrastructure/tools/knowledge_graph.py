"""승인 지식 한 걸음(`project_knowledge_hop`). 항목 몇 개의 직접 관계만 읽고, 이웃을 찾는 것과 가까운 순서로 싣습니다.

여러 단계를 코드가 한 번에 훑지 않습니다. 모델이 한 걸음씩 결과를 읽고 다음에 볼 항목을 고릅니다 —
걸음마다 상위 이웃만 실어 결과가 프로젝트 크기만큼 커지지 않게 합니다.
"""

import logging
from typing import Literal

import anyio
from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.knowledge_graph import GraphTraversalDto, TraversalResultDto
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeItemDto,
    KnowledgeItemReadDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.knowledge_graph import GraphTraverser
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.interfaces.project_knowledge_index import (
    KnowledgeScoreDto,
    ProjectKnowledgeRepository,
)
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.search.graph_retriever import rank_neighbors
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.task_groups import unwrap_error
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection
from heymoa.infrastructure.external.http import FailureError
from heymoa.infrastructure.rendering.knowledge_graph import render_hop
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
from heymoa.infrastructure.tools.search_args import MAX_QUERIES
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line

__all__ = ["HOP", "build_hop", "tool_specs"]

logger = logging.getLogger(__name__)

HOP = "project_knowledge_hop"

UNSORTED = "이웃을 찾는 것과의 가까움으로 정렬하지 못해 관계 순서로 실었습니다."

CHANGED = "승인 지식이 그사이 바뀌어 확인하지 못했습니다. 다시 부르지 않고 그렇게 답합니다."
GONE = "출발 항목 {labels} 은 지금 승인 버전에 없어 확인하지 못했습니다."


class _ChangedError(Exception):
    """현재 승인 버전으로 맞춰 다시 읽어도 버전이 맞지 않았습니다."""


class _GoneError(Exception):
    """출발 항목이 모두 현재 승인 버전에 없습니다."""


def build_hop(
    graph: GraphTraverser,
    knowledge: ProjectKnowledge,
    index: ProjectKnowledgeRepository | None,
    limits: RenderingLimits,
) -> BaseTool:
    """`index` 가 없으면(색인을 안 둔 환경) 이웃을 관계 순서로 싣고 그렇다고 알립니다."""

    @tool(HOP, response_format="content_and_artifact")
    async def hop(
        items: list[str],
        looking_for: str,
        runtime: ToolRuntime[AgentContext],
        direction: Literal["OUTGOING", "INCOMING", "BOTH"] = "BOTH",
    ) -> tuple[str, ToolResult]:
        """승인 항목에서 한 걸음, 직접 이어진 항목과 관계를 읽습니다. 이웃은 찾는 것과 가까운 순서로 상위만 옵니다.

        언제 부르나: 「이 결정이 왜 나왔나」「이 이슈 때문에 바뀐 것」처럼 항목 사이를 따라가야 할 때입니다.
        한 번에 한 걸음입니다. 결과에서 다음에 볼 항목을 골라 그 번호로 다시 부릅니다.

        인자:
        - items: 출발 항목 번호 1~3개. 한 프로젝트의 것이어야 합니다. 예: items=["K7"]
        - looking_for: 이 걸음에서 찾는 것 한 줄. 이웃을 이 말과 가까운 순서로 정렬하고, 사용자 화면의 단계 줄에도 그대로 섭니다. 항목 번호(K7) 대신 내용으로 씁니다. 예: "수수료를 바꾼 이유"
        - direction: OUTGOING(출발 항목이 가리키는 쪽), INCOMING(출발 항목을 가리키는 쪽), BOTH(기본)

        결과 읽기: 이웃 줄 아래에 출발 항목과 잇는 관계가 붙습니다. 관계는 시간순으로 읽고, 나중 관계가 앞의 것을
        바꿨으면 나중 것이 지금 기준입니다. 근거 본문은 project_knowledge_read(item) 로 따로 읽습니다.
        """
        context = runtime.context
        labels = items[:MAX_QUERIES]
        # 30줄을 넘지만 실패마다 모델에게 줄 문장이 달라 한 자리에 모아 둡니다.
        try:
            project_id, version, frontier = _frontier(context, labels)
            reader, project = reader_for(context, project_id)
            request = GraphTraversalDto(
                project, version, frontier, TraversalDirection(direction), 1
            )
            result, frontier, gone = await _traverse(graph, knowledge, context, reader, request)
            ends = (end for each in result.relations for end in (each.source, each.target))
            neighbors = list(dict.fromkeys(end for end in ends if end not in frontier))
            axes = await _measure(index, context, project, looking_for)
            ranked = rank_neighbors(neighbors, axes or ())[: limits.hop_neighbors]
            text = render_hop(
                result,
                ranked,
                len(neighbors),
                project_id,
                limits.index_item_chars,
                context.references,
            )
            notice = UNSORTED if axes is None and neighbors else ""
            if gone:
                text += "\n" + GONE.format(labels=", ".join(labels[at] for at in gone))
            return succeeded_with(text, found=len(ranked), notice=notice)
        except _GoneError:
            return failed_with(GONE.format(labels=", ".join(labels)))
        except _ChangedError:
            return failed_with(CHANGED)
        except KnowledgeReadError as error:
            logger.debug(
                "승인 지식을 못 읽어 모델에게 돌려줍니다: code=%s %s",
                error.code,
                failure_where(error),
            )
            return failed_with(failure_text(error.code))
        except UnknownReferenceError as error:
            return rejected(HOP, error, UNKNOWN_REFERENCE)
        except FailureError as error:
            return rejected(HOP, error, str(error))
        except ValueError as error:
            return rejected(HOP, error, INVALID_REQUEST)

    return hop


async def _traverse(
    graph: GraphTraverser,
    knowledge: ProjectKnowledge,
    context: AgentContext,
    reader: KnowledgeReaderDto,
    request: GraphTraversalDto,
) -> tuple[TraversalResultDto, tuple[ApprovedReferenceDto, ...], list[int]]:
    """한 걸음을 읽습니다. 승인 버전이 그사이 바뀌었으면 출발 항목을 현재 버전으로 맞춰 한 번만 다시 읽습니다.

    Returns:
        결과, 실제로 읽은 출발 항목, 현재 버전에서 사라져 뺀 출발 항목의 자리입니다.

    Raises:
        _GoneError: 출발 항목이 모두 현재 버전에 없을 때.
        _ChangedError: 맞춰 다시 읽는 사이에도 버전이 바뀌었을 때. 더 쫓지 않습니다.
    """
    try:
        return await context.read(graph.traverse(reader, request)), request.start, []
    except KnowledgeReadError as error:
        if error.code is not KnowledgeReadFailure.CONFLICT:
            raise
    current: list[KnowledgeItemDto | None] = [None] * len(request.start)
    failures: list[KnowledgeReadError] = []
    # 첫 실패에서 나머지 조회를 거두고 그 실패 하나로 답합니다. 읽기 자리를 쥔 채 기다리지 않습니다.
    try:
        async with anyio.create_task_group() as group:

            async def read_current(at: int, reference: ApprovedReferenceDto) -> None:
                try:
                    current[at] = await _current_item(
                        knowledge, context, reader, request.project_id, reference
                    )
                except KnowledgeReadError as error:
                    failures.append(error)
                    group.cancel_scope.cancel()

            for at, each in enumerate(request.start):
                group.start_soon(read_current, at, each)
    except BaseExceptionGroup as grouped:
        raise unwrap_error(grouped) from None
    if failures:
        raise failures[0]
    found = [each for each in current if each is not None]
    if not found:
        raise _GoneError
    versions = {each.approval_version for each in found}
    if len(versions) != 1:
        raise _ChangedError
    start = tuple(each.item.reference for each in found)
    retry = GraphTraversalDto(
        request.project_id, versions.pop(), start, request.direction, request.depth
    )
    try:
        result = await context.read(graph.traverse(reader, retry))
    except KnowledgeReadError as error:
        if error.code is KnowledgeReadFailure.CONFLICT:
            raise _ChangedError from error
        raise
    return result, start, [at for at, each in enumerate(current) if each is None]


async def _current_item(
    knowledge: ProjectKnowledge,
    context: AgentContext,
    reader: KnowledgeReaderDto,
    project: Tsid,
    reference: ApprovedReferenceDto,
) -> KnowledgeItemDto | None:
    """출발 항목의 현재 승인 버전입니다. 그 버전에서 사라졌거나 끝났으면 없다고 돌려줍니다."""
    query = KnowledgeItemReadDto(project, reference.id, None, None, None)
    try:
        item = await context.read(knowledge.read_item(reader, query))
    except KnowledgeReadError as error:
        if error.code is KnowledgeReadFailure.NOT_FOUND:
            return None
        raise
    # 지금 버전에서 끝난 항목은 404 가 아니라 current=false 로 옵니다. 사라진 것과 같게 다룹니다.
    return item if item.item.current else None


async def _measure(
    index: ProjectKnowledgeRepository | None, context: AgentContext, project: Tsid, looking_for: str
) -> tuple[KnowledgeScoreDto, ...] | None:
    """찾는 것과 프로젝트 항목의 가까움입니다. 못 재면 없다고 돌려줘 관계 순서로 싣게 합니다.

    가까움은 순서에만 쓰입니다. 재지 못했다고 읽은 관계를 버리면 한 걸음이 통째로 사라집니다.
    """
    query = " ".join(looking_for.split())
    if index is None or not query:
        return None
    try:
        measured = await context.read(index.find_scores(project, (query,)))
    except Exception as error:  # 임베딩 제공자의 실패는 종류가 열려 있습니다
        logger.warning(
            "이웃 가까움을 재지 못해 관계 순서로 싣습니다: error_type=%s %s",
            type(error).__name__,
            failure_where(error),
        )
        return None
    return measured[0] if measured else None


def _frontier(
    context: AgentContext, start: list[str]
) -> tuple[str, int, tuple[ApprovedReferenceDto, ...]]:
    """출발 번호들을 한 프로젝트·한 승인 버전의 항목 참조로 되돌립니다. 섞이면 요청 오류입니다."""
    handles = [require_handle(context, label) for label in start]
    projects = {handle.project_id for handle in handles}
    versions = {handle.approval_version for handle in handles}
    if len(projects) != 1 or len(versions) != 1:
        raise invalid_request("출발 항목은 한 프로젝트, 한 승인 버전의 것이어야 합니다")
    return projects.pop(), versions.pop(), tuple(handle.reference for handle in handles)


def _summarize(args: object) -> str:
    looking = to_one_line(args.get("looking_for")) if isinstance(args, dict) else ""
    return f"이어진 승인 지식 읽기 · {looking}" if looking else "이어진 승인 지식 읽기"


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            "project.knowledge_hop",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_hop(deps.graph, deps.knowledge, deps.knowledge_index, limits),
            limits.tool_result_chars,
            summarize=_summarize,
        ),
    )
