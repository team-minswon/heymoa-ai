"""전사 검색 대역이 질의에 반응해 케이스 전사에서 찾는지입니다."""

from typing import Any

from benchmarks.chat.cases import EVAL_NOTE_ID, ChatCase, build_case
from benchmarks.chat.runtime.search import SEARCH_DOUBLES, FakeSearch
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.search import NoteScopeVo

_NOTE = "0NOTE0000001"
_OTHER = "0NOTE0000002"
_LINES = [
    "민형: 오늘은 정산 주기 얘기부터 하죠.",
    "하나: 환불 한도는 건당 50만 원으로 정했습니다.",
    "지원: 점심은 뭐 먹을까요.",
]


def _case(**raw: Any) -> ChatCase:
    bodies = {_NOTE: {"title": "결제 회의", "transcript": _LINES}}
    base = {"name": "c", "why": "w", "profile": "workspace", "turns": [], "note_bodies": bodies}
    return build_case(base | raw)


def _search(case: ChatCase, *, min_term_chars: int = 2) -> FakeSearch:
    return FakeSearch.from_case(case, min_term_chars=min_term_chars, line_interval_ms=1000)


async def _texts(
    search: FakeSearch, query: str, limit: int = 5, notes: tuple[str, ...] = (_NOTE,)
) -> list[str]:
    found = await search.find_similar(NoteScopeVo("0WS", notes), query, limit)
    return [each.hit.text for each in found]


async def test_질의와_겹치는_전사_줄을_돌려준다() -> None:
    assert await _texts(_search(_case()), "환불 한도", limit=1) == [_LINES[1]]


async def test_질의와_겹치지_않는_줄은_돌려주지_않는다() -> None:
    assert _LINES[2] not in await _texts(_search(_case()), "환불 한도")


async def test_더_많이_겹치는_줄이_먼저_온다() -> None:
    found = await _texts(_search(_case()), "정산 주기 환불")
    assert found[0] == _LINES[0]


async def test_받은_수만큼만_돌려준다() -> None:
    assert len(await _texts(_search(_case()), "정산 환불", limit=1)) == 1


async def test_범위_밖_회의록은_찾지_않는다() -> None:
    assert await _texts(_search(_case()), "환불 한도", notes=(_OTHER,)) == []


async def test_전사_줄의_시각은_노트_컨텍스트와_같은_간격이다() -> None:
    found = await _search(_case()).find_similar(NoteScopeVo("0WS", (_NOTE,)), "환불 한도", 1)
    assert found[0].hit.start_ms == 1000


async def test_케이스가_심은_검색_결과도_점수로_걸러_섞는다() -> None:
    hits = [
        {"noteId": _OTHER, "text": "환불 한도 재검토", "startMs": 0},
        {"noteId": _OTHER, "text": "디자인 리뷰", "startMs": 0},
    ]
    found = await _texts(_search(_case(search_hits=hits)), "환불 한도", notes=(_OTHER,))
    assert found == ["환불 한도 재검토"]


async def test_회의록을_붙인_케이스는_그_회의록_전사를_찾는다() -> None:
    case = _case(profile="note", note={"title": "주간", "transcript": ["배포 일정은 금요일입니다"]})
    assert await _texts(_search(case), "배포 일정", notes=(EVAL_NOTE_ID,)) == [
        "배포 일정은 금요일입니다"
    ]


async def test_받은_길이보다_짧은_검색어로는_답하지_않는다() -> None:
    assert await _texts(_search(_case(), min_term_chars=3), "환불") == []


_ENGLISH = [
    "Minhyung: Let's start with the settlement cycle.",
    "Hana: We set the refund limit at 500,000 won per case.",
    "Jiwon: The planet launch party is on Friday.",
]


def _english(lines: list[str] = _ENGLISH) -> FakeSearch:
    case = _case(note_bodies={_NOTE: {"title": "Payments", "transcript": lines}})
    return FakeSearch.from_case(case, min_term_chars=2, line_interval_ms=1000, language=Language.EN)


async def test_영어는_낱말_단위라_남의_낱말_속_조각에_맞지_않는다() -> None:
    assert await _texts(_english(), "plan") == []


async def test_영어는_굴절형도_같은_낱말로_찾는다() -> None:
    assert await _texts(_english(), "refunds limits", limit=1) == [_ENGLISH[1]]


async def test_영어_기능어만_든_질의는_아무_줄도_돌려주지_않는다() -> None:
    assert await _texts(_english(), "what is the") == []


async def test_검색_대역_이름은_언어마다_다르다() -> None:
    assert SEARCH_DOUBLES == {Language.KO: "lexical-ngram-v1", Language.EN: "lexical-word-v1"}
