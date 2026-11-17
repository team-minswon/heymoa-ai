"""목 서버가 원장의 명제를 다음 스냅숏에 싣는지 제품 wire 파싱을 지나 봅니다."""

import httpx

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.live.ledger import ProposalLedger
from benchmarks.server.responses import note_id_of
from benchmarks.server.transport import build_transport
from heymoa.application.dto.live import ChangeDto, CitationDto, UtteranceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.server.live_client import HttpLiveClient
from tests.paths import DATASETS

SESSIONS = load_sessions(
    load_card("synthetic-live-meetings-22", root=DATASETS), root=DATASETS
).sessions
SESSION = SESSIONS[0]
NOTE = note_id_of(SESSION)
LAST = len(SESSION.utterances)


def _client(ledger: ProposalLedger) -> HttpLiveClient:
    transport = build_transport(SESSIONS, proposals=ledger.open_proposals)
    return HttpLiveClient(httpx.AsyncClient(transport=transport, base_url="http://server"), 40)


def _ledger() -> ProposalLedger:
    ledger = ProposalLedger()
    citation = CitationDto(UtteranceDto(Tsid(3), 3, "스테이징만", None), CitationRole.SUPPORTS)
    create = ChangeDto(
        0, Operation.CREATE, None, ProposalKind.DECISION, "스테이징만 자동화합니다", (citation,)
    )
    ledger.apply_changes(NOTE, (create,), from_sequence=1)
    return ledger


async def test_앞_배치가_세운_명제가_다음_스냅숏에_실린다() -> None:
    snapshot = await _client(_ledger()).load_snapshot(NOTE, from_sequence=7, to_sequence=LAST)
    assert [proposal.content for proposal in snapshot.proposals] == ["스테이징만 자동화합니다"]


async def test_원장을_안_물리면_스냅숏에_명제가_없다() -> None:
    transport = build_transport(SESSIONS)
    client = HttpLiveClient(httpx.AsyncClient(transport=transport, base_url="http://server"), 40)
    snapshot = await client.load_snapshot(NOTE, from_sequence=7, to_sequence=LAST)
    assert snapshot.proposals == ()
