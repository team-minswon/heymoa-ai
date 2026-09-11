from pathlib import Path

import pyarrow.parquet as parquet
from scripts.migration.store import write_rows, write_sessions

from benchmarks.datasets.card import DatasetCard
from benchmarks.datasets.loading import Origin, TranscriptSession, load_sessions


def _card(name: str) -> DatasetCard:
    return DatasetCard.model_validate(
        {
            "name": name,
            "unit": "session",
            "size": 1,
            "visibility": "structure_only",
            "access": "internal",
            "redistributable": False,
            "fetch": "검사에 쓰려고 만든 것입니다",
            "format": "parquet",
            "tier": "bronze",
            "license": "내부",
            "source": "검사",
            "collected_by": "손으로",
        }
    )


def _session() -> TranscriptSession:
    return TranscriptSession.model_validate(
        {
            "session_id": "s-1",
            "dataset": "쓴-것-1",
            "meeting_type": "team_meeting",
            "speaker_state": "LABELED",
            "participants": ["A"],
            "utterances": [
                {
                    "sequence": 1,
                    "speaker": "A",
                    "text": "배포를 미룹시다.",
                    "finalized_after_ms": 0,
                },
                {"sequence": 2, "speaker": None, "text": "좋습니다.", "finalized_after_ms": 0},
            ],
        }
    )


def test_쓴_세션을_로더가_그대로_읽는다(tmp_path: Path) -> None:
    session = _session()
    write_sessions((session,), tmp_path / "store" / "쓴-것-1")
    assert load_sessions(_card("쓴-것-1"), root=tmp_path).sessions == (session,)


def test_쓴_세션은_본문에서_읽었다고_남는다(tmp_path: Path) -> None:
    write_sessions((_session(),), tmp_path / "store" / "쓴-것-1")
    assert load_sessions(_card("쓴-것-1"), root=tmp_path).origin is Origin.STORE


def test_jsonl_을_모양_그대로_parquet_으로_옮긴다(tmp_path: Path) -> None:
    source = tmp_path / "queries.jsonl"
    source.write_text('{"a": 1, "b": "x"}\n{"a": 2, "b": "y"}\n', encoding="utf-8")
    target = write_rows(source, tmp_path / "store")
    assert parquet.read_table(target).to_pylist() == [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]
