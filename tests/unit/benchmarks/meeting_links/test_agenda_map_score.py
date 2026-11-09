"""연결 지도 지표가 정의서대로 엉뚱한 연결·끊김·건너뜀·애매를 가르는가. 모델은 부르지 않습니다."""

from benchmarks.meeting_links.agenda_map_score import latest, score, wilson, without_failed


def _answer(same: list[str], previous: str | None) -> dict[str, object]:
    return {"same": same, "previous": previous}


ROWS = [
    # 바로 앞 단계에 이음
    {
        "key": "b1",
        "source": "ami",
        "codex": _answer(["a1", "a2"], "a2"),
        "sonnet": _answer(["a2"], "a2"),
    },
    # 같은 줄기지만 이른 단계에 이음(건너뜀). 이른 단계 a1 을 한 계열만 같은 줄기로 봅니다
    {
        "key": "b2",
        "source": "ami",
        "codex": _answer(["a1", "a2"], "a2"),
        "sonnet": _answer(["a2"], "a2"),
    },
    # 무관인데 이음(엉뚱한 연결)
    {"key": "b3", "source": "icsi", "codex": _answer([], None), "sonnet": _answer([], None)},
    # 이어야 하는데 안 이음(끊김)
    {
        "key": "b4",
        "source": "icsi",
        "codex": _answer(["a3"], "a3"),
        "sonnet": _answer(["a3"], "a3"),
    },
    # 두 계열이 갈림(애매)
    {"key": "b5", "source": "icsi", "codex": _answer(["a3"], "a3"), "sonnet": _answer([], None)},
]
LINKS = {"b1": "a2", "b2": "a1", "b3": "a1", "b5": "a3"}


def test_엉뚱한_연결은_줄기_정확도에서_빠진다() -> None:
    accuracy = score(ROWS, LINKS)["전체"]["stream_accuracy_lenient"]
    assert (accuracy["hits"], accuracy["total"]) == (2, 3)


def test_엄격_줄기는_두_계열의_교집합이다() -> None:
    accuracy = score(ROWS, LINKS)["전체"]["stream_accuracy"]
    assert (accuracy["hits"], accuracy["total"]) == (1, 3)


def test_끊김은_줄기_회수에서_빠진다() -> None:
    recall = score(ROWS, LINKS)["전체"]["stream_recall"]
    assert (recall["hits"], recall["total"]) == (1, 3)


def test_건너뜀은_바로_앞_단계_정확도에서만_틀린다() -> None:
    previous = score(ROWS, LINKS)["전체"]["previous_accuracy"]
    assert (previous["hits"], previous["total"]) == (1, 3)


def test_갈린_안건은_애매로_센다() -> None:
    assert score(ROWS, LINKS)["icsi"]["ambiguous"] == 1


def test_가장_늦은_안건이_바로_앞_단계다() -> None:
    assert latest(["a1", "a3", "a2"], {"a1": (1, 2), "a2": (2, 1), "a3": (1, 5)}) == "a2"


def test_wilson_구간은_비율을_감싼다() -> None:
    low, high = wilson(8, 10)
    assert low < 0.8 < high


def test_failed_meetings_are_left_out_of_scoring() -> None:
    kept = without_failed([{"key": "m1#1"}, {"key": "m2#1"}], [{"meeting": "m1", "error": "x"}])

    assert [j["key"] for j in kept] == ["m2#1"]
