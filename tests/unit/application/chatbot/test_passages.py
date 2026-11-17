"""찾은 전사 조각에서 후보 줄 하나를 고르는 규칙과, 질의 여럿의 결과를 합치는 규칙."""

from heymoa.application.dto.notes import LineBudgetDto, SpokenLineDto
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.chat.search.passages import fuse_hits, open_windows, pick_lines
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.value_objects.search import SearchHitVo

NOTE = "0NOTEA0000001"
TEXTS = [
    "오늘 안건은 셋입니다.",
    "하역장 대기 얘기부터 하죠.",
    "차량 한 대당 하역장 대기는 평균 25분 안으로 잡겠습니다.",
    "네 좋습니다.",
    "다음은 야간 근무입니다.",
    "야간 근무는 둘이 맡습니다.",
]
LINES = tuple(
    SpokenLineDto(text, start_ms=at * 1000, speaker="다인") for at, text in enumerate(TEXTS)
)
WIDE = LineBudgetDto(hits=10, line_chars=200, chars=10_000)


def _chunk(first: int, last: int) -> SearchHitVo:
    """색인 단위입니다. 이어진 발화 몇 개를 빈칸 하나로 이은 것입니다."""
    text = " ".join(TEXTS[first : last + 1])
    return SearchHitVo(NOTE, text, first * 1000)


def _picked(queries: list[str], *hits: SearchHitVo, budget: LineBudgetDto = WIDE) -> list[str]:
    found, _ = pick_lines([(LINES, hits)], queries, budget)
    return [line.text for line in found[0]]


def test_여러_질의에_함께_걸린_것이_위로_온다() -> None:
    assert fuse_lists([["가", "나"], ["나", "다"]])[0] == "나"


def test_동점이면_먼저_나온_것이_앞이다() -> None:
    assert fuse_lists([["가"], ["나"]]) == ["가", "나"]


def test_같은_조각을_올린_레인을_합친다() -> None:
    hit = SearchHitVo(NOTE, TEXTS[1], 1000)
    vector = RetrievedHitDto(hit, frozenset({RetrievalChannel.VECTOR}))
    trigram = RetrievedHitDto(hit, frozenset({RetrievalChannel.TRIGRAM}))

    assert fuse_hits([[vector], [trigram]])[0].channels == {
        RetrievalChannel.VECTOR,
        RetrievalChannel.TRIGRAM,
    }


def test_조각이_덮는_줄_중_질의와_가장_많이_겹치는_줄_하나를_고른다() -> None:
    assert _picked(["하역장 대기 25분"], _chunk(0, 3)) == [TEXTS[2]]


def test_겹침이_같으면_앞_줄을_고른다() -> None:
    assert _picked(["하역장"], _chunk(0, 3)) == [TEXTS[1]]


def test_질의_여럿의_낱말을_같이_센다() -> None:
    assert _picked(["야간", "둘이 맡습니다"], _chunk(3, 5)) == [TEXTS[5]]


def test_조각마다_한_줄이고_받은_순서를_지킨다() -> None:
    """후보는 관련도 순서입니다. 시각은 줄마다 붙어 있어 번복은 시각으로 가립니다."""
    assert _picked(["야간 근무", "하역장 대기"], _chunk(4, 5), _chunk(0, 2)) == [
        TEXTS[4],
        TEXTS[1],
    ]


def test_같은_줄을_고른_조각은_한_번만_싣는다() -> None:
    assert _picked(["하역장 대기"], _chunk(0, 2), _chunk(1, 3)) == [TEXTS[1]]


def test_줄과_맞출_수_없는_조각은_본문을_한_줄로_싣는다() -> None:
    """버리면 찾은 근거가 사라집니다."""
    assert _picked(["없는"], SearchHitVo(NOTE, "전사에 없는 말", 99_000)) == ["전사에 없는 말"]


def test_긴_줄은_정책_길이로_자른다() -> None:
    narrow = LineBudgetDto(hits=10, line_chars=5, chars=10_000)

    assert _picked(["하역장 25분"], _chunk(2, 2), budget=narrow) == ["차량 한 …"]


def test_글자_상한을_넘는_후보는_싣지_않고_센다() -> None:
    narrow = LineBudgetDto(hits=10, line_chars=200, chars=len("다인" + TEXTS[0]))
    _, omitted = pick_lines([(LINES, [_chunk(0, 0), _chunk(4, 4)])], ["안건", "야간"], narrow)

    assert omitted == 1


def test_글자_상한은_회의_전체에_하나다() -> None:
    narrow = LineBudgetDto(hits=10, line_chars=200, chars=len("다인" + TEXTS[0]))
    found, _ = pick_lines([(LINES, [_chunk(0, 0)]), (LINES, [_chunk(4, 4)])], ["안건"], narrow)

    assert [len(each) for each in found] == [1, 0]


def _opened(seconds: list[int], around: int = 1) -> tuple[list[list[str]], list[int]]:
    windows, missing = open_windows(LINES, seconds, around)
    return [[line.text for line in window] for window in windows], missing


def test_시각의_줄과_앞뒤_줄을_연다() -> None:
    assert _opened([2])[0] == [TEXTS[1:4]]


def test_시각이_줄_사이면_그_시각에_말하던_줄을_연다() -> None:
    """후보 줄의 시각은 초까지라, 그 초 안의 줄이거나 그 전에 시작해 말하던 줄입니다."""
    late = tuple(SpokenLineDto(text, start_ms=at * 10_000) for at, text in enumerate(TEXTS))
    windows, _ = open_windows(late, [25], 0)

    assert [line.text for line in windows[0]] == [TEXTS[2]]


def test_겹치거나_맞닿은_구간은_하나로_묶는다() -> None:
    assert _opened([1, 3])[0] == [TEXTS[0:5]]


def test_떨어진_구간은_시간순으로_따로_연다() -> None:
    assert _opened([5, 0], around=0)[0] == [[TEXTS[0]], [TEXTS[5]]]


def test_전사_범위_밖의_시각은_못_연_시각으로_돌려준다() -> None:
    assert _opened([2, 99])[1] == [99]
