from heymoa.application.dto.live_context import (
    CandidateHead,
    RenderedLine,
    ShortlistedCandidate,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    LineSource,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live.context import RenderedContext
from heymoa.infrastructure.agent.live.render import render_model_input
from heymoa.infrastructure.agent.live.shortlist import ShortlistResult


def test_model입력에는_id를_숨기고_ordinal과_line만_넣는다() -> None:
    segment_id = parse_tsid("0HZX2K7M9Q4AH")
    candidate_id = parse_tsid("0K9GVJT2C4Q2B")
    context = RenderedContext(
        window_texts=("이전 맥락",),
        batch_texts=("금요일에 배포합니다",),
        line_map=(
            RenderedLine(1, LineSource.WINDOW, segment_id, 1, 0, 5, "a" * 64),
            RenderedLine(2, LineSource.BATCH, segment_id, 2, 0, 11, "b" * 64),
        ),
    )
    head = CandidateHead(
        candidate_id=candidate_id,
        ordinal=1,
        revision=3,
        kind=CandidateKind.DECISION,
        status=CandidateStatus.OPEN,
        close_reason=None,
        content="목요일에 배포한다",
        created_sequence=1,
        last_evidence_sequence=1,
        ai_semantic_revision_count=1,
    )
    selected = ShortlistResult(
        heads=(head,),
        items=(ShortlistedCandidate(1, candidate_id, SelectionChannel.RECENT),),
    )

    rendered = render_model_input(context, selected)

    assert candidate_id.to_string() not in rendered
    assert segment_id.to_string() not in rendered
    assert "ordinal=1" in rendered
    assert "revision=3" in rendered
    assert "[line=1 source=WINDOW]" in rendered
    assert "[line=2 source=BATCH]" in rendered
