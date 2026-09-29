from benchmarks.grading.edges.edges import adopt, read_candidates
from tests.unit.benchmarks.grading.edges.trace import ACTION, DECISION, ISSUE, STATUS, trace_row


def _keys(threshold: float, limits: dict[str, int]) -> set[tuple[str, str, str]]:
    return {
        (edge.source.id, edge.relation, edge.target.id)
        for edge in adopt(read_candidates(trace_row()), threshold, limits)
    }


def test_물은_후보마다_간선_하나를_읽는다() -> None:
    assert len(read_candidates(trace_row())) == 4


def test_후보의_점수와_종류를_흔적에서_잇는다() -> None:
    (edge,) = [e for e in read_candidates(trace_row()) if e.relation == "IMPLEMENTS"]
    assert (edge.score, edge.target.kind, edge.target.content) == (
        0.55,
        "DECISION",
        "타임아웃을 5초로 올린다.",
    )


def test_출발_명제의_근거_발화를_잇는다() -> None:
    (edge,) = [e for e in read_candidates(trace_row()) if e.source.id == DECISION]
    assert edge.utterance == "[17] 민수: 그 카드사만 5초로 올리죠."


def test_점수가_없는_흔적은_읽지_않는다() -> None:
    row = trace_row()
    for asked in row["g8trace"]["asked"]:
        del asked["scores"]
    assert read_candidates(row) == ()


def test_흔적이_없는_줄은_읽지_않는다() -> None:
    assert read_candidates({"record": "usage"}) == ()


def test_문턱_아래_후보는_채택하지_않는다() -> None:
    assert _keys(0.3, {"ADDRESSES": 2, "IMPLEMENTS": 1}) == {
        (DECISION, "ADDRESSES", ISSUE),
        (ACTION, "ADDRESSES", STATUS),
        (ACTION, "IMPLEMENTS", DECISION),
    }


def test_채택_수는_질문마다_점수_높은_순으로_자른다() -> None:
    assert (ACTION, "ADDRESSES", ISSUE) not in _keys(0.2, {"ADDRESSES": 1, "IMPLEMENTS": 1})


def test_채택_수_안이면_문턱을_넘은_후보를_모두_받는다() -> None:
    assert (ACTION, "ADDRESSES", ISSUE) in _keys(0.2, {"ADDRESSES": 2, "IMPLEMENTS": 1})
