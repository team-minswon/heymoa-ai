import pytest

from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.proposition_definition import (
    CREATED_PROPOSITION_KINDS,
    proposition_definition,
)


def test_새_명제_종류는_다섯_가지_정의만_가집니다() -> None:
    assert CREATED_PROPOSITION_KINDS == (
        ProposalKind.DECISION,
        ProposalKind.ACTION_ITEM,
        ProposalKind.ISSUE,
        ProposalKind.STATUS_REPORT,
        ProposalKind.INSIGHT,
    )
    assert all(proposition_definition(kind).hard_negative for kind in CREATED_PROPOSITION_KINDS)


@pytest.mark.parametrize("kind", [ProposalKind.AGENDA, ProposalKind.QUESTION])
def test_안건과_질의는_새_명제_정의에서_거절합니다(kind: ProposalKind) -> None:
    with pytest.raises(ValueError, match="새 명제로 생성하지 않는 종류"):
        proposition_definition(kind)
