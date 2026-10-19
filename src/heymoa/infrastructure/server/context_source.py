import logging
from collections.abc import Mapping

import httpx
from pydantic import BaseModel

from heymoa.application.dto.notes import (
    NoteProposalsDto,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.policies.runtime import ServerReadRetryPolicy
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.read_retry import get_with_retry
from heymoa.infrastructure.server.schemas import NoteContextBody, WorkspaceNotesBody
from heymoa.infrastructure.server.schemas.context import (
    FeedRevisionBody,
    NoteTidyStatusBody,
    ProposalChangesBody,
    QueryTranscriptPageBody,
    TranscriptSegmentsBody,
)
from heymoa.infrastructure.server.schemas.note_summary import NoteReviewSummaryBody

__all__ = ["HttpContextSource"]

logger = logging.getLogger(__name__)

FEED_PAGE_LIMIT = 500
"""명제 피드와 전사 구간 한 번 읽기의 계약 상한입니다."""

MAX_FEED_PAGES = 20
"""피드를 몇 쪽까지 따라가나입니다. 회의 하나에 변경 만 건이면 실시간 lane 이 이미 비정상이라
고정합니다. 넘으면 자르지 않고 읽지 못한 것으로 봅니다 — 앞쪽만 접으면 옛 판이 지금 기준이 됩니다."""


class HttpContextSource(ContextSource):
    """`{success, data, error}` 봉투를 벗겨 `data`만 씁니다."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        retry: ServerReadRetryPolicy | None = None,
    ) -> None:
        self._client = client
        self._token = token
        self._retry = retry

    async def note(self, note_id: str) -> NoteSnapshotDto:
        body = await self._get(f"/internal/v1/notes/{note_id}/context", NoteContextBody)
        return body.to_snapshot()

    async def read_summary(self, note_id: str, turn: ChatTurn) -> NoteSummaryDto | None:
        path = f"/internal/v1/notes/{note_id}/meeting-review/summary"
        body = await self._get(
            path,
            NoteReviewSummaryBody,
            {"requestedBy": turn.requested_by_user_id, "turnId": turn.turn_id},
        )
        if body.status == "FAILED":
            raise ContextUnavailableError(f"{path}: 요약 생성 실패")
        return body.to_summary() if body.status == "SUCCEEDED" else None

    async def read_unnamed_speaker_count(self, note_id: str, turn: ChatTurn) -> int:
        body = await self._get(
            f"/internal/v1/notes/{note_id}/tidy-status",
            NoteTidyStatusBody,
            {"requestedBy": turn.requested_by_user_id, "turnId": turn.turn_id},
        )
        return body.unnamed_speaker_count

    async def read_recent_lines(
        self, note_id: str, turn: ChatTurn, limit: int
    ) -> tuple[SpokenLineDto, ...]:
        path = f"/internal/v2/notes/{note_id}/query/transcript"
        params = {"requestedBy": turn.requested_by_user_id, "turnId": turn.turn_id}
        first = await self._get(path, QueryTranscriptPageBody, params | {"limit": 1})
        if not first.has_more:
            return tuple(each.to_line() for each in first.segments)
        tail = await self._get(
            path,
            QueryTranscriptPageBody,
            params
            | {
                "limit": limit,
                "throughSequence": first.through_sequence,
                "afterSequence": max(0, first.through_sequence - limit),
            },
        )
        if tail.through_sequence != first.through_sequence:
            raise ContextUnavailableError(f"{path}: 전사 끝 순번이 요청과 다릅니다")
        return tuple(each.to_line() for each in tail.segments)

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotesDto:
        body = await self._get(f"/internal/v1/workspaces/{workspace_id}/notes", WorkspaceNotesBody)
        return WorkspaceNotesDto(
            workspace_id=workspace_id,
            notes=tuple(note.to_brief() for note in body.notes),
        )

    async def read_proposals(self, note_id: str) -> NoteProposalsDto:
        """피드를 처음부터 끝까지 읽어 접습니다. 쪽이 상한보다 덜 차면 끝입니다."""
        path = f"/internal/v1/notes/{note_id}/proposal-changes"
        revisions: list[FeedRevisionBody] = []
        params: dict[str, str | int] = {"limit": FEED_PAGE_LIMIT}
        for _ in range(MAX_FEED_PAGES):
            body = await self._get(path, ProposalChangesBody, params)
            revisions += [each for change in body.changes for each in change.revisions]
            if len(body.changes) < FEED_PAGE_LIMIT:
                return _fold(note_id, revisions, path)
            params["since"] = body.changes[-1].cursor
        raise ContextUnavailableError(f"{path}: 피드가 {MAX_FEED_PAGES}쪽을 넘었습니다")

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLineDto, ...]:
        """`first..last` 전부를 읽습니다. 한 번 읽기 상한(500줄)을 넘는 구간은 이어 읽습니다."""
        path = f"/internal/v1/notes/{note_id}/transcript"
        lines: list[SpokenLineDto] = []
        after = first - 1
        while after < last:
            params = {"after": after, "limit": min(last - after, FEED_PAGE_LIMIT)}
            body = await self._get(path, TranscriptSegmentsBody, params)
            inside = [each for each in body.segments if after < each.sequence <= last]
            if not inside:
                break
            lines += [each.to_line() for each in inside]
            after = inside[-1].sequence
        return tuple(lines)

    async def _get[B: BaseModel](
        self, path: str, body_type: type[B], params: Mapping[str, str | int] | None = None
    ) -> B:
        """네트워크·상태 코드·JSON·스키마 실패를 전부 여기서 좁힙니다.

        하나라도 밖으로 새면 컨텍스트 문제가 다른 실패 코드로 기록됩니다.
        """
        try:
            response = await get_with_retry(
                self._client,
                path,
                self._retry,
                headers={INTERNAL_TOKEN_HEADER: self._token},
                params=params,
            )
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if data is None:
                raise ContextUnavailableError(f"{path}: data가 비어 있습니다")
            return body_type.model_validate(data)
        except ContextUnavailableError:
            raise
        except Exception as exc:
            raise _unavailable(path, exc) from exc


def _fold(note_id: str, revisions: list[FeedRevisionBody], path: str) -> NoteProposalsDto:
    """판의 불변식과 같은 판의 일치는 우리 타입이 만들 때 봅니다. 어긋나면 읽지 못한 것입니다."""
    try:
        return NoteProposalsDto.from_revisions(
            note_id, ((each.proposal_id, each.to_revision()) for each in revisions)
        )
    except ValueError as error:
        raise _unavailable(path, error) from error


def _unavailable(path: str, error: Exception) -> ContextUnavailableError:
    """읽지 못한 자리를 로그에 남기고 도메인 예외로 좁힙니다.

    예외 원문을 메시지에 넣지 않습니다. 검증 실패 문자열에는 전사 본문이 통째로 담겨서
    일반 로그에 회의 녹취가 섞입니다. 원인은 `__cause__`로만. 채팅은 이 예외를 '못 읽음' 으로
    접고 로그를 안 남겨서, 어긋난 자리는 여기서 남깁니다.
    """
    logger.warning(
        "서버 컨텍스트를 읽지 못했습니다: path=%s error_type=%s %s",
        path,
        type(error).__name__,
        failure_where(error),
    )
    return ContextUnavailableError(f"{path}: {type(error).__name__}")
