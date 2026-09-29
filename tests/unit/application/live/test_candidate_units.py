from heymoa.application.dto.live import (
    CandidateReason,
    CandidateVerdict,
    DraftQualifier,
    DraftUnit,
    SemanticTransition,
    TranscriptCluster,
    TranscriptClusterRole,
)
from heymoa.domain.value_objects.change import CitationRole, Operation
from heymoa.domain.value_objects.proposal import ProposalKind


def test_S1_중간_단위는_원장_ID_없이_지역_번호만_가진다() -> None:
    cluster = TranscriptCluster(1, (1, 2), (3,), TranscriptClusterRole.PROPOSITION_CANDIDATE)
    qualifier = DraftQualifier("민", "배포한다", "API", "확정", None, "금요일", None)
    draft = DraftUnit(
        1,
        cluster.ordinal,
        CandidateVerdict.ACCEPT,
        None,
        ProposalKind.ACTION_ITEM,
        "민이 API를 금요일에 배포한다",
        qualifier,
        ((2, CitationRole.SUPPORTS),),
        (3,),
    )
    transition = SemanticTransition(1, 1, (draft.ordinal,), Operation.CREATE, None, None)

    assert transition.drafts == (1,)
    assert not hasattr(cluster, "note_id")
    assert not hasattr(draft, "proposal_id")


def test_보류와_거절_사유는_자유문이_아니라_제한된_코드다() -> None:
    assert CandidateReason.AMBIGUOUS_ACCEPTANCE.value == "AMBIGUOUS_ACCEPTANCE"
