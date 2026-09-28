"""요약 초안의 해석·검증입니다. 문장 하나가 틀리면 영역 전체가 거절됩니다(부분 문장을 싣지 않습니다)."""

from dataclasses import replace

import pytest
from tests.unit.application.meeting_analysis.test_meeting_clusters import REF, RELATIONS
from tests.unit.application.meeting_analysis.test_meeting_clusters import meeting as cluster_meeting

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import RelationResult
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSentenceDraft,
    ParagraphDraft,
    SentenceDraft,
    SummaryDrafts,
    SummaryInput,
)
from heymoa.application.services.meeting_clusters import build_clusters
from heymoa.application.services.meeting_relation_graph import build_relation_graph
from heymoa.application.services.meeting_summary_screening import screen_summary

meeting = cluster_meeting


@pytest.fixture
def inputs(meeting: MeetingInput) -> SummaryInput:
    """클러스터 1 은 안건 A1 뿌리(D1·T1·I1·S1·N1), 클러스터 2 는 관계 없는 묶음(A2·A3·Q1)입니다."""
    graph = build_relation_graph(meeting, RelationResult((), RELATIONS), None)
    return SummaryInput(meeting, graph.result, build_clusters(meeting, graph), frozenset({1}))


def drafts(**changes: object) -> SummaryDrafts:
    fields: dict[str, object] = {
        "headline": ClusterSentenceDraft("한 줄", (1,)),
        "lead": (ClusterSentenceDraft("회의 전체.", (1, 2)),),
        "paragraphs": (
            ParagraphDraft(
                1, "모델이 쓴 주제", (SentenceDraft("결정을 실행한다.", ("D1", "T1"), (1,)),)
            ),
            ParagraphDraft(2, "남은 것", (SentenceDraft("질문이 남았다.", ("Q1",), ()),)),
        ),
    }
    return SummaryDrafts(**{**fields, **changes})  # type: ignore[arg-type]


def test_정상_초안은_골격과_미결을_얹은_결과가_됩니다(inputs: SummaryInput) -> None:
    result = screen_summary(inputs, drafts()).result
    first = result.paragraphs[0]
    assert (first.topic, first.open, first.sentences[0].relations[0].kind.value) == (
        "A1 내용",
        (REF["I1"],),
        "BELONGS_TO",
    )


def test_뿌리_있는_클러스터의_주제는_모델이_아니라_안건_본문입니다(inputs: SummaryInput) -> None:
    assert screen_summary(inputs, drafts()).result.paragraphs[0].topic == "A1 내용"


def test_뿌리_없는_클러스터에_주제가_없으면_거절합니다(inputs: SummaryInput) -> None:
    paragraphs = drafts().paragraphs
    with pytest.raises(ValueError, match="주제"):
        screen_summary(
            inputs, drafts(paragraphs=(paragraphs[0], replace(paragraphs[1], topic=" ")))
        )


@pytest.mark.parametrize(
    ("proposals", "relations", "message"),
    [
        ((), (), "명제 참조"),
        (("Q1",), (), "밖"),
        (("D9",), (), "명제"),
        (("D1",), (9,), "관계 번호"),
    ],
    ids=["참조 없음", "다른 클러스터의 라벨", "표에 없는 라벨", "표에 없는 관계 번호"],
)
def test_문장_하나가_틀리면_영역_전체를_거절합니다(
    inputs: SummaryInput, proposals: tuple[str, ...], relations: tuple[int, ...], message: str
) -> None:
    paragraphs = drafts().paragraphs
    broken = replace(paragraphs[0], sentences=(SentenceDraft("문장.", proposals, relations),))
    with pytest.raises(ValueError, match=message):
        screen_summary(inputs, drafts(paragraphs=(broken, paragraphs[1])))


def test_헤드라인이_없는_클러스터를_가리키면_거절합니다(inputs: SummaryInput) -> None:
    with pytest.raises(ValueError, match="헤드라인"):
        screen_summary(inputs, drafts(headline=ClusterSentenceDraft("한 줄", (3,))))


def test_단락이_클러스터와_짝이_안_맞으면_거절합니다(inputs: SummaryInput) -> None:
    with pytest.raises(ValueError, match="단락"):
        screen_summary(inputs, drafts(paragraphs=drafts().paragraphs[:1]))


