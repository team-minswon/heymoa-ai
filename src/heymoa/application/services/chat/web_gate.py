"""웹 검색을 보내도 되는지 가르는 문입니다. 게이트웨이를 부르기 전에 도구가 이것을 부릅니다.

웹은 회의 안에서 확인할 것을 대신하지 않고, 비용을 위해서도 최소로 씁니다. 여는 경우는 둘뿐입니다 —
사용자가 웹을 요청했거나, 이번 턴의 탐색 보고가 못 찾았고 더 찾을 곳도 없다고 했을 때(CRAG 꼴)입니다.
"""

import unicodedata
from collections.abc import Collection
from enum import StrEnum

from heymoa.application.policies.chat import WebSearchSpec
from heymoa.application.services.chat.chat_references import ChatReferences

__all__ = ["WebReason", "WebRefusal", "check_web_search"]


class WebReason(StrEnum):
    """모델이 도구 인자 `reason` 으로 밝히는, 웹을 여는 까닭입니다."""

    USER_REQUEST = "user_request"
    """사용자가 이번 질문에서 웹·인터넷 검색을 직접 요구했습니다. 회의 탐색을 거치지 않아도 됩니다."""

    NOT_IN_MEETINGS = "not_in_meetings"
    """탐색 보고가 못 찾았고 더 찾을 곳도 없다고 했습니다."""


class WebRefusal(StrEnum):
    CLOSED = "closed"
    LIMIT = "limit"
    TOO_LONG = "too_long"
    REFERENCE = "reference"
    PARTICIPANT = "participant"


def check_web_search(
    query: str,
    reason: str,
    *,
    spec: WebSearchSpec,
    unfound: Collection[str],
    sent: int,
    references: ChatReferences,
    participants: Collection[str],
) -> WebRefusal | None:
    """보내면 안 되는 까닭입니다. 보내도 되면 `None` 입니다.

    Args:
        unfound: 이번 턴 탐색 보고가 더 찾을 곳 없이 못 찾은 하위 질문입니다.
        sent: 이번 턴에 이미 보낸 검색 수입니다.
        participants: 이번 턴 범위 회의의 참여자 이름입니다. 검색어에 실리면 사람 이름이 밖으로 나갑니다.
    """
    if not _opens(reason, unfound):
        return WebRefusal.CLOSED
    if sent >= spec.searches_per_turn:
        return WebRefusal.LIMIT
    if len(query) > spec.query_chars:
        return WebRefusal.TOO_LONG
    plain = _plain(query)
    if references.labels_in(plain.upper()):
        return WebRefusal.REFERENCE
    squashed = _squashed(plain)
    if any(name and name in squashed for name in map(_squashed, participants)):
        return WebRefusal.PARTICIPANT
    return None


def _plain(text: str) -> str:
    """전각·호환 글자를 보통 글자로 펴고 보이지 않는 글자를 뺍니다. 검사를 글자 꼴로 비켜 가지 못하게 합니다."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(char for char in folded if unicodedata.category(char) != "Cf")


def _squashed(text: str) -> str:
    """이름 비교용입니다. 띄어 쓰거나 대소문자를 바꿔도 같은 이름입니다."""
    return "".join(_plain(text).split()).casefold()


def _opens(reason: str, unfound: Collection[str]) -> bool:
    """모르는 까닭은 열지 않습니다."""
    if reason == WebReason.USER_REQUEST:
        return True
    return reason == WebReason.NOT_IN_MEETINGS and bool(unfound)
