from pathlib import Path

import pytest
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import Origin, TranscriptSession, load_sessions
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[4] / "datasets"
CARD = load_card("synthetic-meetings-2", root=ROOT)


def test_본문이_없으면_샘플에서_읽는다() -> None:
    assert load_sessions(CARD, root=ROOT).origin is Origin.SAMPLES


def test_카드가_말한_크기만큼_있다() -> None:
    assert load_sessions(CARD, root=ROOT).complete


def test_화자_없는_발화를_그대로_싣는다() -> None:
    sessions = {item.session_id: item for item in load_sessions(CARD, root=ROOT).sessions}
    unlabelled = [line for line in sessions["syn-deploy-01"].utterances if line.speaker is None]
    assert len(unlabelled) == 1


def test_빈_발화는_거부한다() -> None:
    with pytest.raises(ValidationError):
        TranscriptSession.model_validate(
            {
                "session_id": "x",
                "dataset": "x",
                "register": "team_meeting",
                "speaker_state": "NAMED",
                "participants": [],
                "utterances": [
                    {"sequence": 1, "speaker": None, "text": "", "finalized_after_ms": 0}
                ],
            }
        )


def test_모르는_필드는_거부한다() -> None:
    with pytest.raises(ValidationError):
        TranscriptSession.model_validate(
            {
                "session_id": "x",
                "dataset": "x",
                "register": "team_meeting",
                "speaker_state": "NAMED",
                "participants": [],
                "utterances": [
                    {"sequence": 1, "speaker": None, "text": "말", "finalized_after_ms": 0}
                ],
                "낯선": 1,
            }
        )
