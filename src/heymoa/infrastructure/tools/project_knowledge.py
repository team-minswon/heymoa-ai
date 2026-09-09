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
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.rendering.project_knowledge import (
    render_item,
    render_items,
    render_summary,
)
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = [
    "INVALID_REQUEST",
    "build_detail",
    "build_list",
    "build_summary",
    "failure_text",
    "reader_for",
    "tool_specs",
]


def build_list(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    knowledge = _knowledge(deps)

    @tool("project_knowledge_list", response_format="content_and_artifact")
    async def read_items(
        project_id: str,
        runtime: ToolRuntime[AgentContext],
        approval_version: int | None = None,
        after_item_id: str | None = None,
        limit: int = limits.knowledge_page_items,
    ) -> tuple[str, ToolResult]:
        """선택 프로젝트의 현재 승인 항목을 읽습니다. 앞에 실린 목록에서 넘친 것을 이어 읽을 때 씁니다. 다음 페이지는 돌려받은 approval_version 과 next_after_id 를 그대로 넣습니다. 승인 버전이 바뀌면 CONFLICT 로 끝나니 이전 페이지를 버리고 처음부터 읽습니다."""
        try:
            reader, project = reader_for(runtime.context, project_id)
            query = KnowledgeItemsRead(project, approval_version, _page(after_item_id, limit))
            result = await knowledge.read_items(reader, query)
            return succeeded_with(render_items(result, limits.tool_result_chars))
        except KnowledgeReadError as error:
            return failed_with(failure_text(error.code))
        except ValueError:
            return failed_with(INVALID_REQUEST)

    return read_items


def build_detail(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    knowledge = _knowledge(deps)

    @tool("project_knowledge_detail", response_format="content_and_artifact")
    async def read_item(
        project_id: str,
        item_id: str,
        runtime: ToolRuntime[AgentContext],
        approval_version: int | None = None,
        after_relation_id: str | None = None,
        after_evidence_id: str | None = None,
        relation_limit: int = limits.knowledge_page_items,
        evidence_limit: int = limits.knowledge_page_items,
    ) -> tuple[str, ToolResult]:
        """승인 항목 하나와 직접 관계·전사 근거를 읽습니다. 관계와 근거는 독립 페이지이고 한쪽 limit=0 은 생략입니다. current=false 인 관계는 이력이라 현재 사실로 쓰지 않습니다. 근거 본문이 필요할 때 이 도구로 읽습니다."""
        try:
            reader, project = reader_for(runtime.context, project_id)
            query = KnowledgeItemRead(
                project,
                parse_tsid(item_id),
                approval_version,
                _optional_page(after_relation_id, relation_limit),
                _optional_page(after_evidence_id, evidence_limit),
            )
            result = await knowledge.read_item(reader, query)
            return succeeded_with(render_item(result, limits.tool_result_chars))
        except KnowledgeReadError as error:
            return failed_with(failure_text(error.code))
        except ValueError:
            return failed_with(INVALID_REQUEST)

    return read_item


def build_summary(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    knowledge = _knowledge(deps)

    @tool("project_knowledge_summary", response_format="content_and_artifact")
    async def read_summary(
        project_id: str, runtime: ToolRuntime[AgentContext], approval_version: int | None = None
    ) -> tuple[str, ToolResult]:
        """프로젝트 개념 요약을 읽습니다. 생성하지 않습니다. status 는 최신 생성 상태이고 result 는 마지막 성공 결과라 둘은 별개입니다. stale=true 면 이전 승인 기준의 요약입니다."""
        try:
            reader, project = reader_for(runtime.context, project_id)
            result = await knowledge.read_summary(reader, project, approval_version)
            return succeeded_with(render_summary(result, limits.tool_result_chars))
        except KnowledgeReadError as error:
            return failed_with(failure_text(error.code))
        except ValueError:
            return failed_with(INVALID_REQUEST)

    return read_summary


INVALID_REQUEST = (
    "INVALID_REQUEST: 요청 인자가 올바르지 않습니다. ID 형식과 페이지 인자를 확인하세요."
)

_FAILURE_TEXT = {
    KnowledgeReadFailure.ACCESS_DENIED: "이 프로젝트의 승인 지식을 읽을 권한이 없습니다.",
    KnowledgeReadFailure.CONFLICT: "승인 버전이 바뀌었습니다. 이전 페이지를 버리고 새 승인 버전으로 처음부터 읽으세요.",
    KnowledgeReadFailure.GRAPH_TOO_LARGE: "탐색 결과가 너무 큽니다. depth 나 시작 항목을 줄여 다시 읽으세요.",
    KnowledgeReadFailure.INPUT_TOO_LARGE: "요청이 서버 상한을 넘었습니다. 범위를 줄여 다시 읽으세요.",
    KnowledgeReadFailure.INVALID_RESPONSE: "서버 응답이 계약과 달라 읽지 못했습니다.",
    KnowledgeReadFailure.ITEM_TOO_LARGE: "결과가 너무 큽니다. limit 을 줄여 다시 읽으세요.",
    KnowledgeReadFailure.NOT_FOUND: "요청한 항목이나 프로젝트가 없습니다.",
    KnowledgeReadFailure.PROJECT_NOT_SELECTED: "선택 프로젝트가 아닙니다. 「선택 프로젝트」 ID 로만 읽을 수 있습니다.",
    KnowledgeReadFailure.SUMMARY_TOO_LARGE: "요약이 너무 커서 실을 수 없습니다.",
    KnowledgeReadFailure.UNAVAILABLE: "서버가 응답하지 않아 읽지 못했습니다. 잠시 뒤 다시 시도하세요.",
}


def failure_text(code: KnowledgeReadFailure) -> str:
    """모델에게 주는 실패 문장입니다. 코드를 앞에 둬서 프롬프트가 코드로 분기할 수 있게 합니다."""
    return f"{code}: {_FAILURE_TEXT[code]}"


def reader_for(context: AgentContext, project_id: str) -> tuple[KnowledgeReader, Tsid]:
    """턴의 조회 주체와 선택 프로젝트입니다. 선택 밖 프로젝트는 서버에 묻지 않고 여기서 끝냅니다."""
    if project_id not in context.turn.project_ids:
        raise KnowledgeReadError(KnowledgeReadFailure.PROJECT_NOT_SELECTED)
    return KnowledgeReader(
        parse_tsid(context.turn.workspace_id), parse_tsid(context.turn.requested_by)
    ), parse_tsid(project_id)


def _knowledge(deps: ToolDeps) -> ProjectKnowledge:
    if deps.knowledge is None:
        raise ValueError("프로젝트 지식 도구에는 조회 제공자가 필요합니다")
    return deps.knowledge


def _page(after: str | None, limit: int) -> KnowledgePage:
    return KnowledgePage(parse_tsid(after) if after is not None else None, limit)


def _optional_page(after: str | None, limit: int) -> KnowledgePage | None:
    if limit == 0:
        if after is not None:
            raise ValueError("생략한 페이지의 이어 읽기 위치는 사용할 수 없습니다")
        return None
    return _page(after, limit)


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    budget = limits.tool_result_chars
    return (
        ToolSpec(
            "project.knowledge_list",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_list(deps, limits),
            budget,
            summarize=lambda _: "프로젝트 승인 항목 읽기",
        ),
        ToolSpec(
            "project.knowledge_detail",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_detail(deps, limits),
            budget,
            summarize=lambda _: "승인 관계와 근거 읽기",
        ),
        ToolSpec(
            "project.knowledge_summary",
            "project.knowledge",
            "read",
            None,
            lambda deps: build_summary(deps, limits),
            budget,
            summarize=lambda _: "프로젝트 개념 요약 읽기",
        ),
    )
