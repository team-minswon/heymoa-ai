import hashlib
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from benchmarks.datasets.card import Format, load_card
from benchmarks.datasets.loading import (
    EmptyDatasetError,
    Origin,
    TranscriptSession,
    load_sessions,
)
from tests.paths import DATASETS

CARD = load_card("synthetic-meetings-2", root=DATASETS)


def _session(**overrides: Any) -> dict[str, Any]:
    """규격을 지키는 세션 하나입니다. 어긴 자리만 덮어 무엇이 거절을 부르는지 드러냅니다."""
    return {
        "session_id": "syn-x",
        "dataset": "synthetic-meetings-2",
        "meeting_type": "team_meeting",
        "speaker_state": "NAMED",
        "participants": ["민형"],
        "utterances": [{"sequence": 1, "speaker": "민형", "text": "말", "finalized_after_ms": 0}],
    } | overrides


def test_규격을_지킨_세션은_선다() -> None:
    assert TranscriptSession.model_validate(_session()).session_id == "syn-x"


def test_본문이_없으면_샘플에서_읽는다() -> None:
    assert load_sessions(CARD, root=DATASETS).origin is Origin.SAMPLES


def test_카드가_말한_크기만큼_있다() -> None:
    assert load_sessions(CARD, root=DATASETS).is_complete


def test_화자_없는_발화를_그대로_싣는다() -> None:
    sessions = {item.session_id: item for item in load_sessions(CARD, root=DATASETS).sessions}
    unlabelled = [line for line in sessions["syn-deploy-01"].utterances if line.speaker is None]
    assert len(unlabelled) == 1


def test_빈_발화는_거부한다() -> None:
    broken = _session(
        utterances=[{"sequence": 1, "speaker": None, "text": "", "finalized_after_ms": 0}]
    )
    with pytest.raises(ValidationError):
        TranscriptSession.model_validate(broken)


def test_발화_번호에_빈틈이_있으면_거부한다() -> None:
    lines = [
        {"sequence": number, "speaker": None, "text": "말", "finalized_after_ms": 0}
        for number in (1, 3)
    ]
    with pytest.raises(ValidationError, match="빈틈"):
        TranscriptSession.model_validate(_session(utterances=lines))


def test_발화가_없는_세션은_거부한다() -> None:
    with pytest.raises(ValidationError):
        TranscriptSession.model_validate(_session(utterances=[]))


def test_모르는_필드는_거부한다() -> None:
    with pytest.raises(ValidationError):
        TranscriptSession.model_validate(_session(낯선=1))


def test_옛_이름은_모르는_필드다() -> None:
    broken = _session(register="team_meeting")
    del broken["meeting_type"]
    with pytest.raises(ValidationError):
        TranscriptSession.model_validate(broken)


def test_읽은_세션이_없으면_거절한다(tmp_path: Path) -> None:
    """기대가 0 인 실험은 아무것도 안 재고도 기대만큼 나온 것으로 끝납니다."""
    folder = tmp_path / "samples" / CARD.name
    folder.mkdir(parents=True)
    with pytest.raises(EmptyDatasetError):
        load_sessions(CARD, root=tmp_path)


def test_세션이_없는_store_는_전사가_없다고_멈춘다(tmp_path: Path) -> None:
    """전사가 없는 데이터셋도 구조(`curated/`)는 store 에 섭니다."""
    card = CARD.model_copy(update={"format": Format.PARQUET})
    (tmp_path / "store" / card.name / "curated").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="전사가 없습니다"):
        load_sessions(card, root=tmp_path)


def test_candidate_전사는_검증한_동일_bytes를_한번만_parse한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "samples" / CARD.name
    folder.mkdir(parents=True)
    path = folder / "syn-x.json"
    original = TranscriptSession.model_validate(_session()).model_dump_json().encode()
    path.write_bytes(original)
    real_read_bytes = Path.read_bytes
    reads = 0

    def mutate_first_read(candidate: Path) -> bytes:
        nonlocal reads
        if candidate == path:
            reads += 1
            return original.replace('"text":"말"'.encode(), '"text":"변조"'.encode())
        return real_read_bytes(candidate)

    monkeypatch.setattr(Path, "read_bytes", mutate_first_read)
    with pytest.raises(ValueError, match="transcript bytes SHA"):
        load_sessions(
            CARD,
            root=tmp_path,
            case_ids=("syn-x",),
            expected_sha256={"syn-x": hashlib.sha256(original).hexdigest()},
        )
    assert reads == 1