# 클러스터 1 을 두 단락으로 나눈 초안입니다. S1 은 어느 문장도 말하지 않습니다.
SPLIT = (
    ParagraphDraft(1, "결정과 근거", (SentenceDraft("결정했다.", ("D1", "N1"), (1,)),)),
    ParagraphDraft(1, "실행과 이슈", (SentenceDraft("실행한다.", ("T1", "I1"), ()),)),
)


def split(*paragraphs: ParagraphDraft) -> SummaryDrafts:
    return drafts(
        headline=ClusterSentenceDraft("한 줄", (1,)),
        paragraphs=(*(paragraphs or SPLIT), *drafts().paragraphs[1:]),
    )


def test_나눈_묶음은_그_자리에서_여러_클러스터와_단락이_되고_순번을_다시_매깁니다(
    inputs: SummaryInput,
) -> None:
    result = screen_summary(inputs, split()).result
    assert (
        [(c.ordinal, c.agenda, len(c.members)) for c in result.clustering.clusters],
        [p.topic for p in result.paragraphs],
        result.headline.clusters if result.headline else None,
    ) == (
        [(1, REF["A1"], 2), (2, REF["A1"], 3), (3, None, 3)],
        ["결정과 근거", "실행과 이슈", "남은 것"],
        (1, 2),
    )


def test_인용되지_않은_구성원은_관계로_이어진_구성원_곁에_붙습니다(inputs: SummaryInput) -> None:
    # S1 은 T1 의 진행 현황(REPORTS_PROGRESS)이라 둘째 단락으로 갑니다.
    result = screen_summary(inputs, split()).result
    assert [m.proposal for m in result.clustering.clusters[1].members] == [
        REF["T1"],
        REF["I1"],
        REF["S1"],
    ]


def test_관계도_없는_구성원은_발화_순으로_가장_가까운_구성원_곁에_붙습니다(
    inputs: SummaryInput,
) -> None:
    # 관계 없는 묶음(A2·A3·Q1)을 나눕니다. A3(발화 10)은 Q1(7)보다 A2(9)에 가까워 첫 단락으로 갑니다.
    free = replace(inputs, splittable=frozenset({2}))
    result = screen_summary(
        free,
        drafts(
            paragraphs=(
                drafts().paragraphs[0],
                ParagraphDraft(2, "안건들", (SentenceDraft("안건이 남았다.", ("A2",), ()),)),
                ParagraphDraft(2, "질문", (SentenceDraft("질문이 남았다.", ("Q1",), ()),)),
            )
        ),
    ).result
    assert [[m.proposal for m in c.members] for c in result.clustering.clusters[1:]] == [
        [REF["A2"], REF["A3"]],
        [REF["Q1"]],
    ]


def test_두_단락이_같은_명제를_말하면_먼저_말한_단락이_소속이고_뒤_인용은_뺍니다(
    inputs: SummaryInput,
) -> None:
    again = ParagraphDraft(1, "실행과 이슈", (SentenceDraft("실행한다.", ("T1", "D1"), ()),))
    result = screen_summary(inputs, split(SPLIT[0], again)).result
    # I1 은 인용되지 않았고 D1 의 배경이라 D1 을 따라 첫 단락으로 갑니다.
    assert (
        [m.proposal for m in result.clustering.clusters[0].members],
        result.paragraphs[1].sentences[0].proposals,
    ) == ([REF["D1"], REF["I1"], REF["N1"]], (REF["T1"],))


# 나눈 단락이 나누기 규칙에 걸리는 초안 셋입니다. 요약을 버리지 않고 그 묶음만 안 나눈 단락 하나로 합칩니다.
REJECTED_SPLITS = [
    pytest.param(
        frozenset({1}),
        (
            SPLIT[0],
            ParagraphDraft(
                1,
                "실행과 이슈",
                (SentenceDraft("실행한다.", ("T1",), ()), SentenceDraft("다시 결정.", ("D1",), ())),
            ),
        ),
        "다른 단락",
        id="뒤 단락 문장이 앞 단락 명제만 말함",
    ),
    pytest.param(
        frozenset({1}),
        (SPLIT[0], ParagraphDraft(1, "안건만", (SentenceDraft("안건을 다뤘다.", ("A1",), ()),))),
        "하나 이상",
        id="나눈 단락이 이 묶음의 명제를 말하지 않음",
    ),
    pytest.param(frozenset(), SPLIT, "나눠도 되지", id="나눠도 되지 않는 묶음을 나눔"),
]


