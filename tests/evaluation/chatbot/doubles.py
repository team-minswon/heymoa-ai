"""챗봇 턴을 DB도 heymoa-server도 없이 돌리기 위한 대역들.

eval과 지연 측정 스크립트가 같이 씁니다. 두 벌을 두면 재는 대상이 갈라집니다.
"""

from collections.abc import Sequence
from typing import Any

import httpx

from heymoa.application.interfaces.transcript_search import (
    RetrievedHit,
    TranscriptIndex,
    TranscriptSearch,
)
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from tests.evaluation.chatbot.loading import ChatCase

__all__ = ["FakeSearch", "context_transport"]


def context_transport(case: ChatCase) -> httpx.MockTransport:
    """heymoa-server 대역. 노트 컨텍스트와 워크스페이스 목록을 케이스대로 돌려줍니다.

    **여기서 근거를 기록하지 않습니다.** 모델이 실제로 받은 것은 콜백이 잡습니다 —
    이 자리에서 잡으려면 도구·컨텍스트 조립이 하는 변환(목록 포맷·전사 자르기)을 손으로
    재현해야 하고, 변환이 하나 늘 때마다 어긋납니다 (APP-179).
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if "/workspaces/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {"notes": case.workspace_notes},
                    "error": None,
                },
            )
        # `/notes/{id}/context` — path의 note_id를 봅니다. workspace에서 모델이 검색 결과의
        # 노트를 `notes.read`로 확인할 때, 요청한 노트를 돌려줘야 실제 서비스와 같습니다.
        note_id = request.url.path.rstrip("/").split("/")[-2]
        note = case.note_bodies.get(note_id, case.note or {})
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "noteId": note_id,
                    "title": note.get("title", ""),
                    "meetingStatus": note.get("meetingStatus", "ENDED"),
                    "transcript": [
                        {"text": line, "startMs": i * 30000}
                        for i, line in enumerate(note.get("transcript", []))
                    ],
                    "analysis": note.get("analysis"),
                },
                "error": None,
            },
        )

    return httpx.MockTransport(handler)


class FakeSearch(TranscriptIndex, TranscriptSearch):
    """검색 결과를 케이스가 준 대로 돌려줍니다.

    **실제 pgvector가 아닙니다.** eval이 보는 건 임베딩 검색의 정확도가 아니라 모델의
    행동입니다 — 본문 질문에 `transcripts.search`를 고르는가, 결과에 근거해 답하는가.
    그래서 DB 없이 미리 심은 hit를 돌려줘서 모델이 진짜 결과를 받은 것처럼 굴게 합니다.

    **검색어가 hit 본문과 단어를 공유할 때만 답합니다.** 항상 주면 모델이 `query="회의"`처럼
    핵심어 없는 값으로 불러도 hit가 나와서, 무엇을 검색했는지가 검증되지 않습니다.
    """

    def __init__(self, hits: list[dict[str, Any]]) -> None:
        # **`RetrievedHit` 으로 감쌉니다.** 실물 lane 이 그것을 내고 RRF 가 `channels` 를
        # 읽습니다 — 맨 `SearchHit` 을 주면 도구가 AttributeError 로 터집니다.
        self._hits = [
            RetrievedHit(
                SearchHit(
                    note_id=str(h["noteId"]), text=str(h["text"]), start_ms=int(h["startMs"])
                ),
                frozenset({RetrievalChannel.VECTOR}),
            )
            for h in hits
        ]
        self._joined = " ".join(str(h["text"]) for h in hits)

    async def reindex(self, note_id: str, chunks: Sequence[Any]) -> None:
        """eval은 색인을 안 합니다. hit를 미리 들고 시작합니다."""

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        # **부분 문자열로 봅니다.** 정확 토큰 비교는 조사에서 깨집니다 — 검색어 "리팩터링"이
        # 본문 "리팩터링은"과 안 맞아 올바른 검색을 틀렸다고 봅니다.
        if not any(len(w) >= 2 and w in self._joined for w in query.split()):
            return []
        ids = set(scope.note_ids)
        # 실제 구현처럼 limit을 지킵니다 — 안 지키면 모델이 limit=0으로 잘못 불러도
        # eval만 hit를 줘서 실제 경로와 갈라집니다.
        return [found for found in self._hits if found.hit.note_id in ids][:limit]
