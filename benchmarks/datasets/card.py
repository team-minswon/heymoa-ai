"""데이터셋 카드입니다. 무엇이 얼마나 있고 어디까지 공개해도 되는지를 답합니다.

**카드가 정본입니다.** 회차 정의가 가리키는 이름과 카드의 단위·크기가 어긋나면 실행 전에
막습니다. 설정에 이름이 있는 것과 데이터가 실물로 있는 것은 다릅니다.
"""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

__all__ = ["CardNotFoundError", "DatasetCard", "Format", "Visibility", "load_card"]


class Visibility(StrEnum):
    FULL = "full"
    """본문까지 커밋합니다. 합성 데이터셋입니다."""

    STRUCTURE_ONLY = "structure_only"
    """식별자와 종류만 커밋합니다. 재배포가 막히거나 개인정보가 섞인 것입니다."""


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
    format: Format
    tier: str = Field(description="증거 신뢰도입니다. 잣대가 어디서 왔는지를 가릅니다")
    license: str
    source: str
    collected_by: str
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
