"""평가 셋 로더가 없는 것을 조용히 넘기지 않는지 봅니다. 빈 셋이 초록이면 안 잰 것을 잰 줄 압니다."""

import json
from pathlib import Path

import pytest

from tests.evaluation.live_context.retraction.dataset import (
    ROOT_ENV,
    RetractionEvalError,
    load_retraction_dataset,
)

SESSION = {
    "session": "S1",
    "utterances": [{"text": "배포는 금요일에 합니다", "finalized_after_ms": 0}],
}
ADJUDICATED = {"session": "S1", "seq": 10, "act": "RETRACT", "links_to": 4, "p": 2}
FIRST_PASS = {"session": "S1", "seq": 11, "act": "DISSENT", "links_to": 4, "p": 1}


def _root(tmp_path: Path, *, sessions: str, labels: str) -> dict[str, str]:
    (tmp_path / "raw").mkdir()
    (tmp_path / "curated").mkdir()
    (tmp_path / "raw" / "sessions.jsonl").write_text(sessions, encoding="utf-8")
    (tmp_path / "curated" / "labels.jsonl").write_text(labels, encoding="utf-8")
    return {ROOT_ENV: str(tmp_path)}


def test_경로_env가_없으면_실패한다() -> None:
    with pytest.raises(RetractionEvalError, match=ROOT_ENV):
        load_retraction_dataset({})


def test_라벨_파일이_없으면_실패한다(tmp_path: Path) -> None:
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "sessions.jsonl").write_text(json.dumps(SESSION), encoding="utf-8")

    with pytest.raises(RetractionEvalError, match="labels.jsonl"):
        load_retraction_dataset({ROOT_ENV: str(tmp_path)})


def test_판정된_라벨이_하나도_없으면_실패한다(tmp_path: Path) -> None:
    env = _root(tmp_path, sessions=json.dumps(SESSION), labels=json.dumps(FIRST_PASS))

    with pytest.raises(RetractionEvalError, match="판정된 라벨"):
        load_retraction_dataset(env)


def test_1차_라벨은_케이스로_안_쓴다(tmp_path: Path) -> None:
    env = _root(
        tmp_path,
        sessions=json.dumps(SESSION),
        labels=f"{json.dumps(ADJUDICATED)}\n{json.dumps(FIRST_PASS)}\n",
    )

    assert [case.sequence for case in load_retraction_dataset(env).cases] == [10]


def test_빈_줄이_섞여도_세션을_읽는다(tmp_path: Path) -> None:
    env = _root(
        tmp_path,
        sessions=f"\n{json.dumps(SESSION)}\n\n",
        labels=json.dumps(ADJUDICATED),
    )

    assert len(load_retraction_dataset(env).sessions) == 1
