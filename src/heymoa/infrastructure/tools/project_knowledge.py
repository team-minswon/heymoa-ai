"""승인 지식 읽기 도구. 모델은 번호(`P1`·`K7`·`R2`·`E5`)로 부르고 여기서 id 로 되돌립니다."""

import logging
from collections.abc import Hashable

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.project_knowledge import (
    KnowledgeItemRead,
    KnowledgeItemsRead,
    KnowledgePage,
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat_references import KnowledgeHandle
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.external.http import FailureError
from heymoa.infrastructure.rendering.project_knowledge import (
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
    "build_detail",
    "build_list",
    "build_summary",
    "failure_text",
    "invalid_request",
    "reader_for",
    "rejected",
    "require_handle",
    "require_project",
    "tool_specs",
]

logger = logging.getLogger(__name__)


class UnknownReferenceError(ValueError):
    """번호표에 없는 번호입니다. 서버에 묻기 전에 여기서 끝납니다."""


def build_list(knowledge: ProjectKnowledge, limits: RenderingLimits) -> BaseTool:

    @tool("project_knowledge_list", response_format="content_and_artifact")
    async def read_items(
        project: str,
        runtime: ToolRuntime[AgentContext],
        after: str | None = None,
        limit: int = limits.knowledge_page_items,
    ) -> tuple[str, ToolResult]:
        """선택 프로젝트의 현재 승인 항목을 읽습니다. 할 일은 담당·기한·상태를 포함합니다. 앞에 실린 목록에서 넘친 것을 이어 읽을 때 씁니다. project 는 프로젝트 번호(P1), after 는 앞 목록이나 이전 결과가 알려 준 마지막 항목 번호(K30)입니다. 승인 버전이 바뀌면 CONFLICT 로 끝나니 after 없이 처음부터 읽습니다."""
        context = runtime.context
        try:
            project_id = require_project(context, project)
            reader, project_tsid = reader_for(context, project_id)
            cursor = _cursor(context.references.items, after)
            if cursor is not None and cursor.project_id != project_id:
                raise invalid_request("이어 읽을 항목이 다른 프로젝트의 것입니다")
            query = KnowledgeItemsRead(
                project_tsid,
                cursor.approval_version if cursor else None,
                KnowledgePage(cursor.reference.id if cursor else None, limit),
            )
            result = await knowledge.read_items(reader, query)
            text = render_items(result, project_id, limits.tool_result_chars, context.references)
            return succeeded_with(text)
        except KnowledgeReadError as error:
            logger.debug(
                "승인 지식을 못 읽어 모델에게 돌려줍니다: code=%s %s",
                error.code,
                failure_where(error),
            )
            return failed_with(failure_text(error.code))
        except UnknownReferenceError as error:
            return rejected("project_knowledge_list", error, UNKNOWN_REFERENCE)
        except FailureError as error:
            return rejected("project_knowledge_list", error, str(error))
        except ValueError as error:
            return rejected("project_knowledge_list", error, INVALID_REQUEST)

    return read_items


def build_detail(knowledge: ProjectKnowledge, limits: RenderingLimits) -> BaseTool:

    @tool("project_knowledge_detail", response_format="content_and_artifact")
    async def read_item(
        item: str,
        runtime: ToolRuntime[AgentContext],
        after_relation: str | None = None,
        after_evidence: str | None = None,
        relation_limit: int = limits.knowledge_page_items,
        evidence_limit: int = limits.knowledge_page_items,
    ) -> tuple[str, ToolResult]:
        """승인 항목 하나와 직접 관계·전사 근거를 읽습니다. item 은 항목 번호(K7)입니다. 관계와 근거는 독립 페이지이고 한쪽 limit=0 은 생략, after_relation·after_evidence 는 이전 결과의 next_after 입니다. current=false 인 관계는 이력이라 현재 사실로 쓰지 않습니다. 근거 본문이 필요할 때 이 도구로 읽습니다."""
        context = runtime.context
        try:
            handle = require_handle(context, item)
            reader, project = reader_for(context, handle.project_id)
            query = _item_read(
                context,
                project,
                handle,
                (after_relation, relation_limit),
                (after_evidence, evidence_limit),
            )
            result = await knowledge.read_item(reader, query)
            text = render_item(
                result, handle.project_id, limits.tool_result_chars, context.references
            )
            return succeeded_with(text)
        except KnowledgeReadError as error:
            logger.debug(
                "승인 지식을 못 읽어 모델에게 돌려줍니다: code=%s %s",
                error.code,
                failure_where(error),
            )
            return failed_with(failure_text(error.code))
        except UnknownReferenceError as error:
            return rejected("project_knowledge_detail", error, UNKNOWN_REFERENCE)
        except FailureError as error:
            return rejected("project_knowledge_detail", error, str(error))
        except ValueError as error:
            return rejected("project_knowledge_detail", error, INVALID_REQUEST)

    return read_item


def build_summary(knowledge: ProjectKnowledge, limits: RenderingLimits) -> BaseTool:

    @tool("project_knowledge_summary", response_format="content_and_artifact")
    async def read_summary(
        project: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """프로젝트 개념 요약을 읽습니다. 생성하지 않습니다. project 는 프로젝트 번호(P1)입니다. status 는 최신 생성 상태이고 result 는 마지막 성공 결과라 둘은 별개입니다. stale=true 면 이전 승인 기준의 요약입니다."""
        try:
            context = runtime.context
            project_id = require_project(context, project)
            reader, project_tsid = reader_for(context, project_id)
            result = await knowledge.read_summary(reader, project_tsid, None)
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
    "앞에 실린 목록이나 도구 결과에 적힌 번호(P·K·R·E)를 그대로 넘기세요."
)

_FAILURE_TEXT = {
    KnowledgeReadFailure.ACCESS_DENIED: "이 프로젝트의 승인 지식을 읽을 권한이 없습니다.",
    KnowledgeReadFailure.CONFLICT: "승인 버전이 바뀌었습니다. 이전 페이지를 버리고 after 없이 처음부터 읽으세요.",
    KnowledgeReadFailure.GRAPH_TOO_LARGE: "탐색 결과가 너무 큽니다. depth 나 시작 항목을 줄여 다시 읽으세요.",
    KnowledgeReadFailure.INPUT_TOO_LARGE: "요청이 서버 상한을 넘었습니다. 범위를 줄여 다시 읽으세요.",
    KnowledgeReadFailure.INVALID_REQUEST: "요청 인자가 올바르지 않습니다. 번호와 페이지 인자를 확인하세요.",
    KnowledgeReadFailure.INVALID_RESPONSE: "서버 응답이 계약과 달라 읽지 못했습니다.",
    KnowledgeReadFailure.ITEM_TOO_LARGE: "결과가 너무 큽니다. limit 을 줄여 다시 읽으세요.",
    KnowledgeReadFailure.NOT_FOUND: "요청한 항목이나 프로젝트가 없습니다.",
    KnowledgeReadFailure.PROJECT_NOT_SELECTED: "선택 프로젝트가 아닙니다. 「선택 프로젝트」 번호로만 읽을 수 있습니다.",
    KnowledgeReadFailure.SUMMARY_TOO_LARGE: "요약이 너무 커서 실을 수 없습니다.",
    KnowledgeReadFailure.UNAVAILABLE: "서버가 응답하지 않아 읽지 못했습니다. 잠시 뒤 다시 시도하세요.",
}


def failure_text(code: KnowledgeReadFailure) -> str:
    """모델에게 주는 실패 문장입니다. 코드를 앞에 둬서 프롬프트가 코드로 분기할 수 있게 합니다."""
    return f"{code}: {_FAILURE_TEXT[code]}"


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


def reader_for(context: AgentContext, project_id: str) -> tuple[KnowledgeReader, Tsid]:
    """턴의 조회 주체와 선택 프로젝트입니다. 선택 밖 프로젝트는 서버에 묻지 않고 여기서 끝냅니다."""
    if project_id not in context.turn.project_ids:
        raise KnowledgeReadError(KnowledgeReadFailure.PROJECT_NOT_SELECTED)
    return KnowledgeReader.of_turn(context.turn), parse_tsid(project_id)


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
    relations: tuple[str | None, int],
    evidence: tuple[str | None, int],
) -> KnowledgeItemRead:
    """상세 조회 하나입니다. 이어 읽을 자리는 각 페이지의 (번호, 크기) 입니다."""
    references = context.references
    return KnowledgeItemRead(
        project,
        handle.reference.id,
        handle.approval_version,
        _optional_page(_cursor(references.relations, relations[0]), relations[1]),
        _optional_page(_cursor(references.evidence, evidence[0]), evidence[1]),
    )


def _optional_page(after: Tsid | None, limit: int) -> KnowledgePage | None:
    if limit == 0:
        if after is not None:
            raise invalid_request("생략한 페이지의 이어 읽기 위치는 사용할 수 없습니다")
        return None
    return KnowledgePage(after, limit)


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    budget = limits.tool_result_chars
    return (
        ToolSpec(
            "project.knowledge_list",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_list(deps.knowledge, limits),
            budget,
            summarize=lambda _: "프로젝트 승인 항목 읽기",
        ),
        ToolSpec(
            "project.knowledge_detail",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_detail(deps.knowledge, limits),
            budget,
            summarize=lambda _: "승인 관계와 근거 읽기",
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
