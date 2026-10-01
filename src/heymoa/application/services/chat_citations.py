"""채팅 답의 인용을 세는 그림자 관문입니다.

막지 않고 세기만 합니다. 코드가 확정할 수 있는 것은 표식 없는 줄과 없는 번호뿐이고,
그 줄이 근거로 뒷받침되는지는 판정이 필요합니다. 막는 쪽으로 바꿀지는 이 수치를 본 뒤 정합니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.services.chat_references import ChatReferences

__all__ = ["CitationCheck", "check_citations"]


@dataclass(frozen=True, slots=True)
class CitationCheck:
    claims: int
    """사용자에게 보이는 글자가 남는 답의 줄 수입니다."""

    uncited: int
    """그중 표식이 하나도 없는 줄 수입니다. 인사·되묻기처럼 표식이 없어야 맞는 줄도 섞입니다.

    번호 없이 온 근거(출처가 프로젝트 설명뿐인 개념 요약)를 출처를 말로 밝혀 옮긴 줄도 여기 셉니다.
    줄만 보고는 그 줄이 근거 있는 것인지 가를 수 없는 한계입니다."""

    unknown: int
    """번호표에 없는 번호를 가리킨 표식 수입니다. 0 이어야 합니다."""


def check_citations(claims: Sequence[Sequence[str]], references: ChatReferences) -> CitationCheck:
    """줄마다 붙은 번호표를 대화의 번호표와 맞춰 셉니다."""
    return CitationCheck(
        claims=len(claims),
        uncited=sum(1 for labels in claims if not labels),
        unknown=sum(1 for labels in claims for label in labels if not references.resolves(label)),
    )
