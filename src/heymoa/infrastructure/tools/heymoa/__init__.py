"""heymoa 안의 읽기·쓰기 도구 묶음입니다. 연동 없이 쓰는 내부 도구라 `credential` 이 없습니다."""

from collections.abc import Mapping
from typing import Any

from langchain_core.tools import BaseTool

from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.tools.card_texts import card_language
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.heymoa.befores import PREPARES
from heymoa.infrastructure.tools.heymoa.calls import ARGS_DIGEST, CARD_DIGEST, args_digest
from heymoa.infrastructure.tools.heymoa.cards import BEFORE, NAMED, card_of, title_of
from heymoa.infrastructure.tools.heymoa.graph_reads import GRAPHS
from heymoa.infrastructure.tools.heymoa.knowledge_reads import KNOWLEDGE_READS
from heymoa.infrastructure.tools.heymoa.meeting_reads import MEETINGS
from heymoa.infrastructure.tools.heymoa.names import read_names
from heymoa.infrastructure.tools.heymoa.query_reads import QUERIES
from heymoa.infrastructure.tools.heymoa.reads import (
    READS,
    ReadOp,
    build_read,
    describe_read,
    summarize_read,
)
from heymoa.infrastructure.tools.heymoa.writes import WRITES, WriteOp, build_write
from heymoa.infrastructure.tools.spec import ToolSpec
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["READ_OPERATIONS", "tool_specs"]

READ_OPERATIONS = (*READS, *QUERIES, *KNOWLEDGE_READS, *GRAPHS, *MEETINGS)


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    return (
        *(_read_spec(op, limits) for op in READ_OPERATIONS),
        *(_write_spec(op, limits) for op in WRITES),
    )


def _read_spec(op: ReadOp, limits: RenderingLimits) -> ToolSpec:
    def build(deps: ToolDeps) -> BaseTool:
        return build_read(op, deps, limits.tool_result_chars)

    return ToolSpec(
        name=op.name,
        bundle=op.bundle,
        kind="read",
        credential=None,
        build=build,
        max_chars=limits.tool_result_chars,
        summarize=summarize_read(op),
        describe=describe_read(op),
    )


def _write_spec(op: WriteOp, limits: RenderingLimits) -> ToolSpec:
    def build(deps: ToolDeps) -> BaseTool:
        return build_write(op, deps, _card_digest(op, deps.phrases))

    return ToolSpec(
        name=op.name,
        bundle=op.bundle,
        kind="write",
        credential=None,
        build=build,
        max_chars=limits.tool_result_chars,
        summarize=lambda _args: title_of(op),
        card=lambda args: card_of(op, args),
        prepare=_prepare(op.name),
        names=_names(op),
    )


def _prepare(name: str) -> Any:
    read = PREPARES.get(name)
    if read is None:
        return None

    async def prepare(args: Mapping[str, Any], deps: ToolDeps, context: AgentContext) -> Any:
        return await read(args, deps.heymoa, context) if deps.heymoa is not None else None

    return prepare


def _names(op: WriteOp) -> Any:
    """카드에 적을 이름과, 카드를 만든 인자·카드의 지문입니다. 쓰기 도구가 실행 때 두 지문을 대조합니다."""

    async def names(
        args: Mapping[str, Any], before: Any, deps: ToolDeps, context: AgentContext
    ) -> dict[str, str]:
        found = await read_names(args, before, deps.heymoa, context) if deps.heymoa else {}
        try:
            values = op.args.model_validate(args).model_dump(exclude={"runtime"})
        except ValueError:  # 모양이 틀린 인자는 지문 없이 둡니다. 도구가 같은 검증에서 멈춥니다.
            return found
        card = _card_digest(op, deps.phrases)(args, before, found)
        return {**found, ARGS_DIGEST: args_digest(values), CARD_DIGEST: card}

    return names


def _card_digest(op: WriteOp, phrases: Mapping[str, str]) -> Any:
    """사람이 본 카드의 지문입니다. 카드 전과 실행 때 같은 요청·바뀌기 전 값·이름 표로 다시 만들어 견줍니다."""

    def digest(args: Mapping[str, Any], before: Any, names: Mapping[str, str]) -> str:
        with card_language(phrases):
            return args_digest({"card": card_of(op, {**args, BEFORE: before, NAMED: dict(names)})})

    return digest
