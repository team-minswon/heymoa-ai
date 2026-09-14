from benchmarks.datasets.card import load_card
from benchmarks.datasets.validate import problems_of
from benchmarks.meeting.cases import load_cases
from tests.paths import DATASETS

SMOKE = "synthetic-meeting-smoke-cases-6"


def test_고정_명제_픽스처_카드는_실물과_같다() -> None:
    assert problems_of(load_card(SMOKE, root=DATASETS), root=DATASETS) == ()


def test_고정_명제_픽스처는_smoke_폴더와_같은_파일을_읽는다() -> None:
    assert (DATASETS / "samples" / SMOKE).resolve() == (
        DATASETS.parent / "tests" / "fixtures" / "meeting_analysis" / "smoke"
    )


def test_고정_명제_픽스처_여섯을_회의_분석_입력으로_읽는다() -> None:
    assert len(load_cases(DATASETS / "samples" / SMOKE)) == 6
