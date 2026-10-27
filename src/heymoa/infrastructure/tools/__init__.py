from collections.abc import Mapping

from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.tools import (
    agendas,
    explorers,
    github,
    heymoa,
    linear,
    notes,
    plan,
    proposals,
    transcripts,
    web,
)
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["default_catalog"]


def default_catalog(
    limits: RenderingLimits, *, phrases: Mapping[str, str] | None = None
) -> ToolCatalog:
    """배포가 쓰는 도구 전부입니다. 결과 예산은 정책이 정합니다."""
    return ToolCatalog(
        (
            *notes.tool_specs(limits),
            *transcripts.tool_specs(limits),
            *proposals.tool_specs(limits),
            *agendas.tool_specs(limits),
            *explorers.tool_specs(limits),
            *plan.tool_specs(limits),
            *linear.tool_specs(limits),
            *github.tool_specs(limits),
            *heymoa.tool_specs(limits),
            *web.tool_specs(limits),
        ),
        phrases=phrases,
    )
