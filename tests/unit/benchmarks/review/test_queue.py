"""사람 큐 선별입니다. 두 계열이 갈린 것·경계·불확실·주입을 못 잡은 단위만 옵니다."""

import json
from pathlib import Path
from typing import Any

from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.review.annotation import AnchorAnnotation
from benchmarks.review.queue import (
    InjectedUnit,
    ReviewQueue,
    ReviewReason,
    select_review_items,
    write_review_queue,
)
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.unit.benchmarks.review.anchors import anchor

QUEUE = load_settings(DEFAULT_SETTINGS).review_queue.model_copy(
    update={"large_gap": 2, "boundary_grades": (1, 5), "injection_min_drop": 1, "max_items": 10}
)


def _injected(baseline: int | None, injected: int | None) -> InjectedUnit:
    return InjectedUnit(
        "baseline", "syn-deploy-01", "batch-1-6", "live", "근거 발화 바꿔치기", baseline, injected
    )


def _select(
    annotations: list[AnchorAnnotation], injected: list[InjectedUnit] | None = None
) -> ReviewQueue:
    return select_review_items(annotations, injected or [], QUEUE)


def _reasons(
    annotations: list[AnchorAnnotation], injected: list[InjectedUnit] | None = None
) -> list[tuple[ReviewReason, ...]]:
    return [item.reasons for item in _select(annotations, injected).items]


def _lines(tmp_path: Path, queue: ReviewQueue) -> list[dict[str, Any]]:
    text = write_review_queue(tmp_path, queue).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_한쪽이_1_이나_5_인_불일치는_차이가_작아도_사람이_본다() -> None:
    assert _reasons([anchor(5, 4)]) == [(ReviewReason.BOUNDARY,)]


def test_등급_차가_크면_사람이_본다() -> None:
    assert _reasons([anchor(2, 4)]) == [(ReviewReason.DISAGREEMENT,)]


def test_가운데의_작은_불일치는_큐에_오지_않는다() -> None:
    assert _reasons([anchor(3, 4)]) == []


def test_합의해도_불확실_표시가_있으면_사람이_본다() -> None:
    uncertain = anchor(4, 4, reason="담당이 누구인지 불확실합니다")
    assert _reasons([uncertain]) == [(ReviewReason.AMBIGUOUS,)]


def test_확정_제외로_표시된_단위는_큐에_오지_않는다() -> None:
    assert _reasons([anchor(1, 5, limit="참조 명제가 없습니다")]) == []


def test_한쪽이_판정에_실패한_단위는_불일치로_세지_않는다() -> None:
    assert _reasons([anchor(None, 5)]) == []


def test_주입을_못_잡은_단위는_사람이_본다() -> None:
    assert _reasons([], [_injected(4, 4)]) == [(ReviewReason.INJECTION_MISSED,)]


def test_주입에_반응한_단위는_큐에_오지_않는다() -> None:
    assert _reasons([], [_injected(4, 2)]) == []


def test_등급이_빈_주입_단위는_못_잡음으로_세지_않는다() -> None:
    assert _reasons([], [_injected(4, None)]) == []


def test_상한을_넘친_수를_남긴다() -> None:
    queue = _select([anchor(1, 5)] * 12)
    assert (len(queue.items), queue.overflow) == (10, 2)


def test_상한에_걸리면_주입을_못_잡은_단위를_먼저_남긴다() -> None:
    capped = QUEUE.model_copy(update={"max_items": 1})
    queue = select_review_items([anchor(1, 5)], [_injected(4, 4)], capped)
    assert queue.items[0].reasons == (ReviewReason.INJECTION_MISSED,)


def test_큐_파일은_결과_폴더의_사람_큐_자리에_쓴다(tmp_path: Path) -> None:
    path = write_review_queue(tmp_path, _select([anchor(1, 5)]))
    assert path == ExperimentFolder(tmp_path).review_queue


def test_큐_파일은_항목_줄_뒤에_요약_줄_하나다(tmp_path: Path) -> None:
    lines = _lines(tmp_path, _select([anchor(1, 5)], [_injected(4, 4)]))
    assert [line["kind"] for line in lines] == ["item", "item", "summary"]


def test_큐_파일의_요약_줄에_넘친_수와_상한을_남긴다(tmp_path: Path) -> None:
    summary = _lines(tmp_path, _select([anchor(1, 5)] * 12))[-1]
    assert (summary["overflow"], summary["cap"]) == (2, 10)


def test_큐_파일의_항목은_들어온_까닭을_적는다(tmp_path: Path) -> None:
    item = _lines(tmp_path, _select([anchor(5, 4)]))[0]
    assert item["reasons"] == ["등급 경계 불일치"]


def test_큐_파일의_주석_둘은_모델_초안으로_표시한다(tmp_path: Path) -> None:
    item = _lines(tmp_path, _select([anchor(5, 4)]))[0]
    assert [a["interpretation"] for a in item["annotations"]] == ["모델 초안", "모델 초안"]


def test_큐_파일의_주입_항목은_기준과_주입_등급을_싣는다(tmp_path: Path) -> None:
    item = _lines(tmp_path, _select([], [_injected(4, 4)]))[0]
    assert item["injection"] == {"name": "근거 발화 바꿔치기", "baseline": 4, "injected": 4}
