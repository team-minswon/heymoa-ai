"""명제 변경 피드 어댑터 — 계약 밖 응답을 어느 실패로 바꾸는가.

**갈래를 틀리면 격리가 안 됩니다.** 5xx 를 계약 위반으로 올리면 그 회의가 매 주기 같은
오류로 재시도하고, 계약 위반을 재시도로 올리면 깨진 응답을 영원히 다시 받습니다.
파싱이 통째로 실패한 것을 빈 페이지로 넘기면 커서만 앞서고 명제가 조용히 사라집니다.
"""

from copy import deepcopy
from typing import Any

import httpx
import pytest

from heymoa.application.dto.proposal_changes import ProposalChangePage
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
)
from heymoa.domain.value_objects.proposal import CloseReason
from heymoa.infrastructure.server.proposal_changes import MAX_LIMIT, HttpProposalChangeFeed

NOTE_ID = "0K9GVJT2C4Q2A"
CANDIDATE_ID = "0K9GVJT2C4Q2B"
OTHER_CANDIDATE_ID = "0K9GVJT2C4Q2D"
SEGMENT_ID = "0K9GVJT2C4Q2C"

CITATION: dict[str, Any] = {
    "segmentId": SEGMENT_ID,
    "sequence": 8,
    "role": "SUPPORTS",
    "metadata": {"confidence": 0.9},
}

REVISION: dict[str, Any] = {
    "proposalId": CANDIDATE_ID,
    "revision": 1,
    "kind": "DECISION",
    "status": "OPEN",
    "closeReason": None,
    "content": "금요일에 배포한다",
    "createdSequence": 8,
    "citations": [CITATION],
    "metadata": {"rubric": "A"},
}

OPERATION: dict[str, Any] = {
    "cursor": "1024",
    "operation": "CREATE",
    "proposalId": CANDIDATE_ID,
    "revisions": [REVISION],
    "addedCitationsRevision": None,
    "addedCitations": [],
    "metadata": {"channel": "RECENT"},
}


CLOSING: dict[str, Any] = {
    **REVISION,
    "kind": "QUESTION",
    "status": "CLOSED",
    "closeReason": "RESOLVED",
}
"""RESOLVE 가 첫 자리에 싣는 revision 입니다 — 답을 얻어 닫히는 그 질문입니다."""


def _resolve(*revisions: dict[str, Any]) -> dict[str, Any]:
    row = deepcopy(OPERATION)
    row["operation"] = "RESOLVE"
    row["revisions"] = list(revisions)
    return row


def _body(*operations: dict[str, Any]) -> dict[str, Any]:
    return {"success": True, "data": {"changes": list(operations)}, "error": None}


def _error(code: str) -> dict[str, Any]:
    return {
        "success": False,
        "data": None,
        "error": {"code": code, "message": "실패했습니다.", "details": None},
    }