@pytest.mark.parametrize(("splittable", "paragraphs", "rule"), REJECTED_SPLITS)
def test_나눈_단락이_규칙에_걸리면_그_묶음만_모델_문장을_모두_담은_단락_하나로_합칩니다(
    inputs: SummaryInput,
    splittable: frozenset[int],
    paragraphs: tuple[ParagraphDraft, ...],
    rule: str,
) -> None:
    screening = screen_summary(replace(inputs, splittable=splittable), split(*paragraphs))
    result = screening.result
    first = result.paragraphs[0]
    assert (
        [(c.ordinal, c.agenda, len(c.members)) for c in result.clustering.clusters],
        first.topic,
        [(s.text, s.proposals) for s in first.sentences],
        {ordinal: rule in str(error) for ordinal, error in screening.merged.items()},
    ) == (
        [(1, REF["A1"], 5), (2, None, 3)],
        "A1 내용",
        [
            (s.text, tuple(REF[label] for label in s.proposals))
            for p in paragraphs
            for s in p.sentences
        ],
        {1: True},
    )


@pytest.mark.parametrize(
    ("sentence", "message"),
    [
        (SentenceDraft("질문도 있다.", ("Q1",), ()), "클러스터 밖"),
        (SentenceDraft("실행한다.", ("T1",), (9,)), "관계 번호"),
    ],
    ids=["다른 클러스터의 라벨", "표에 없는 관계 번호"],
)
def test_합친_뒤에도_클러스터_밖을_가리키면_거절합니다(
    inputs: SummaryInput, sentence: SentenceDraft, message: str
) -> None:
    # 둘째 단락이 나누기 규칙에 걸려 합쳐진 뒤, 합친 단락에서 가운데 문장이 걸립니다.
    tangled = ParagraphDraft(
        1,
        "실행과 이슈",
        (
            SentenceDraft("실행한다.", ("T1",), ()),
            sentence,
            SentenceDraft("다시 결정.", ("D1",), ()),
        ),
    )
    with pytest.raises(ValueError, match=message):
        screen_summary(inputs, split(SPLIT[0], tangled))


def test_합친_묶음_옆의_나눈_묶음은_그대로_나뉘고_헤드라인의_옛_순번은_합친_묶음으로_옮깁니다(
    inputs: SummaryInput,
) -> None:
    # 뿌리 없는 묶음 2 를 셋으로 나누고 마지막 단락이 첫 단락의 A2 를 다시 말합니다. 빈 주제는 제목에서 뺍니다.
    tangled = (
        ParagraphDraft(2, "안건들", (SentenceDraft("안건이 남았다.", ("A2",), ()),)),
        ParagraphDraft(2, " ", (SentenceDraft("다른 안건도 있다.", ("A3",), ()),)),
        ParagraphDraft(
            2,
            "질문",
            (
                SentenceDraft("질문이 남았다.", ("Q1",), ()),
                SentenceDraft("안건을 다시 봤다.", ("A2",), ()),
            ),
        ),
    )
    screening = screen_summary(
        replace(inputs, splittable=frozenset({1, 2})),
        drafts(headline=ClusterSentenceDraft("한 줄", (2,)), paragraphs=(*SPLIT, *tangled)),
    )
    result = screening.result
    assert (
        [(c.ordinal, c.agenda, len(c.members)) for c in result.clustering.clusters],
        [p.topic for p in result.paragraphs],
        result.headline.clusters if result.headline else None,
        [sentence.clusters for sentence in result.lead],
        list(screening.merged),
    ) == (
        [(1, REF["A1"], 2), (2, REF["A1"], 3), (3, None, 3)],
        ["결정과 근거", "실행과 이슈", "안건들 · 질문"],
        (3,),
        [(1, 2, 3)],
        [2],
    )


def test_합칠_것이_없으면_합친_묶음도_없습니다(inputs: SummaryInput) -> None:
    assert screen_summary(inputs, split()).merged == {}
