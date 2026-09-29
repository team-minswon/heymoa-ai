"""데이터셋을 읽습니다. 무엇을 읽었는지 함께 돌려줍니다.

본문(`store/`)은 커밋하지 않으므로 없는 기계가 있습니다. 그때는 샘플로 물러서되 **무엇을
읽었는지 실험 기록에 남깁니다** — 표본이 둘이면 같은 실험 이름으로 다른 것을 잰 것이 되고,
그것을 모르면 두 실험을 나란히 놓게 됩니다.
"""

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from benchmarks.datasets.card import DatasetCard, Format
from heymoa.domain.value_objects.speaker_state import SpeakerState

__all__ = [
    "EmptyDatasetError",
    "Origin",
    "SpokenLine",
    "TranscriptSession",
    "load_sessions",
    "load_store_sessions",
    "session_origin",
]


class EmptyDatasetError(ValueError):
    """읽은 세션이 하나도 없습니다. 기대가 0 인 실험은 언제나 기대만큼 나옵니다."""


class Origin(StrEnum):
    SAMPLES = "samples"
    STORE = "store"


class SpokenLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sequence: int = Field(ge=1)
    speaker: str | None
    text: str = Field(min_length=1)
    finalized_after_ms: int = Field(ge=0, description="세션 시작 기준 확정 시각입니다")
    source_sequence: int | None = Field(
        default=None,
        ge=0,
        description="원본 데이터셋의 발화 번호입니다. qrels·라벨이 이 번호로 발화를 가리킵니다",
    )
    """`sequence` 와 따로 둡니다. `sequence` 는 제품의 전사 좌표라 1 부터 빈틈이 없어야 하는데,
    원본은 발췌라 68 에서 시작하거나 빈 발화를 뺀 자리가 빕니다. 원본에 번호가 없으면 비웁니다."""


