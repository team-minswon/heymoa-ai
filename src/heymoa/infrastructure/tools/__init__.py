from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.tools import github, linear, notes, transcripts
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["default_catalog"]


def default_catalog(limits: RenderingLimits) -> ToolCatalog:
    """배포가 쓰는 도구 전부입니다. 결과 예산은 정책이 정합니다."""
    return ToolCatalog(
        (
            *notes.specs(limits),
            *transcripts.specs(limits),
            *linear.specs(limits),
            *github.specs(limits),
        )
    )
