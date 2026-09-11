from pathlib import Path

import pyarrow.parquet as parquet
from scripts.migration.notes import read_note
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


_TABLE_NOTE = """# 112th Meeting

**Attendees:**

| Name              | Abbreviation | Organization |
|-------------------|--------------|--------------|
| Chris de Almeida  | CDA          | IBM          |

CDA: 안건을 시작합니다.
"""


def test_표_명단의_약칭_화자를_이름으로_맺는다() -> None:
    assert read_note(_TABLE_NOTE).utterances[0].speaker == "Chris de Almeida"


def test_전부_맺히면_NAMED_다() -> None:
    assert read_note(_TABLE_NOTE).speaker_state == "NAMED"


def test_목록_명단의_괄호_약칭을_맺는다() -> None:
    note = "### Attendees\n- Shu-yu Guo (SYG)\n\nSYG: 좋습니다.\n"
    assert read_note(note).utterances[0].speaker == "Shu-yu Guo"


def test_한_줄_명단의_첫_이름을_맺는다() -> None:
    note = "Present: Dan Appelquist, Yves\n\ndan: 시작하죠.\n"
    assert read_note(note).utterances[0].speaker == "Dan Appelquist"


def test_명단에_없는_화자는_적힌_그대로_남는다() -> None:
    note = "Present: Dan\n\nWH: 반대합니다.\n"
    assert read_note(note).utterances[0].speaker == "WH"


def test_하나라도_못_맺으면_LABELED_다() -> None:
    note = "Present: Dan\n\ndan: 네.\nWH: 반대합니다.\n"
    assert read_note(note).speaker_state == "LABELED"


def test_사람이_아닌_접두는_발화가_아니다() -> None:
    note = "Presenter: Dan\nNote: 녹화합니다\nFrom Micah to Everyone: 링크\nDan: 시작하죠.\n"
    assert len(read_note(note).utterances) == 1


def test_이어진_줄은_같은_발화다() -> None:
    note = "Dan: 첫 줄입니다.\n둘째 줄입니다.\n"
    assert read_note(note).utterances[0].text == "첫 줄입니다. 둘째 줄입니다."


def test_빈_줄_뒤의_문단은_앞_화자에게_붙지_않는다() -> None:
    note = "Dan: 제안합니다.\n\n회의가 끝났다.\n"
    assert read_note(note).utterances[0].text == "제안합니다."


def test_대화가_없으면_NONE_이다() -> None:
    assert read_note("# 안건\n\n- 예산\n- 일정\n").speaker_state == "NONE"


def test_첫_이름이_겹치면_맺지_않는다() -> None:
    note = "## Present\n* Michael Dawson\n* Michael Ficarra\n\nMichael: 반대합니다.\n"
    assert read_note(note).utterances[0].speaker == "Michael"
