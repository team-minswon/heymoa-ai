from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.github import SPECS as GITHUB_SPECS
from heymoa.infrastructure.tools.linear import SPECS as LINEAR_SPECS
from heymoa.infrastructure.tools.notes import SPECS as NOTE_SPECS
from heymoa.infrastructure.tools.transcripts import SPECS as TRANSCRIPT_SPECS

__all__ = ["default_catalog"]


def default_catalog() -> ToolCatalog:
    return ToolCatalog((*NOTE_SPECS, *TRANSCRIPT_SPECS, *LINEAR_SPECS, *GITHUB_SPECS))
