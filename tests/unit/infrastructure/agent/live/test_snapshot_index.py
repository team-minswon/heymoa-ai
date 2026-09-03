"""DB 없는 harness 의 색인 대역 — 선별이 서는가.

replay CLI·eval·`verify_live_context.py` 에는 피드도 DB 도 없습니다. 대역이 실제 색인의
약속(`revision` 을 그대로 낸다)에서 벗어나면 신선도 판정이 후보를 전부 빼고, 그 harness
들은 **빈 shortlist 로 조용히 초록**이 됩니다 — 잰 것이 아무것도 없는 상태입니다.
"""

from dataclasses import replace

from heymoa.application.dto.live import ModelInput, Utterance
from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    SnapshotSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.interfaces.proposal_index import ShortlistProbe
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.retrieval import retrieve_proposals
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.agent.live.inputs.context import snapshot_proposals
from tests.doubles.ports import SnapshotShortlistIndex

NOTE = parse_tsid("0HZX2K7M9Q4AF")
_IDS = ("0K9GVJT2C4Q2A", "0K9GVJT2C4Q2B", "0K9GVJT2C4Q2C")


class _WordCodec(TokenCodec):
    @property
    def version(self) -> str:
        return "word:v1"

    def size_of(self, text: str) -> int:
        return len(text.split())

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        words = text.split()
        suffix = " ".join(words[-limit:])
        return suffix, text.rfind(suffix)


def _candidate(ordinal: int) -> CandidateHead:
    return CandidateHead(
        proposal_id=parse_tsid(_IDS[ordinal - 1]),
        ordinal=ordinal,
        revision=1,
        kind=ProposalKind.DECISION,
        status=ProposalStatus.OPEN,
        close_reason=None,
        content=f"후보 {ordinal}",
        created_sequence=ordinal,
        last_evidence_sequence=ordinal,
        ai_semantic_revision_count=0,
    )


def _snapshot(candidates: tuple[CandidateHead, ...]) -> ClassificationSnapshot:
    return ClassificationSnapshot(
        snapshot_key="a" * 64,
        note_id=NOTE,
        meeting_ended=False,
        max_sequence=20,
        boundary_sequence=None,
        from_sequence=20,
        to_sequence=20,
        batch=(SnapshotSegment(parse_tsid("0K9GVJT2C4Q2K"), 20, "배포를 미룹시다"),),
        context_from_sequence=None,
        before_sequence=(),
        candidates=candidates,
    )


async def _shortlist(index: SnapshotShortlistIndex, snapshot: ClassificationSnapshot) -> list[int]:
    measured = await index.measure_axes(ShortlistProbe(NOTE, "배포", None))
    model_input = ModelInput(
        window=(),
        batch=tuple(Utterance(s.segment_id, s.sequence, s.text, None) for s in snapshot.batch),
        proposals=(),
    )
    ordinals = {head.proposal_id: head.ordinal for head in snapshot.candidates}
    proposals = snapshot_proposals(snapshot)
    selected = retrieve_proposals(
        model_input, proposals, measured, _WordCodec(), ClassificationPolicy()
    )
    return [ordinals[item.proposal.id] for item in selected.proposals]


async def test_snapshot_색인은_후보를_신선도로_빼지_않습니다() -> None:
    snapshot = _snapshot((_candidate(1), _candidate(2)))

    assert await _shortlist(SnapshotShortlistIndex(snapshot.candidates), snapshot) == [1, 2]


async def test_snapshot_색인은_cycle마다_지금_snapshot을_봅니다() -> None:
    """`mirror` 가 안 돌면 두 번째 cycle 부터 새 후보가 색인에 없는 것으로 보입니다."""
    index = SnapshotShortlistIndex(_snapshot((_candidate(1),)).candidates)
    later = _snapshot((_candidate(1), _candidate(2)))

    index.mirror(later)

    assert await _shortlist(index, later) == [1, 2]


async def test_회의별로_갈라_담습니다() -> None:
    """**동시 실행이 하나를 나눠 쓰면 세션 간 후보가 섞입니다.**

    replay 는 `--concurrency` 로 세션을 겹쳐 돌리는데, 마지막에 `mirror` 한 snapshot 이
    다른 세션의 질의에 답하면 평가가 오염됩니다.
    """
    index = SnapshotShortlistIndex()
    other = parse_tsid("0K9GVJT2C4Q2D")
    index.mirror(_snapshot((_candidate(1),)))
    index.mirror(replace(_snapshot((_candidate(2),)), note_id=other))

    measured = await index.measure_axes(ShortlistProbe(NOTE, "질의", None))

    assert [item.proposal_id for item in measured] == [_candidate(1).proposal_id]
