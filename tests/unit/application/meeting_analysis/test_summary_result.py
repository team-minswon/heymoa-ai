import pytest

from heymoa.application.dto.meeting_analysis.input import ProposalReference
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterMember,
    ClusterSentence,
    ClusterSet,
    ClusterSignals,
    MeetingCluster,
    ParagraphSlots,
    RelationKey,
    SummaryParagraph,
    SummaryResult,
    SummarySentence,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind

AGENDA = ProposalReference(Tsid(1), 1)
DECISION = ProposalReference(Tsid(2), 1)
INSIGHT = ProposalReference(Tsid(3), 1)
OUTSIDE = ProposalReference(Tsid(9), 1)
SUPPORTS = RelationKey(INSIGHT, DECISION, MeetingRelationKind.SUPPORTS_DECISION)
EMPTY_SLOTS = ParagraphSlots((), (), (), ())


def cluster(**changes: object) -> MeetingCluster:
    fields: dict[str, object] = {
        "ordinal": 1,
        "agenda": AGENDA,
        "members": (
            ClusterMember(DECISION, ProposalKind.DECISION, False),
            ClusterMember(INSIGHT, ProposalKind.INSIGHT, True),
        ),
        "relations": (SUPPORTS,),
        "also": (),
        "signals": ClusterSignals(2, 1, 0, 7),
        "center": AGENDA,
    }
    return MeetingCluster(**{**fields, **changes})  # type: ignore[arg-type]


def test_클러스터_신호는_구성원에서_센_값과_같아야_합니다() -> None:
    with pytest.raises(ValueError, match="신호"):
        cluster(signals=ClusterSignals(2, 2, 0, 7))


def test_클러스터_관계는_클러스터_밖을_가리킬_수_없습니다() -> None:
    with pytest.raises(ValueError, match="밖"):
        cluster(relations=(RelationKey(OUTSIDE, DECISION, MeetingRelationKind.BACKGROUND),))


def test_뿌리_없는_클러스터에는_안건_발화_순이_없습니다() -> None:
    with pytest.raises(ValueError, match="뿌리 없는"):
        cluster(agenda=None, center=DECISION)


def test_뿌리_안건이_있으면_가운데는_안건입니다() -> None:
    with pytest.raises(ValueError, match="가운데는 안건"):
        cluster(center=DECISION)


def test_명제는_한_클러스터에만_놓입니다() -> None:
    with pytest.raises(ValueError, match="한 클러스터"):
        ClusterSet((cluster(), cluster(ordinal=2)))


def test_클러스터가_없으면_헤드라인도_없어야_합니다() -> None:
    with pytest.raises(ValueError, match="헤드라인"):
        SummaryResult(ClusterSet(()), ClusterSentence("한 줄", (1,)), (), ())


def test_요약_문장은_짝_클러스터_안만_가리킵니다() -> None:
    paragraph = SummaryParagraph(
        1, "안건", EMPTY_SLOTS, (SummarySentence("결정했습니다.", (OUTSIDE,), ()),), ()
    )
    with pytest.raises(ValueError, match="밖"):
        SummaryResult(ClusterSet((cluster(),)), ClusterSentence("한 줄", (1,)), (), (paragraph,))


def test_단락은_클러스터마다_하나입니다() -> None:
    with pytest.raises(ValueError, match="단락"):
        SummaryResult(ClusterSet((cluster(),)), ClusterSentence("한 줄", (1,)), (), ())


def test_빈_회의의_요약은_비어_있습니다() -> None:
    assert SummaryResult(ClusterSet(()), None, (), ()).paragraphs == ()
