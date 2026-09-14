"""데이터셋을 서버인 척 내주는 transport 입니다.

**port 를 대역으로 바꾸지 않고 transport 를 바꿉니다.** port 를 갈아끼우면 서버 어댑터와
wire 파싱이 실험에서 빠지는데, 그 둘이 계약을 지키는지가 실험이 답해야 할 것의 일부입니다.
여기를 바꾸면 `HttpLiveClient` 가 그대로 돌고 응답 검증도 제품 코드가 합니다.

모르는 경로는 404 로 답합니다. 조용히 빈 응답을 주면 실험이 "서버가 아무것도 안 줬다" 와
"목이 그 경로를 모른다" 를 구분하지 못합니다.
"""

import json
import re
from collections.abc import Callable, Mapping

import httpx

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.live.ledger import LedgerProposal
from benchmarks.server.responses import note_id_of, snapshot_body, success
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["build_transport"]

_SNAPSHOT = re.compile(r"^/internal/v1/notes/(?P<note>[0-9A-Z]{13})/transcript-analysis-snapshot$")


def build_transport(
    sessions: tuple[TranscriptSession, ...],
    *,
    proposals: Callable[[Tsid], tuple[LedgerProposal, ...]] | None = None,
) -> httpx.MockTransport:
    """세션들을 노트로 내주는 transport 를 만듭니다.

    Args:
        proposals: 회의마다 스냅숏에 실을 열린 명제를 냅니다. 안 주면 스냅숏에 명제가 없습니다.
    """
    by_note = {note_id_of(session).to_string(): session for session in sessions}

    def handle(request: httpx.Request) -> httpx.Response:
        snapshot = _SNAPSHOT.match(request.url.path)
        if snapshot is None:
            return _not_found(f"{request.url.path} 는 목 서버가 모르는 경로입니다")
        session = by_note.get(snapshot["note"])
        if session is None:
            return _not_found("note 를 찾을 수 없습니다", code="NOTE_NOT_FOUND")
        heads = proposals(note_id_of(session)) if proposals is not None else ()
        return _snapshot_response(session, request.url.params, heads)

    return httpx.MockTransport(handle)


def _snapshot_response(
    session: TranscriptSession, params: Mapping[str, str], proposals: tuple[LedgerProposal, ...]
) -> httpx.Response:
    after = int(params["afterSequence"])
    to_sequence = int(params["toSequence"])
    context_from = params.get("contextFromSequence")
    body = snapshot_body(
        session,
        from_sequence=after + 1,
        to_sequence=to_sequence,
        context_from_sequence=int(context_from) if context_from is not None else None,
        proposals=proposals,
    )
    return httpx.Response(200, json=success(body))


def _not_found(message: str, *, code: str = "NOT_FOUND") -> httpx.Response:
    return httpx.Response(
        404,
        content=json.dumps(
            {
                "success": False,
                "data": None,
                "error": {"code": code, "message": message, "details": None},
            }
        ),
        headers={"content-type": "application/json"},
    )
