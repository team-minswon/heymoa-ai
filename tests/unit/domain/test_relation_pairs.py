import pytest

from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.pairs import PairPolicyVo, PairResolution

_KINDS = frozenset({"EXPLAINS", "ADDRESSES"})


def test_우선_정책에는_남길_관계가_있어야_합니다() -> None:
    with pytest.raises(ValueError, match="keep"):
        PairPolicyVo(_KINDS, frozenset(), PairResolution.PREFER)


def test_도착_종류를_비우면_모든_종류에_적용됩니다() -> None:
    policy = PairPolicyVo(_KINDS, frozenset(), PairResolution.REVIEW)
    assert policy.applies(_KINDS, ProposalKind.QUESTION)


def test_도착_종류가_다르면_적용되지_않습니다() -> None:
    policy = PairPolicyVo(
        _KINDS, frozenset({ProposalKind.ISSUE}), PairResolution.PREFER, "EXPLAINS"
    )
    assert not policy.applies(_KINDS, ProposalKind.QUESTION)


def test_우선_정책이_아니면_남길_관계를_적지_않습니다() -> None:
    with pytest.raises(ValueError, match="keep"):
        PairPolicyVo(_KINDS, frozenset(), PairResolution.COEXIST, "TYPO")
