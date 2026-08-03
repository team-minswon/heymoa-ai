"""케이스가 통과할 수 있는 모양인가. 대역과 기대가 서로 맞는지를 무료로 봅니다.

기대를 적어 두고도 대역이 그 답을 못 주면 그 케이스는 **어떤 모델을 써도 못 지납니다.**
그것을 유료 회차에서 알면 회차 한 번이 통째로 낭비됩니다.

`test_chat_case_coverage.py`는 "자리마다 케이스가 있나"를 보고, 여기는 "그 케이스가
성립하나"를 봅니다.
"""

from typing import Any

import httpx
import pytest

from heymoa.domain.value_objects.search import NoteScope
from heymoa.infrastructure.agent.context.retrievers import for_kind
from heymoa.infrastructure.config.policies import load_chat_policy
from heymoa.infrastructure.server.context_source import HttpContextSource
from tests.evaluation.chatbot.harness import (
    FakeSearch,
    UnexpectedRequestError,
    case_turn,
    context_transport,
    provider_transport,
)
from tests.evaluation.chatbot.loading import CHAT_CASES, ChatCase, build_case

SEARCH = "transcripts.search"
SEARCHING = [case for case in CHAT_CASES if case.search_hits]
SEARCHING_IDS = [case.name for case in SEARCHING]


async def _scope(case: ChatCase) -> NoteScope:
    """그 턴의 검색 경계입니다. `tools/transcripts.py`가 실행 중에 만드는 것과 같습니다."""
    turn = case_turn(case, case.turns[0].user)
    excluded = for_kind(load_chat_policy().select(turn).spec.context).excluded_note(turn)
    async with httpx.AsyncClient(
        transport=context_transport(case), base_url="http://server"
    ) as client:
        allowed = await HttpContextSource(client, "eval").workspace_notes(turn.workspace_id)
    return NoteScope(
        turn.workspace_id,
        tuple(note_id for note_id in allowed.note_ids if note_id != excluded),
    )


@pytest.mark.parametrize("case", SEARCHING, ids=SEARCHING_IDS)
async def test_검색_hit의_노트가_검색_경계_안에_있다(case: ChatCase) -> None:
    """경계 밖의 노트를 심으면 검색은 **언제나 0건**입니다.

    경계는 워크스페이스 노트 목록에서 오고 현재 노트는 빠집니다. 케이스가
    `workspace_notes`를 안 적으면 목록이 비어서 아무 hit도 못 나옵니다.
    """
    scope = await _scope(case)

    assert {str(hit["noteId"]) for hit in case.search_hits} <= set(scope.note_ids)


@pytest.mark.parametrize("case", SEARCHING, ids=SEARCHING_IDS)
async def test_케이스가_적은_검색어로_대역이_hit을_준다(case: ChatCase) -> None:
    """모델이 케이스대로 완벽하게 불러도 0건이면, 그 케이스는 통과할 수 없습니다."""
    keywords = case.turns[0].tool_args.get(SEARCH, [])
    if not keywords:
        pytest.skip("이 케이스는 검색어 기대를 안 적었습니다")

    found = await FakeSearch(case.search_hits).find_similar(
        await _scope(case), " ".join(keywords), 5
    )

    assert found


# ── 대역의 마지막 방어선 ─────────────────────────────────────────────────


async def test_빈_match를_적은_stub은_모든_요청을_삼키지_않는다() -> None:
    """`all([])`이 참이라 `match`가 비면 그 stub이 아무 요청에나 답합니다.

    "빈 결과 성공"과 진짜 실패를 가르는 유일한 장치가 케이스 하나로 꺼집니다.
    """
    raw: dict[str, Any] = {
        "name": "합성 케이스",
        "why": "대역 검증",
        "profile": "workspace",
        "external": [{"match": [], "json": {"data": {}}}],
        "turns": [{"user": "무엇이 정해졌나요?", "expect": {}}],
    }
    transport = provider_transport(build_case(raw))

    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(UnexpectedRequestError):
            await client.post("https://api.linear.app/graphql", json={"query": "anything"})
