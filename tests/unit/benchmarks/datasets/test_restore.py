from pathlib import Path

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.datasets.restore import segment_id_of, to_transcript

ROOT = Path(__file__).resolve().parents[4] / "datasets"
SESSIONS = {
    item.session_id: item
    for item in load_sessions(load_card("synthetic-meetings-2", root=ROOT), root=ROOT).sessions
}


def test_전사로_되돌리면_발화_수가_같다() -> None:
    session = SESSIONS["syn-deploy-01"]
    assert len(to_transcript(session).segments) == len(session.utterances)


def test_화자_상태를_데이터에서_받는다() -> None:
    assert (
        to_transcript(SESSIONS["syn-deploy-01"]).speaker_state
        is SESSIONS["syn-deploy-01"].speaker_state
    )


def test_참가자를_화자에서_유도하지_않는다() -> None:
    assert to_transcript(SESSIONS["syn-pricing-01"]).participants == ("민형", "지원")


def test_식별자가_두_번_읽어도_같다() -> None:
    assert segment_id_of("syn-deploy-01", 1) == segment_id_of("syn-deploy-01", 1)


def test_세션이_다르면_식별자가_다르다() -> None:
    assert segment_id_of("syn-deploy-01", 1) != segment_id_of("syn-pricing-01", 1)


def test_모든_구간이_쓸_수_있다() -> None:
    assert all(segment.usable for segment in to_transcript(SESSIONS["syn-deploy-01"]).segments)
