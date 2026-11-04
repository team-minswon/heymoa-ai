"""실시간 정답 카드에서 요약 정답 카드를 쓰는 일을 작은 원천으로 돌려 봅니다. 모델은 부르지 않습니다."""

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import content_sha_of, load_index_rows
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.references import load_references
from benchmarks.datasets.restore import segment_id_of
from benchmarks.grading.models.families import Family
from benchmarks.live.gold.agreement import MeetingGold
from benchmarks.live.gold.dataset import GoldRelease, Split, write_gold_datasets
from benchmarks.live.gold.units import GoldUnit
from benchmarks.meeting.cases import load_cases
from benchmarks.meeting.gold import write_meeting_gold

TARGET = "ami-en-meeting-gold-tune-1"


def _session(session_id: str, lines: int = 30) -> TranscriptSession:
    return TranscriptSession.model_validate(
        {
            "session_id": session_id,
            "dataset": "ami-meetings-171",
            "meeting_type": "scenario",
            "speaker_state": "LABELED",
            "participants": ["A", "B"],
            "utterances": [
                {
                    "sequence": n,
                    "speaker": "AB"[n % 2],
                    "text": f"line {n}",
                    "finalized_after_ms": n,
                }
                for n in range(1, lines + 1)
            ],
        }
    )


def _unit(
    text: str,
    sequences: tuple[int, ...] = (1,),
    *,
    source: Family = Family.SOL,
    final_state: str = "standing",
) -> GoldUnit:
    return GoldUnit(source, text, "DECISION", "core", final_state, sequences)


def _source(root: Path, units: list[tuple[GoldUnit, bool]], session_id: str = "ES2003a") -> str:
    """`ami-meetings-171` 색인을 빌려 실시간 정답 카드 하나를 씁니다."""
    repo = Path("datasets")
    (root / "cards").mkdir(parents=True)
    (root / "cards" / "ami-meetings-171.yaml").write_bytes(
        (repo / "cards" / "ami-meetings-171.yaml").read_bytes()
    )
    (root / "index" / "ami-meetings-171").mkdir(parents=True)
    (root / "index" / "ami-meetings-171" / "meeting.jsonl").write_bytes(
        (repo / "index" / "ami-meetings-171" / "meeting.jsonl").read_bytes()
    )
    gold = MeetingGold(
        session_id,
        tuple(unit for unit, _ in units),
        tuple(agreed for _, agreed in units),
        0,
        failed=False,
    )
    (name,) = write_gold_datasets(
        root,
        "ami-meetings-171",
        [gold],
        {session_id: _session(session_id)},
        GoldRelease("gold-v1", "", "", ""),
        Split(0, 0.0),
    )
    return name


def _sample(root: Path, session_id: str = "ES2003a") -> dict[str, Any]:
    path = root / "samples" / TARGET / f"{session_id}.json"
    loaded: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return loaded


def _citations(sample: dict[str, Any]) -> list[str]:
    return [c["segmentId"] for c in sample["proposals"][0]["citations"]]


def test_meeting_gold_sol_계열의_일치_단위만_명제가_된다(tmp_path: Path) -> None:
    source = _source(
        tmp_path,
        [
            (_unit("kept"), True),
            (_unit("not agreed"), False),
            (_unit("other family", source=Family.SONNET), True),
        ],
    )

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    assert [p["content"] for p in _sample(tmp_path)["proposals"]] == ["kept"]


def test_meeting_gold_인용은_첫_가운데_마지막_발화_셋이다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a", (9, 2, 5, 7, 3)), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    assert _citations(_sample(tmp_path)) == [
        str(segment_id_of("ES2003a", sequence)) for sequence in (2, 5, 9)
    ]


def test_meeting_gold_발화가_둘이면_인용도_둘이다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a", (4, 8)), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    assert len(_citations(_sample(tmp_path))) == 2


def test_meeting_gold_인용_role_은_SUPPORTS_다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a", (1, 2, 3, 4)), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    roles = {c["role"] for c in _sample(tmp_path)["proposals"][0]["citations"]}
    assert roles == {"SUPPORTS"}


def test_meeting_gold_철회_단위는_철회로_닫힌_명제다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("gone", final_state="withdrawn"), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    (proposal,) = _sample(tmp_path)["proposals"]
    assert (proposal["status"], proposal["closeReason"]) == ("CLOSED", "RETRACTED")


def test_meeting_gold_샘플_바이트가_색인의_content_sha_와_같다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    rows = load_index_rows(load_card(TARGET, root=tmp_path), root=tmp_path)
    path = tmp_path / "samples" / TARGET / "ES2003a.json"
    assert rows["ES2003a"]["content_sha"] == content_sha_of(path)


def test_meeting_gold_케이스와_참조가_같은_id_로_찾힌다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    references = load_references(load_card(TARGET, root=tmp_path), root=tmp_path)
    assert references is not None
    assert set(load_cases(tmp_path / "samples" / TARGET)) == set(references)


def test_meeting_gold_케이스는_제품_회의_입력으로_읽힌다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a", (1, 2, 3)), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    case = load_cases(tmp_path / "samples" / TARGET)["ES2003a"]
    assert len(case.inputs.utterances) == 30


def test_meeting_gold_카드에_원천_카드와_지문을_남긴다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)])

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    assert f"derived_from: {source} (" in load_card(TARGET, root=tmp_path).description


def test_meeting_gold_정답_단위가_없으면_쓰지_않는다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)])
    (tmp_path / "store" / source / "gold" / "gold-v1" / "units.parquet").unlink()

    with pytest.raises(FileNotFoundError):
        write_meeting_gold(tmp_path, source, TARGET, "gold-v1")
    assert not (tmp_path / "cards" / f"{TARGET}.yaml").exists()


def test_meeting_gold_요약이_없는_회의가_있으면_쓰지_않는다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)], session_id="EN2001a")

    with pytest.raises(ValueError, match="EN2001a"):
        write_meeting_gold(tmp_path, source, TARGET, "gold-v1")
    assert not (tmp_path / "samples" / TARGET).exists()


def _without_summaries(root: Path, source: str, language: str) -> None:
    """운영 회의 원천처럼 색인에 사람 요약 칸이 없고 카드 언어가 다른 원천으로 바꿉니다."""
    (index,) = (root / "index" / source).glob("*.jsonl")
    rows = [json.loads(line) for line in index.read_text("utf-8").splitlines()]
    index.write_text(
        "".join(
            json.dumps({k: v for k, v in row.items() if "summary" not in k}) + "\n" for row in rows
        ),
        "utf-8",
    )
    card = root / "cards" / f"{source}.yaml"
    card.write_text(
        card.read_text("utf-8").replace("- language: en", f"- language: {language}"), "utf-8"
    )


def test_meeting_gold_사람_요약_칸이_없는_원천은_참조_없이_쓴다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)], session_id="EN2001a")
    _without_summaries(tmp_path, source, "ko")

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    assert (tmp_path / "samples" / TARGET / "EN2001a.json").is_file()


def test_meeting_gold_카드_언어는_원천_카드를_따른다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)], session_id="EN2001a")
    _without_summaries(tmp_path, source, "ko")

    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    assert "- language: ko" in load_card(TARGET, root=tmp_path).description


def test_meeting_gold_같은_이름의_카드가_있으면_덮어쓰지_않는다(tmp_path: Path) -> None:
    source = _source(tmp_path, [(_unit("a"), True)])
    write_meeting_gold(tmp_path, source, TARGET, "gold-v1")

    with pytest.raises(FileExistsError):
        write_meeting_gold(tmp_path, source, TARGET, "gold-v1")
