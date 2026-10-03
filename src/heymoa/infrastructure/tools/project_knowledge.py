"""승인 지식 읽기 도구. 모델은 번호(`P1`·`K7`·`R2`·`E5`)로 부르고 여기서 id 로 되돌립니다."""

import logging
from collections.abc import Hashable, Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.project_knowledge import (
    KnowledgeItemReadDto,
    KnowledgeItemsReadDto,
    KnowledgePageDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.chat_references import KnowledgeHandle
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.external.http import FailureError
from heymoa.infrastructure.rendering.project_knowledge import (
    failure_text,
    render_item,
    render_items,
    render_summary,
)
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.boundary import ToolReturn
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = [
    "INVALID_REQUEST",
    "UNKNOWN_REFERENCE",
    "UnknownReferenceError",
    "build_read",
    "build_summary",
    "failure_text",
    "invalid_request",
    "reader_for",
    "rejected",
    "require_handle",
    "require_project",
    "summarize_read",
    "tool_specs",
]

logger = logging.getLogger(__name__)


class UnknownReferenceError(ValueError):
    """번호표에 없는 번호입니다. 서버에 묻기 전에 여기서 끝납니다."""


_READ = "project_knowledge_read"

_LIST_UNFINISHED = (
    "목록을 끝까지 읽지 못했습니다. 다시 읽어도 끝까지 못 가면, "
    "답에서 앞부분만 확인했다고 밝히고 없다고 하지 않습니다."
)
"""이어 읽기가 실패하면 앞 페이지만 본 것입니다. 그것을 전체로 여겨 없다고 답하지 않게 합니다."""


def build_read(knowledge: ProjectKnowledge, limits: RenderingLimits) -> BaseTool:
    """목록과 상세를 한 도구로 냅니다. 같은 승인 항목을 다른 깊이로 읽는 것이라, 모델은 항목 번호를
    아는지만 보고 고르면 됩니다. 이름이 둘이면 둘 사이에서 고르는 판단이 한 번 더 듭니다."""

    @tool(_READ, response_format="content_and_artifact")
    async def read_knowledge(
        runtime: ToolRuntime[AgentContext],
        project: str | None = None,
        item: str | None = None,
        after: str | None = None,
        limit: int = limits.knowledge_page_items,
        after_relation: str | None = None,
        after_evidence: str | None = None,
        relation_limit: int = limits.knowledge_page_items,
        evidence_limit: int = limits.knowledge_page_items,
    ) -> tuple[str, ToolResult]:
        """프로젝트에서 사람이 승인한 지식(결정·할 일·이슈)을 읽습니다.

        언제 부르나: 승인된 결정의 전문과 근거, 할 일의 담당·기한·상태를 확인할 때와, 지도의 승인 항목
        색인에 없는 뒤쪽 항목을 이어 읽을 때입니다. 회의에서 아직 승인되지 않은 정리는 이 도구가 아니라
        회의 쪽 도구가 찾습니다.

        인자:
        - item: 항목 하나를 열 때의 번호. 그 항목과 직접 관계, 전사 근거를 돌려줍니다. 예: item="K7"
        - project: 목록을 읽을 때의 프로젝트 번호. 예: project="P1"
        - after: 목록을 이어 읽을 때 앞 결과가 알려 준 마지막 항목 번호. 예: after="K30"
        - after_relation·after_evidence: 상세의 관계·근거 페이지를 이어 읽을 때 앞 결과의 next_after
        - limit·relation_limit·evidence_limit: 한 번에 읽는 수. 관계나 근거가 필요 없으면 그쪽만 0

        결과 읽기: current=false 인 관계와 stale=true 는 이력이라 지금 사실로 쓰지 않고 이력으로 밝힙니다.
        「다음 페이지가 있습니다」가 붙으면 일부만 읽은 것입니다. CONFLICT 는 승인 버전이 바뀐 것이니
        after 없이 처음부터 다시 읽습니다.
        """
        context = runtime.context
        try:
            if item is not None:
                pages = ((after_relation, relation_limit), (after_evidence, evidence_limit))
                return succeeded_with(await _read_item(knowledge, limits, context, item, pages))
            if project is None:
                raise invalid_request("project 나 item 중 하나를 줍니다")
            return succeeded_with(
                await _read_items(knowledge, limits, context, project, (after, limit))
            )
        except KnowledgeReadError as error:
            logger.debug(
                "승인 지식을 못 읽어 모델에게 돌려줍니다: code=%s %s",
                error.code,
                failure_where(error),
            )
            unfinished = item is None and after is not None
            text = failure_text(error.code)
            return failed_with(f"{text} {_LIST_UNFINISHED}" if unfinished else text)
        except UnknownReferenceError as error:
            return rejected(_READ, error, UNKNOWN_REFERENCE)
        except FailureError as error:
            return rejected(_READ, error, str(error))
        except ValueError as error:
            return rejected(_READ, error, INVALID_REQUEST)

    return read_knowledge


type _Page = tuple[str | None, int]
"""이어 읽을 자리(모델이 적은 번호)와 크기입니다."""


async def _read_items(
    knowledge: ProjectKnowledge,
    limits: RenderingLimits,
    context: AgentContext,
    project: str,
    page: _Page,
) -> str:
    project_id = require_project(context, project)
    reader, project_tsid = reader_for(context, project_id)
    cursor = _cursor(context.references.items, page[0])
    if cursor is not None and cursor.project_id != project_id:
        raise invalid_request("이어 읽을 항목이 다른 프로젝트의 것입니다")
    query = KnowledgeItemsReadDto(
        project_tsid,
        cursor.approval_version if cursor else None,
        KnowledgePageDto(cursor.reference.id if cursor else None, page[1]),
    )
    result = await context.read(knowledge.read_items(reader, query))
    return render_items(result, project_id, limits.tool_result_chars, context.references)


async def _read_item(
    knowledge: ProjectKnowledge,
    limits: RenderingLimits,
    context: AgentContext,
    item: str,
    pages: tuple[_Page, _Page],
) -> str:
    handle = require_handle(context, item)
    reader, project = reader_for(context, handle.project_id)
    query = _item_read(context, project, handle, *pages)
    result = await context.read(knowledge.read_item(reader, query))
    return render_item(result, handle.project_id, limits.tool_result_chars, context.references)


def build_summary(knowledge: ProjectKnowledge, limits: RenderingLimits) -> BaseTool:

    @tool("project_knowledge_summary", response_format="content_and_artifact")
    async def read_summary(
        project: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """프로젝트의 개념 요약(승인 지식을 묶어 쓴 글)을 읽습니다. 새로 만들지 않습니다.

        언제 부르나: 「이 프로젝트가 뭐 하는 거예요」처럼 프로젝트 전체 그림을 물을 때입니다. 항목 하나의
        사실은 project_knowledge_read 가 정확합니다.

        인자: project 는 프로젝트 번호입니다. 예: project="P1"

        결과 읽기: status 는 최신 생성 상태이고 result 는 마지막 성공 결과라 둘은 별개입니다. stale=true 면
        이전 승인 기준의 요약이니 「이전 기준」이라고 밝힙니다. 요약 문장에 번호가 없으면 출처를 말로 밝힙니다.
        """
        try:
            context = runtime.context
            project_id = require_project(context, project)
            reader, project_tsid = reader_for(context, project_id)
            result = await context.read(knowledge.read_summary(reader, project_tsid, None))
            text = render_summary(result, project_id, limits.tool_result_chars, context.references)
            return succeeded_with(text)
        except KnowledgeReadError as error:
            logger.debug(
                "승인 지식을 못 읽어 모델에게 돌려줍니다: code=%s %s",
                error.code,
                failure_where(error),
            )
            return failed_with(failure_text(error.code))
        except UnknownReferenceError as error:
            return rejected("project_knowledge_summary", error, UNKNOWN_REFERENCE)
        except FailureError as error:
            return rejected("project_knowledge_summary", error, str(error))
        except ValueError as error:
            return rejected("project_knowledge_summary", error, INVALID_REQUEST)

    return read_summary


UNKNOWN_REFERENCE = (
    "UNKNOWN_REFERENCE: 그 번호가 이 턴의 목록에 없습니다. "
    "근거에 실린 목록이나 도구 결과에 적힌 번호(P·K·R·E)를 그대로 넘깁니다."
)

INVALID_REQUEST = failure_text(KnowledgeReadFailure.INVALID_REQUEST)


def invalid_request(reason: str) -> FailureError:
    """모델이 인자를 잘못 준 실패입니다. 어느 규칙인지 모델에게 그대로 돌려줘 고쳐 부르게 합니다."""
    return FailureError(f"{KnowledgeReadFailure.INVALID_REQUEST}: {reason}")


def rejected(tool: str, error: Exception, text: str) -> ToolReturn:
    """모델 입력을 거절하고 모델에게 `text` 를 돌려줍니다. 어느 규칙에 걸렸는지 한 줄 남깁니다."""
    logger.warning(
        "도구가 모델 입력을 거절했습니다: tool=%s error_type=%s %s",
        tool,
        type(error).__name__,
        failure_where(error),
    )
    return failed_with(text)


def reader_for(context: AgentContext, project_id: str) -> tuple[KnowledgeReaderDto, Tsid]:
    """턴의 조회 주체와 선택 프로젝트입니다. 선택 밖 프로젝트는 서버에 묻지 않고 여기서 끝냅니다."""
    if project_id not in context.turn.project_ids:
        raise KnowledgeReadError(KnowledgeReadFailure.PROJECT_NOT_SELECTED)
    return KnowledgeReaderDto.of_turn(context.turn), parse_tsid(project_id)


def require_project(context: AgentContext, label: object) -> str:
    """모델이 적은 프로젝트 번호의 id 입니다."""
    project_id = context.references.projects.item_at(label)
    if project_id is None:
        raise UnknownReferenceError(label)
    return project_id


def require_handle(context: AgentContext, label: object) -> KnowledgeHandle:
    """모델이 적은 항목 번호의 손잡이입니다. 프로젝트와 승인 버전을 같이 돌려줍니다."""
    handle = context.references.items.item_at(label)
    if handle is None:
        raise UnknownReferenceError(label)
    return handle


def _cursor[T: Hashable](table: OrdinalTable[T], label: str | None) -> T | None:
    """이어 읽을 자리입니다. 안 주면 처음부터, 표 밖 번호면 모델의 실수입니다."""
    if label is None:
        return None
    found = table.item_at(label)
    if found is None:
        raise UnknownReferenceError(label)
    return found


def _item_read(
    context: AgentContext,
    project: Tsid,
    handle: KnowledgeHandle,
    relations: _Page,
    evidence: _Page,
) -> KnowledgeItemReadDto:
    """상세 조회 하나입니다. 이어 읽을 자리는 각 페이지의 (번호, 크기) 입니다."""
    references = context.references
    return KnowledgeItemReadDto(
        project,
        handle.reference.id,
        handle.approval_version,
        _optional_page(_cursor(references.relations, relations[0]), relations[1]),
        _optional_page(_cursor(references.evidence, evidence[0]), evidence[1]),
    )


def _optional_page(after: Tsid | None, limit: int) -> KnowledgePageDto | None:
    if limit == 0:
        if after is not None:
            raise invalid_request("생략한 페이지의 이어 읽기 위치는 사용할 수 없습니다")
        return None
    return KnowledgePageDto(after, limit)


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    budget = limits.tool_result_chars
    return (
        ToolSpec(
            "project.knowledge_read",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_read(deps.knowledge, limits),
            budget,
            summarize=summarize_read,
        ),
        ToolSpec(
            "project.knowledge_summary",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_summary(deps.knowledge, limits),
            budget,
            summarize=lambda _: "프로젝트 개념 요약 읽기",
        ),
    )


def summarize_read(args: Mapping[str, Any]) -> str:
    """항목 번호가 있으면 상세, 없으면 목록입니다. 도구가 하나라도 화면 한 줄은 하는 일대로 씁니다."""
    return "승인 관계와 근거 읽기" if args.get("item") else "프로젝트 승인 항목 읽기"