class TranscriptSession(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str = Field(min_length=1)
    dataset: str = Field(min_length=1)
    meeting_type: str = Field(
        description="팀 회의·멘토링처럼 회의의 종류입니다. 결과를 이 값으로 나눠 봅니다"
    )
    speaker_state: SpeakerState
    """화자 정보가 얼마나 실렸는지입니다. **발화를 보고 유도하지 않습니다** — 데이터가
    말해 줍니다. 문자열로 판정하면 「화자」로 시작하는 실명에서 틀립니다."""

    participants: tuple[str, ...]
    """회의에 실제로 참여한 사람입니다. 발화한 화자와 다를 수 있습니다 — 언급만 된 사람을
    참가자로 세면 담당 오귀속이 정답처럼 보입니다."""

    utterances: tuple[SpokenLine, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def require_contiguous_sequence(self) -> "TranscriptSession":
        """발화 번호가 1 부터 빈틈 없이 이어지는지 확인합니다.

        실시간 스냅숏이 배치 번호의 연속을 요구해서, 빈틈이 있는 세션은 그 경로에서 멈춥니다.

        Raises:
            ValueError: 번호가 1 에서 시작하지 않거나 비거나 겹칩니다.
        """
        numbers = sorted(line.sequence for line in self.utterances)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"{self.session_id}: 발화 번호는 1 부터 빈틈 없이 이어져야 합니다")
        return self


@dataclass(frozen=True, slots=True)
class SessionSet:
    """읽은 세션과 그것이 어디서 왔는지입니다.

    **비어 있으면 만들어지지 않습니다.** 표본이 0 이면 기대도 0 이라 아무것도 안 잰 실험이
    기대만큼 나온 것으로 끝납니다.
    """

    card: DatasetCard
    origin: Origin
    sessions: tuple[TranscriptSession, ...]

    def __post_init__(self) -> None:
        if not self.sessions:
            raise EmptyDatasetError(f"{self.card.name} 에서 읽은 세션이 없습니다")

    @property
    def is_complete(self) -> bool:
        """카드가 말한 크기만큼 읽었나입니다. 샘플로 물러섰으면 거짓입니다."""
        return len(self.sessions) == self.card.size


def session_origin(card: DatasetCard, *, root: Path) -> Origin | None:
    """세션을 어디서 읽을지입니다. 본문의 세션이 먼저이고, 없으면 샘플이고, 둘 다 없으면 `None` 입니다.

    store 폴더가 있다고 세션이 있는 것이 아닙니다 — 전사가 없는 데이터셋도 구조(`curated/`)는
    store 에 섭니다. 로더와 띄우기 전 검사가 이 판단을 같이 씁니다.
    """
    if (
        card.format is Format.PARQUET
        and (root / "store" / card.name / "sessions.parquet").is_file()
    ):
        return Origin.STORE
    if (root / "samples" / card.name).is_dir():
        return Origin.SAMPLES
    return None


def load_sessions(
    card: DatasetCard,
    *,
    root: Path,
    case_ids: tuple[str, ...] | None = None,
    expected_sha256: dict[str, str] | None = None,
) -> SessionSet:
    """본문에 세션이 있으면 본문을, 없으면 샘플을 읽습니다.

    Raises:
        FileNotFoundError: 본문의 세션도 샘플도 없습니다. 전사가 없는 데이터셋이거나 본문을 안 받았습니다.
        EmptyDatasetError: 자리는 있는데 읽을 것이 없습니다.
    """
    origin = session_origin(card, root=root)
    if origin is Origin.STORE:
        if case_ids is not None:
            raise ValueError("store dataset은 case별 선택 로딩을 지원하지 않습니다")
        return SessionSet(card, origin, load_store_sessions(root / "store" / card.name))
    if origin is Origin.SAMPLES:
        return SessionSet(
            card,
            origin,
            tuple(
                _from_samples(
                    root / "samples" / card.name,
                    case_ids,
                    expected_sha256=expected_sha256,
                )
            ),
        )
    raise FileNotFoundError(
        f"{card.name} 에 읽을 전사가 없습니다 — store 에 세션도, 샘플도 없습니다. 카드의 fetch 를 봅니다"
    )


def _from_samples(
    folder: Path,
    case_ids: tuple[str, ...] | None = None,
    *,
    expected_sha256: dict[str, str] | None = None,
) -> Iterator[TranscriptSession]:
    paths = (
        tuple(folder / f"{case_id}.json" for case_id in case_ids)
        if case_ids is not None
        else tuple(sorted(folder.glob("*.json")))
    )
    for path in paths:
        body = path.read_bytes()
        if expected_sha256 is not None and hashlib.sha256(body).hexdigest() != expected_sha256.get(
            path.stem
        ):
            raise ValueError(f"candidate grading transcript bytes SHA가 다릅니다: {path.stem}")
        yield TranscriptSession.model_validate_json(body)


def load_store_sessions(folder: Path) -> tuple[TranscriptSession, ...]:
    """store 폴더 하나(`sessions.parquet`·`utterances.parquet`)의 세션을 읽습니다.

    `load_sessions` 와 색인의 `body_sha` 를 채우는 쪽이 같이 써서, 지문을 센 본문과 실험이 읽는 본문이
    한 벌입니다.
    """
    return tuple(_from_store(folder))


def _from_store(folder: Path) -> Iterator[TranscriptSession]:
    # 무거운 import 라 본문을 읽는 실험에서만 냅니다.
    import pyarrow.parquet as parquet

    sessions = parquet.read_table(folder / "sessions.parquet").to_pylist()
    lines = parquet.read_table(folder / "utterances.parquet").to_pylist()
    grouped: dict[str, list[dict[str, object]]] = {}
    for line in lines:
        grouped.setdefault(str(line["session_id"]), []).append(line)
    for row in sessions:
        session_id = str(row["session_id"])
        spoken = sorted(grouped.get(session_id, []), key=lambda item: int(str(item["sequence"])))
        yield TranscriptSession.model_validate(
            row | {"utterances": [_line_of(item) for item in spoken]}
        )


def _line_of(row: dict[str, object]) -> dict[str, object]:
    line = {name: row[name] for name in ("sequence", "speaker", "text", "finalized_after_ms")}
    return line | {"source_sequence": row.get("source_sequence")}


def load_prompts(name: str, *, root: Path) -> tuple[dict[str, object], ...]:
    """사용자 프롬프트 대화입니다. 형식은 APP-560 이 케이스 계약과 함께 정합니다."""
    folder = root / "samples" / name
    if not folder.is_dir():
        raise FileNotFoundError(f"프롬프트 샘플이 없습니다: {folder}")
    return tuple(
        json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))
    )
