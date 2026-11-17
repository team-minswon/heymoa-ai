"""누적 명제 요약과 병합 전 기준 요약을 같은 전사 위에 놓는지 봅니다."""

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.workflows.live import record_value
from benchmarks.live.ledger import ProposalLedger
from benchmarks.meeting.summary_loss import pair_input, summary_claims
from benchmarks.server.responses import note_id_of
from heymoa.application.dto.live import ChangeDto, CitationDto, UtteranceDto
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind


def _session() -> TranscriptSession:
    return TranscriptSession.model_validate(
        {
            "session_id": "summary-loss-1",
            "dataset": "synthetic-meetings-2",
            "meeting_type": "team_meeting",
            "speaker_state": "NAMED",
            "participants": ["민형"],
            "utterances": [
                {
                    "sequence": 1,
                    "speaker": "민형",
                    "text": "금요일에 배포합니다",
                    "finalized_after_ms": 0,
                }
            ],
        }
    )


def _candidate() -> dict[str, object]:
    session = _session()
    note_id = note_id_of(session)
    segment_id = segment_id_of("summary-loss-1", 1)
    citation = CitationDto(
        UtteranceDto(segment_id, 1, "금요일에 배포합니다", 0), CitationRole.SUPPORTS
    )
    create = ChangeDto(
        0, Operation.CREATE, None, ProposalKind.DECISION, "금요일에 배포합니다", (citation,)
    )
    ledger = ProposalLedger()
    ledger.apply_changes(note_id, (create,), from_sequence=1)
    proposal = record_value(ledger.proposals(note_id)[0])
    proposal_id = proposal["id"]
    sentence = {"text": "금요일에 배포합니다", "proposals": [{"id": proposal_id}]}
    summary = {
        "headline": "금요일 배포",
        "decisions": [],
        "sections": [
            {"ordinal": 1, "description": [sentence], "conclusions": [], "open_items": []}
        ],
    }
    return {
        "condition": "candidate",
        "case_id": "summary-loss-1",
        "ok": True,
        "batches": [{"from": 1, "to": 1, "proposals": [proposal]}],
        "regions": {"SUMMARY": {"result": summary}},
    }


def test_누적_명제의_인용을_요약_주장_근거로_되살린다() -> None:
    (statements,) = summary_claims(_candidate(), _session())
    assert statements.citations[("section-1", 1)] == (1,)


def test_서로_다른_자리의_요약을_짝비교_입력으로_잇는다() -> None:
    baseline = {
        "condition": "baseline",
        "case_id": "summary-loss-1",
        "sections": {"decisions": [{"content": "금요일에 배포합니다"}]},
    }
    subject = pair_input(_candidate(), _session(), baseline)
    assert subject.first.text == "금요일에 배포합니다"
    assert "금요일 배포" in subject.second.text
    assert subject.scope.is_complete()