def _feed(
    body: dict[str, Any], status: int = 200
) -> tuple[HttpProposalChangeFeed, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")
    return HttpProposalChangeFeed(client), seen


def _broken() -> tuple[HttpProposalChangeFeed, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        raise httpx.ConnectError("커넥션이 없습니다", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")
    return HttpProposalChangeFeed(client), seen


async def _operations(
    feed: HttpProposalChangeFeed, *, since: str | None = "1000", limit: int = 100
) -> ProposalChangePage:
    return await feed.changes(parse_tsid(NOTE_ID), since=since, limit=limit)


async def test_경로는_proposal_changes다() -> None:
    feed, seen = _feed(_body())

    await _operations(feed)

    assert seen[0].url.path == f"/internal/v1/notes/{NOTE_ID}/proposal-changes"


async def test_인용은_proposalId와_citations_어휘로_받아_안쪽_말로_옮깁니다() -> None:
    feed, _ = _feed(_body(OPERATION))

    page = await _operations(feed)

    revision = page.changes[0].revisions[0]
    assert (str(revision.proposal_id), str(revision.citations[0].segment_id)) == (
        CANDIDATE_ID,
        SEGMENT_ID,
    )


@pytest.mark.parametrize("where", ["row", "revision", "citation"])
async def test_metadata가_객체가_아니면_계약_위반입니다(where: str) -> None:
    """서버는 우리가 보낸 JSON 객체를 그대로 돌려줍니다. 문자열로 오면 뜻이 바뀐 것입니다."""
    row = deepcopy(OPERATION)
    if where == "row":
        row["metadata"] = "{}"
    elif where == "revision":
        row["revisions"][0]["metadata"] = "{}"
    else:
        row["revisions"][0]["citations"][0]["metadata"] = "{}"
    feed, _ = _feed(_body(row))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_커서와_상한을_질의로_보냅니다() -> None:
    feed, seen = _feed(_body())

    await _operations(feed)

    assert seen[0].url.query == b"limit=100&since=1000"


async def test_커서가_없으면_질의에_안_싣습니다() -> None:
    """`since` 를 빈 값으로 보내면 계약의 패턴 검사에 걸려 400 입니다."""
    feed, seen = _feed(_body())

    await _operations(feed, since=None)

    assert seen[0].url.query == b"limit=100"


async def test_한_operation이_여러_명제의_revision을_실어_옵니다() -> None:
    """RESOLVE 가 그 경로입니다 — 질문을 닫는 revision 뒤에 결과 명제들이 옵니다."""
    resolved = deepcopy(REVISION) | {"proposalId": OTHER_CANDIDATE_ID, "revision": 2}
    feed, _ = _feed(_body(_resolve(CLOSING, resolved)))

    page = await _operations(feed)

    assert [str(item.proposal_id) for item in page.changes[0].revisions] == [
        CANDIDATE_ID,
        OTHER_CANDIDATE_ID,
    ]


async def test_5xx는_다시_시도할_실패입니다() -> None:
    feed, _ = _feed(_error("INTERNAL"), 503)

    with pytest.raises(LiveRetryableError):
        await _operations(feed)


async def test_5xx_실패는_상태_코드를_싣습니다() -> None:
    """격리 로그가 원인을 싣는 자리입니다. 없으면 503 과 500 이 같은 줄로 보입니다."""
    feed, _ = _feed(_error("INTERNAL"), 503)

    with pytest.raises(LiveRetryableError) as caught:
        await _operations(feed)

    assert caught.value.status == 503


async def test_전송_실패는_다시_시도할_실패입니다() -> None:
    feed, _ = _broken()

    with pytest.raises(LiveRetryableError):
        await _operations(feed)


async def test_401은_자격_증명_실패입니다() -> None:
    """계약 위반으로 올리면 자격 증명이 고쳐질 때까지 매 주기 같은 오류를 냅니다."""
    feed, _ = _feed(_error("UNAUTHORIZED"), 401)

    with pytest.raises(LiveAuthError):
        await _operations(feed)


async def test_사라진_note는_멈춘_회의로_봅니다() -> None:
    """discovery 와 이 호출 사이에 노트가 지워질 수 있습니다."""
    feed, _ = _feed(_error("NOTE_NOT_FOUND"), 404)

    with pytest.raises(LiveSnapshotStoppedError):
        await _operations(feed)


async def test_404인데_error_code가_다르면_계약_위반입니다() -> None:
    feed, _ = _feed(_error("BAD_REQUEST"), 404)

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_모르는_필드가_오면_계약_위반입니다() -> None:
    """조용히 무시하면 server 가 뜻을 바꾼 것을 우리만 모릅니다."""
    feed, _ = _feed(_body(deepcopy(OPERATION) | {"supersededBy": "1025"}))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_필수_필드가_빠지면_계약_위반입니다() -> None:
    revision = {key: value for key, value in REVISION.items() if key != "createdSequence"}
    feed, _ = _feed(_body(deepcopy(OPERATION) | {"revisions": [revision]}))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_모르는_인용_역할은_계약_위반입니다() -> None:
    """열거형 밖의 값을 통과시키면 `CitationRole` 변환이 뒤에서 터집니다."""
    revision = deepcopy(REVISION) | {"citations": [CITATION | {"role": "IMPLIES"}]}
    feed, _ = _feed(_body(deepcopy(OPERATION) | {"revisions": [revision]}))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_인용만_있고_대상_revision이_없으면_계약_위반입니다() -> None:
    """어느 revision 에 붙일지 모르는 인용은 색인에 넣을 자리가 없습니다."""
    feed, _ = _feed(_body(deepcopy(OPERATION) | {"addedCitations": [CITATION]}))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_대상_revision만_있고_인용이_없으면_계약_위반입니다() -> None:
    feed, _ = _feed(_body(deepcopy(OPERATION) | {"addedCitationsRevision": 1}))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_요청한_수보다_많이_오면_계약_위반입니다() -> None:
    """페이지가 넘치면 커서 전진 규칙(상한 미만이면 끝)이 거짓말을 합니다."""
    second = deepcopy(OPERATION) | {"cursor": "1025"}
    feed, _ = _feed(_body(OPERATION, second))

    with pytest.raises(LiveContractError):
        await _operations(feed, limit=1)


async def test_계약_상한을_넘는_limit은_보내기_전에_막습니다() -> None:
    feed, seen = _feed(_body())

    with pytest.raises(LiveContractError):
        await _operations(feed, limit=MAX_LIMIT + 1)

    assert seen == []


REAFFIRM: dict[str, Any] = {
    "cursor": "1025",
    "operation": "REAFFIRM",
    "proposalId": CANDIDATE_ID,
    "revisions": [],
    "addedCitationsRevision": 1,
    "addedCitations": [CITATION],
    "metadata": {},
}


async def test_REAFFIRM에_revision이_실려_오면_계약_위반입니다() -> None:
    """REAFFIRM 은 revision 을 안 만듭니다. 실려 오면 우리가 모르는 판입니다."""
    row = deepcopy(REAFFIRM)
    row["revisions"] = [REVISION]
    feed, _ = _feed(_body(row))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_REAFFIRM에_인용이_없으면_계약_위반입니다() -> None:
    row = deepcopy(REAFFIRM)
    row["addedCitations"] = []
    row["addedCitationsRevision"] = None
    feed, _ = _feed(_body(row))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_REAFFIRM이_아닌데_인용이_실려_오면_계약_위반입니다() -> None:
    """인용을 더하는 것은 REAFFIRM 뿐입니다."""
    row = deepcopy(OPERATION)
    row["addedCitations"] = [CITATION]
    row["addedCitationsRevision"] = 1
    feed, _ = _feed(_body(row))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_revision도_인용도_없는_행은_계약_위반입니다() -> None:
    """빈 행은 발행하지 않는다는 계약입니다. 받으면 커서만 앞섭니다."""
    row = deepcopy(OPERATION)
    row["revisions"] = []
    feed, _ = _feed(_body(row))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_REAFFIRM은_그대로_통과합니다() -> None:
    feed, _ = _feed(_body(REAFFIRM))

    page = await _operations(feed)

    assert page.changes[0].added_citations_revision == 1


def _with_revision(**fields: Any) -> dict[str, Any]:
    row = deepcopy(OPERATION)
    row["revisions"] = [{**REVISION, **fields}]
    return row


async def test_열린_명제에_closeReason이_있으면_계약_위반입니다() -> None:
    feed, _ = _feed(_body(_with_revision(status="OPEN", closeReason="RETRACTED")))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_닫힌_명제에_closeReason이_없으면_계약_위반입니다() -> None:
    feed, _ = _feed(_body(_with_revision(status="CLOSED", closeReason=None)))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_QUESTION이_아닌데_RESOLVED로_닫히면_계약_위반입니다() -> None:
    """`RESOLVED` 는 질문이 답을 얻어 닫힌 것입니다. 다른 kind 에는 뜻이 없습니다."""
    feed, _ = _feed(_body(_with_revision(kind="DECISION", status="CLOSED", closeReason="RESOLVED")))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_QUESTION의_RESOLVED는_그대로_통과합니다() -> None:
    feed, _ = _feed(_body(_with_revision(kind="QUESTION", status="CLOSED", closeReason="RESOLVED")))

    page = await _operations(feed)

    assert page.changes[0].revisions[0].close_reason is CloseReason.RESOLVED


async def test_AMEND에_남의_명제_revision이_오면_계약_위반입니다() -> None:
    """**대상과 revision 이 안 맞으면 남의 명제를 이 행으로 갱신합니다.**

    그대로 받아 넣으면 색인이 서버와 갈라지는데 커서는 앞섭니다.
    """
    row = deepcopy(OPERATION)
    row["operation"] = "AMEND"
    row["revisions"] = [{**REVISION, "proposalId": OTHER_CANDIDATE_ID}]
    feed, _ = _feed(_body(row))

    with pytest.raises(LiveContractError):
        await _operations(feed)


async def test_RESOLVE는_여러_명제의_revision을_허용합니다() -> None:
    """질문을 닫는 revision 뒤에 결과 명제 revision 들이 옵니다."""
    feed, _ = _feed(_body(_resolve(CLOSING, {**REVISION, "proposalId": OTHER_CANDIDATE_ID})))

    page = await _operations(feed)

    assert len(page.changes[0].revisions) == 2


async def test_RESOLVE의_첫_revision이_대상_질문이_아니면_계약_위반입니다() -> None:
    """**대조를 통째로 면제하면 남의 명제가 첫 자리에 실려도 통과합니다.**"""
    feed, _ = _feed(_body(_resolve({**CLOSING, "proposalId": OTHER_CANDIDATE_ID}, REVISION)))

    with pytest.raises(LiveContractError):
        await _operations(feed)


@pytest.mark.parametrize(
    "closing",
    [
        {"status": "OPEN", "closeReason": None},
        {"status": "CLOSED", "closeReason": "RETRACTED"},
    ],
)
async def test_RESOLVE가_대상_질문을_RESOLVED로_안_닫으면_계약_위반입니다(
    closing: dict[str, Any],
) -> None:
    """**종결 revision 이 빠지면 그 질문이 색인에서 계속 열린 채로 남습니다.**

    결과 명제만 늘고 답을 얻은 질문이 shortlist 에 계속 서서, 같은 질문이 다시 분류됩니다.
    """
    feed, _ = _feed(_body(_resolve({**CLOSING, **closing})))

    with pytest.raises(LiveContractError):
        await _operations(feed)
