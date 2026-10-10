"""heymoa 안의 읽기·쓰기 도구 묶음입니다. 연동 없이 쓰는 내부 도구라 `credential` 이 없습니다."""

from collections.abc import Mapping
from typing import Any

from langchain_core.tools import BaseTool

from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.heymoa.befores import PREPARES
from heymoa.infrastructure.tools.heymoa.calls import ARGS_DIGEST, args_digest
from heymoa.infrastructure.tools.heymoa.cards import card_of
from heymoa.infrastructure.tools.heymoa.names import read_names
from heymoa.infrastructure.tools.heymoa.reads import (
    READS,
    READS_BUNDLE,
    ReadOp,
    build_read,
    summarize_read,
)
from heymoa.infrastructure.tools.heymoa.writes import WRITES, WriteOp, build_write
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["tool_specs"]


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    return (
        *(_read_spec(op, limits) for op in READS),
        *(_write_spec(op, limits) for op in WRITES),
    )


def _read_spec(op: ReadOp, limits: RenderingLimits) -> ToolSpec:
    def build(deps: ToolDeps) -> BaseTool:
        return build_read(op, deps)

    return ToolSpec(
        name=op.name,
        bundle=READS_BUNDLE,
        kind="read",
        credential=None,
        build=build,
        max_chars=limits.tool_result_chars,
        summarize=summarize_read(op),
    )


def _write_spec(op: WriteOp, limits: RenderingLimits) -> ToolSpec:
    def build(deps: ToolDeps) -> BaseTool:
        return build_write(op, deps)

    return ToolSpec(
        name=op.name,
        bundle=op.bundle,
        kind="write",
        credential=None,
        build=build,
        max_chars=limits.tool_result_chars,
        summarize=lambda args: card_of(op, args),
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
    """카드에 적을 이름과, 카드를 만든 인자의 지문입니다. 쓰기 도구가 실행 때 지문을 대조합니다."""

    async def names(
        args: Mapping[str, Any], before: Any, deps: ToolDeps, context: AgentContext
    ) -> dict[str, str]:
        found = await read_names(args, before, deps.heymoa, context) if deps.heymoa else {}
        try:
            values = op.args.model_validate(args).model_dump(exclude={"runtime"})
        except ValueError:  # 모양이 틀린 인자는 지문 없이 둡니다. 도구가 같은 검증에서 멈춥니다.
            return found
        return {**found, ARGS_DIGEST: args_digest(values)}

    return names
