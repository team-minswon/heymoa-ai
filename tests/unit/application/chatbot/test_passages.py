"""찾은 전사 조각을 회의 전사의 줄로 되짚는 규칙과, 질의 여럿의 결과를 합치는 규칙."""

from heymoa.application.dto.notes import PassageBudget, SpokenLine
from heymoa.application.interfaces.transcript_search import RetrievedHit
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.passages import fuse_hits, locate_passages
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.value_objects.search import SearchHit

NOTE = "0NOTEA0000001"
LINES = tuple(SpokenLine(f"말{at}", start_ms=at * 1000, speaker="서연") for at in range(10))
WIDE = PassageBudget(hits=10, around=1, chars=10_000)


def _hit(text: str, start_ms: int) -> SearchHit:
    return SearchHit(NOTE, text, start_ms)


def _texts(budget: PassageBudget, *hits: SearchHit) -> list[list[str]]:
    found, _ = locate_passages([(LINES, hits)], budget)
    return [[line.text for line in passage.lines] for passage in found[0]]


def test_여러_질의에_함께_걸린_것이_위로_온다() -> None:
    assert fuse_lists([["가", "나"], ["나", "다"]])[0] == "나"


def test_동점이면_먼저_나온_것이_앞이다() -> None:
    assert fuse_lists([["가"], ["나"]]) == ["가", "나"]


def test_같은_조각을_올린_레인을_합친다() -> None:
    vector = RetrievedHit(_hit("말1", 1000), frozenset({RetrievalChannel.VECTOR}))
    trigram = RetrievedHit(_hit("말1", 1000), frozenset({RetrievalChannel.TRIGRAM}))

    assert fuse_hits([[vector], [trigram]])[0].channels == {
        RetrievalChannel.VECTOR,
        RetrievalChannel.TRIGRAM,
    }


def test_조각이_덮는_줄에_앞뒤_줄을_붙인다() -> None:
    assert _texts(WIDE, _hit("말4", 4000)) == [["말3", "말4", "말5"]]


def test_여러_줄을_이은_조각은_그_줄을_다_덮는다() -> None:
    """색인 단위는 발화 몇 개를 빈칸 하나로 이은 것입니다."""
    assert _texts(WIDE, _hit("말4 말5 말6", 4000)) == [["말3", "말4", "말5", "말6", "말7"]]


def test_맞닿은_대목은_하나로_묶는다() -> None:
    assert _texts(WIDE, _hit("말2", 2000), _hit("말4", 4000)) == [
        ["말1", "말2", "말3", "말4", "말5"]
    ]


def test_대목은_관련도가_아니라_시간순이다() -> None:
    """번복이 나중 값이 위에 오면 거꾸로 읽힙니다."""
    assert _texts(WIDE, _hit("말8", 8000), _hit("말1", 1000))[0][0] == "말0"


def test_줄과_맞출_수_없는_조각은_본문_그대로_싣는다() -> None:
    """버리면 찾은 근거가 사라집니다."""
    assert _texts(WIDE, _hit("전사에 없는 말", 99_000)) == [["전사에 없는 말"]]


def test_시각이_같아도_본문이_다르면_다른_줄이다() -> None:
    assert _texts(WIDE, _hit("말이 다름", 4000)) == [["말이 다름"]]


def test_글자_상한을_넘는_조각은_싣지_않고_센다() -> None:
    narrow = PassageBudget(hits=10, around=0, chars=len("서연말1"))

    assert locate_passages([(LINES, [_hit("말1", 1000), _hit("말5", 5000)])], narrow)[1] == 1


def test_글자_상한은_회의_전체에_하나다() -> None:
    narrow = PassageBudget(hits=10, around=0, chars=len("서연말1"))
    found, _ = locate_passages([(LINES, [_hit("말1", 1000)]), (LINES, [_hit("말5", 5000)])], narrow)

    assert [len(each) for each in found] == [1, 0]
