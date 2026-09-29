"""데이터셋 카드입니다. 무엇이 얼마나 있고 어디까지 공개해도 되는지를 답합니다.

**카드가 정본입니다.** 실험 정의가 가리키는 이름과 카드의 단위·크기가 어긋나면 실행 전에
막습니다. 설정에 이름이 있는 것과 데이터가 실물로 있는 것은 다릅니다.
"""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "CardNotFoundError",
    "DataClass",
    "DatasetCard",
    "Format",
    "Visibility",
    "load_card",
]


class DataClass(StrEnum):
    """외부 model 전송 가능성을 판단하는 card 정본 분류입니다."""

    SYNTHETIC = "synthetic"
    DEIDENTIFIED = "deidentified"
    MEETING_BODY = "meeting_body"


class Visibility(StrEnum):
    FULL = "full"
    """본문까지 커밋합니다. 합성 데이터셋입니다."""

    STRUCTURE_ONLY = "structure_only"
    """식별자와 종류만 커밋합니다. 재배포가 막히거나 개인정보가 섞인 것입니다."""


class Access(StrEnum):
    """본문을 어디서 얻나입니다."""

    PUBLIC = "public"
    """공개된 것입니다. 카드의 `fetch` 가 받는 법을 적습니다."""

    INTERNAL = "internal"
    """우리 것이거나 재배포가 막힌 것입니다. 카드의 `fetch` 가 팀 안에서 어떻게 주고받는지 적습니다."""


class Format(StrEnum):
    JSON = "json"
    """샘플만 있는 데이터셋입니다. 세션 하나가 파일 하나입니다."""

    PARQUET = "parquet"
    """본문이 store 에 있습니다."""


class CardNotFoundError(FileNotFoundError):
    """그 이름의 카드가 없습니다."""


class DatasetCard(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    unit: str = Field(description="세션·질의처럼 크기를 세는 단위입니다")
    size: int = Field(ge=0, description="그 단위로 몇 개인지입니다. 실물과 대조합니다")
    visibility: Visibility
    access: Access
    redistributable: bool = Field(
        description=(
            "이 본문을 레포·보고서 본문 같은 공개 자리에 다시 실어도 되나입니다. "
            "비공개 결과 버킷 보관과는 무관합니다"
        )
    )
    fetch: str = Field(
        min_length=1,
        description="본문을 얻는 법입니다. 공개면 명령이나 주소, 내부면 팀 안의 경로입니다",
    )
    format: Format
    tier: str = Field(description="증거 신뢰도입니다. 잣대가 어디서 왔는지를 가릅니다")
    license: str
    source: str
    collected_by: str
    data_class: DataClass | None = None
    """명시하지 않은 데이터는 synthetic으로 추정하지 않고 외부 전송을 막습니다."""
    group_keys: tuple[str, ...] = ()
    """같은 원천에서 파생한 case를 가르는 index 열입니다. card가 정본 열 이름을 고정합니다."""
    description: str = ""


def load_card(name: str, *, root: Path) -> DatasetCard:
    """`root/cards/<name>.yaml` 을 읽습니다.

    Raises:
        CardNotFoundError: 카드 파일이 없습니다.
    """
    path = root / "cards" / f"{name}.yaml"
    if not path.is_file():
        raise CardNotFoundError(f"데이터셋 카드가 없습니다: {path}")
    card = DatasetCard.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    if card.name != name:
        raise ValueError(f"카드의 이름이 파일 이름과 다릅니다: {card.name} != {name}")
    return card
