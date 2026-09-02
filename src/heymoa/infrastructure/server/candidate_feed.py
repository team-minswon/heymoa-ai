import httpx

from heymoa.application.dto.candidate_feed import (
    CandidateOperationPage,
    FeedEvidence,
    FeedOperation,
    FeedRevision,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.feed import CandidateOperationFeed
from heymoa.application.policies.runtime import FEED_PAGE_MAX_LIMIT
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    EvidenceRole,
)
from heymoa.infrastructure.server.live_context_mapping import input_tsid, parse_tsid_body
from heymoa.infrastructure.server.live_context_responses import failure, read, require_error
from heymoa.infrastructure.server.schemas.candidate_feed import (
    FeedChangeBody,
    FeedCitationBody,
    FeedRevisionBody,
    ProposalChangesBody,
)
from heymoa.infrastructure.server.schemas.envelope import SuccessResponse

__all__ = ["HttpCandidateFeed"]

MAX_LIMIT = FEED_PAGE_MAX_LIMIT
"""계약 상한입니다. 넘겨 보내면 400 이라 나가기 전에 여기서 막습니다.

정책이 기동에서 같은 값으로 먼저 막지만, 부르는 쪽이 정책을 안 거치는 값을 줄 수도
있어 마지막 가드로 남깁니다."""

_REAFFIRM = "REAFFIRM"
"""인용만 더하는 유일한 operation 입니다. 나머지는 revision 을 만듭니다."""

_RESOLVE = "RESOLVE"
"""여러 명제의 revision 을 한 행에 싣는 유일한 operation 입니다."""

_ERROR_CODES = {
    400: frozenset({"BAD_REQUEST"}),
    401: frozenset({"UNAUTHORIZED"}),
}


class HttpCandidateFeed(CandidateOperationFeed):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def operations(
        self, note_id: Tsid, *, since: str | None, limit: int
    ) -> CandidateOperationPage:
        note_wire = input_tsid(note_id)
        if not 1 <= limit <= MAX_LIMIT:
            raise LiveContractError("피드 limit이 계약 범위 밖입니다")
        path = f"/internal/v1/notes/{note_wire}/proposal-changes"
        params: dict[str, str | int] = {"limit": limit}
        if since is not None:
            params["since"] = since
        try:
            response = await self._client.get(path, params=params)
        except (httpx.InvalidURL, httpx.UnsupportedProtocol, httpx.LocalProtocolError) as error:
            raise LiveContractError(failure(path, error)) from error
        except httpx.RequestError as error:
            raise LiveRetryableError(failure(path, error)) from error
        except httpx.HTTPError as error:
            raise LiveContractError(failure(path, error)) from error
        # **discovery 와 이 호출 사이에 노트가 사라질 수 있습니다.** 계약 위반으로 다루면
        # 그 회의가 매 주기 같은 오류로 재시도합니다.
        if response.status_code == 404:
            require_error(response, path, "NOTE_NOT_FOUND")
            raise LiveSnapshotStoppedError(f"{path}: note를 찾을 수 없습니다")
        body = read(
            response, path, SuccessResponse[ProposalChangesBody], LiveRetryableError, _ERROR_CODES
        ).data
        if len(body.changes) > limit:
            raise LiveContractError(f"{path}: 응답 행 수가 limit을 넘었습니다")
        return CandidateOperationPage(tuple(_operation(item, path) for item in body.changes))


def _operation(body: FeedChangeBody, path: str) -> FeedOperation:
    """행 하나가 그 operation 의 모양인지 봅니다.

    **operation 을 버리고 필드만 보면 모순된 행이 통과합니다.** AMEND 에 인용이 실려
    오거나 REAFFIRM 에 revision 이 실려 오면 우리가 모르는 판이고, 그대로 받아 넣으면
    색인이 서버와 갈라집니다.

    행·판·인용의 `metadata` 는 우리가 보낸 것이 돌아오는 자리인데 색인이 아직 읽지
    않아 여기서 버립니다.
    """
    if bool(body.added_citations) != (body.added_citations_revision is not None):
        raise LiveContractError(f"{path}: addedCitations와 addedCitationsRevision이 안 맞습니다")
    if body.operation == _REAFFIRM:
        if body.revisions or not body.added_citations:
            raise LiveContractError(f"{path}: REAFFIRM이 인용만 더하는 모양이 아닙니다")
    elif body.added_citations or not body.revisions:
        # 빈 행은 발행하지 않는다는 계약입니다. 받아 넘기면 커서만 앞섭니다.
        raise LiveContractError(f"{path}: {body.operation}이 revision을 만드는 모양이 아닙니다")
    # **대상과 revision 이 맞아야 합니다.** 안 맞으면 남의 명제를 이 행으로 갱신하고
    # 커서만 앞섭니다. 여러 명제를 건드리는 것은 RESOLVE 뿐입니다.
    if body.operation == _RESOLVE:
        _check_closing(body, path)
    elif any(item.proposal_id != body.proposal_id for item in body.revisions):
        raise LiveContractError(f"{path}: {body.operation}에 다른 명제의 revision이 실렸습니다")
    return FeedOperation(
        cursor=body.cursor,
        candidate_id=parse_tsid_body(body.proposal_id, path),
        revisions=tuple(_revision(item, path) for item in body.revisions),
        added_evidence_revision=body.added_citations_revision,
        added_evidence=tuple(_citation(item, path) for item in body.added_citations),
    )


def _check_closing(body: FeedChangeBody, path: str) -> None:
    """RESOLVE 의 첫 revision 이 대상 질문을 닫는 것인지 봅니다.

    **여러 명제를 허용한다고 대조까지 면제하면 안 됩니다.** 종결 revision 이 빠지면
    그 질문은 색인에서 계속 열린 채로 남아 결과 명제와 나란히 shortlist 에 섭니다.
    """
    closing = body.revisions[0]
    if closing.proposal_id != body.proposal_id:
        raise LiveContractError(f"{path}: RESOLVE의 첫 revision이 대상 명제가 아닙니다")
    if closing.status != CandidateStatus.CLOSED or closing.close_reason != CloseReason.RESOLVED:
        raise LiveContractError(f"{path}: RESOLVE가 대상 질문을 RESOLVED로 안 닫습니다")


def _revision(body: FeedRevisionBody, path: str) -> FeedRevision:
    return FeedRevision(
        candidate_id=parse_tsid_body(body.proposal_id, path),
        revision=body.revision,
        kind=CandidateKind(body.kind),
        status=CandidateStatus(body.status),
        close_reason=CloseReason(body.close_reason) if body.close_reason else None,
        content=body.content,
        created_sequence=body.created_sequence,
        evidence=tuple(_citation(item, path) for item in body.citations),
    )


def _citation(body: FeedCitationBody, path: str) -> FeedEvidence:
    return FeedEvidence(
        segment_id=parse_tsid_body(body.segment_id, path),
        sequence=body.sequence,
        role=EvidenceRole(body.role),
    )
