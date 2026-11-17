"""채팅 답의 인용을 세는 그림자 관문을 담습니다."""

from collections.abc import Sequence
from dataclasses import dataclass

from heymoa.application.services.chat.chat_references import ChatReferences

__all__ = ["CitationCheck", "check_citations"]


@dataclass(frozen=True, slots=True)
class CitationCheck:
    claims: int
    """사용자에게 보이는 글자가 남는 답의 줄 수입니다."""

    uncited: int
    """그중 표식이 하나도 없는 줄 수입니다. 인사·되묻기처럼 표식이 없어야 맞는 줄도 섞입니다.

    번호 없이 온 근거(출처가 프로젝트 설명뿐인 개념 요약)를 출처를 말로 밝혀 옮긴 줄도 여기 셉니다.
    줄만 보고는 그 줄이 근거 있는 것인지 가를 수 없는 한계입니다."""

    unknown_labels: tuple[str, ...]
    """번호표에 없는 번호입니다. 표식마다 하나씩, 답에 나온 순서대로입니다. 비어야 합니다."""

    @property
    def unknown(self) -> int:
        """번호표에 없는 번호를 가리킨 표식 수입니다."""
        return len(self.unknown_labels)

    def is_failing(self, max_uncited_ratio: float | None) -> bool:
        """코드로 확정되는 실패인지 봅니다.

        Returns:
            없는 번호가 하나라도 있거나, 문턱을 줬을 때 표식 없는 줄의 비율이 문턱에 닿으면 True 입니다.
            줄이 없으면 비율은 보지 않습니다.
        """
        if self.unknown_labels:
            return True
        if max_uncited_ratio is None or not self.claims:
            return False
        return self.uncited / self.claims >= max_uncited_ratio


def check_citations(claims: Sequence[Sequence[str]], references: ChatReferences) -> CitationCheck:
    """줄마다 붙은 번호표를 대화의 번호표와 맞춰 셉니다."""
    return CitationCheck(
        claims=len(claims),
        uncited=sum(1 for labels in claims if not labels),
        unknown_labels=tuple(
            label for labels in claims for label in labels if not references.resolves(label)
        ),
    )
