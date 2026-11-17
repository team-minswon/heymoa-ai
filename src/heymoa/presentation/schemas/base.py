"""wire 모델의 공통 바닥입니다."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, WithJsonSchema
from pydantic.alias_generators import to_camel

__all__ = ["ID_MAX_LENGTH", "Id", "LedgerContent", "Revision", "Wire"]

ID_MAX_LENGTH = 32
"""wire id 의 길이 상한입니다."""

Id = Annotated[str, StringConstraints(min_length=1, max_length=ID_MAX_LENGTH)]
Revision = Annotated[int, WithJsonSchema({"type": "integer", "minimum": 1})]
LedgerContent = Annotated[str, WithJsonSchema({"type": "string", "minLength": 1, "maxLength": 500})]


class Wire(BaseModel):
    """만들 때는 필드 이름으로, 나갈 때는 계약의 camelCase 이름으로 씁니다. 계약에 없는 필드는 거절합니다."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        serialize_by_alias=True,
    )
