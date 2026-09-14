import shutil
from pathlib import Path

import pytest
from scripts.migration.store import write_sessions

from benchmarks.datasets.card import Format, load_card
from benchmarks.datasets.fingerprint import (
    BodyCheck,
    body_check,
    body_sha_of,
    dataset_fingerprint,
    find_stale_sample_cases,
    find_stale_store_sessions,
    load_index_rows,
    sample_split,
)
from benchmarks.datasets.loading import Origin, load_sessions
from tests.paths import DATASETS

CARD = load_card("synthetic-meetings-2", root=DATASETS)
ROWS = load_index_rows(CARD, root=DATASETS)
STORE_CARD = CARD.model_copy(update={"format": Format.PARQUET})


def _stored(tmp_path: Path) -> Path:
    """샘플 세션을 store 본문으로 옮긴 데이터셋 뿌리입니다."""
    write_sessions(load_sessions(CARD, root=DATASETS).sessions, tmp_path / "store" / CARD.name)
    return tmp_path


def test_같은_parquet_을_두_번_읽어도_body_sha_가_같다(tmp_path: Path) -> None:
    root = _stored(tmp_path)
    first, second = (load_sessions(STORE_CARD, root=root).sessions[0] for _ in range(2))
    assert body_sha_of(first) == body_sha_of(second)


def test_store_세션이_색인의_body_sha_와_같으면_찾는_것이_없다(tmp_path: Path) -> None:
    sessions = load_sessions(STORE_CARD, root=_stored(tmp_path)).sessions
    rows = {each.session_id: {"body_sha": body_sha_of(each)} for each in sessions}
    assert find_stale_store_sessions(rows, sessions) == ()


def test_색인에_body_sha_가_있는데_읽은_세션이_없으면_찾는다(tmp_path: Path) -> None:
    sessions = load_sessions(STORE_CARD, root=_stored(tmp_path)).sessions
    rows = {each.session_id: {"body_sha": body_sha_of(each)} for each in sessions}
    assert find_stale_store_sessions(rows | {"s-gone": {"body_sha": "0" * 64}}, sessions) == (
        "s-gone",
    )


def test_store_행에_body_sha_가_없으면_본문을_검증하지_않았다고_남긴다() -> None:
    assert body_check(Origin.STORE.value, ROWS) is BodyCheck.UNVERIFIED


def test_store_행에_body_sha_가_있으면_store_본문을_검증했다고_남긴다() -> None:
    rows = {key: row | {"body_sha": "0" * 64} for key, row in ROWS.items()}
    assert body_check(Origin.STORE.value, rows) is BodyCheck.STORE_BODY_SHA


def test_body_sha_가_없는_색인의_지문은_예전_정의_그대로다() -> None:
    """지문은 기준선 비교에 쓰여, 정의가 바뀌면 옛 결과와 나란히 놓지 못합니다."""
    assert (
        dataset_fingerprint(CARD, ROWS)
        == "59ef1dba3ce84aeb7df3b8c78e4fb6b690e59f98508ef1f7dacaf026b0a70899"
    )


def test_body_sha_가_바뀌면_지문이_바뀐다() -> None:
    with_body = {key: row | {"body_sha": "0" * 64} for key, row in ROWS.items()}
    changed = with_body | {"syn-deploy-01": with_body["syn-deploy-01"] | {"body_sha": "1" * 64}}
    assert dataset_fingerprint(CARD, changed) != dataset_fingerprint(CARD, with_body)


def _copied_samples(tmp_path: Path) -> Path:
    shutil.copytree(DATASETS / "samples" / CARD.name, tmp_path / "samples" / CARD.name)
    return tmp_path


def test_레포_샘플_본문은_색인의_content_sha_와_같다() -> None:
    assert find_stale_sample_cases(CARD, ROWS, root=DATASETS) == ()


def test_샘플_본문이_색인과_다르면_그_케이스를_찾는다(tmp_path: Path) -> None:
    root = _copied_samples(tmp_path)
    with (root / "samples" / CARD.name / "syn-deploy-01.json").open("a", encoding="utf-8") as file:
        file.write("\n")
    assert find_stale_sample_cases(CARD, ROWS, root=root) == ("syn-deploy-01",)


def test_색인에_없는_샘플도_찾는다(tmp_path: Path) -> None:
    root = _copied_samples(tmp_path)
    assert find_stale_sample_cases(CARD, {}, root=root) == ("syn-deploy-01", "syn-pricing-01")


def test_색인_행을_세션_식별자로_읽는다() -> None:
    assert set(ROWS) == {"syn-deploy-01", "syn-pricing-01"}


def test_케이스_색인은_케이스_식별자로_읽는다() -> None:
    card = load_card("chatbot-golden-11", root=DATASETS)
    assert "note-refuses-absent" in load_index_rows(card, root=DATASETS)


def test_색인이_없으면_읽지_못한다(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_index_rows(CARD, root=tmp_path)


def test_색인_행_순서가_달라도_지문이_같다() -> None:
    reversed_rows = dict(reversed(ROWS.items()))
    assert dataset_fingerprint(CARD, reversed_rows) == dataset_fingerprint(CARD, ROWS)


def test_본문이_바뀌면_지문이_바뀐다() -> None:
    changed = ROWS | {"syn-deploy-01": ROWS["syn-deploy-01"] | {"content_sha": "0" * 64}}
    assert dataset_fingerprint(CARD, changed) != dataset_fingerprint(CARD, ROWS)


def test_카드_크기가_바뀌면_지문이_바뀐다() -> None:
    assert dataset_fingerprint(CARD.model_copy(update={"size": 3}), ROWS) != dataset_fingerprint(
        CARD, ROWS
    )


def test_분할_열이_없으면_분할_이름을_비운다() -> None:
    assert sample_split(ROWS, ROWS)["name"] is None


def test_분할_열이_없으면_이유를_남긴다() -> None:
    assert sample_split(ROWS, ROWS)["reason"]


def test_케이스가_한_분할에만_속하면_그_이름을_남긴다() -> None:
    split = {key: row | {"split": "bench"} for key, row in ROWS.items()}
    assert sample_split(split, split)["name"] == "bench"


def test_케이스가_여러_분할에_걸치면_분할_이름을_비운다() -> None:
    split = {
        "syn-deploy-01": ROWS["syn-deploy-01"] | {"split": "tune"},
        "syn-pricing-01": ROWS["syn-pricing-01"] | {"split": "bench"},
    }
    assert sample_split(split, split)["name"] is None


def test_케이스_목록이_다르면_케이스_목록_지문이_다르다() -> None:
    assert (
        sample_split(ROWS, ["syn-deploy-01"])["cases_sha"] != sample_split(ROWS, ROWS)["cases_sha"]
    )
