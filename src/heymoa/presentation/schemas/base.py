"""wire 모델의 공통 바닥입니다.

계약은 camelCase이고 우리 코드는 snake_case입니다. 그 변환을 손으로 하지 않습니다.

계약에 없는 필드가 들어오거나 나가는 것도 막습니다. 서로 다른 필드를 믿고 있으면 조용히
어긋나고, 그건 배포 뒤에나 드러납니다.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, WithJsonSchema
from pydantic.alias_generators import to_camel

__all__ = ["ID_MAX_LENGTH", "Id", "LedgerContent", "Revision", "Wire"]

ID_MAX_LENGTH = 32
"""wire id 길이 상한입니다. 지금 id는 13자 TSID이고, 형식이 바뀔 여지를 남겨 32자로 둡니다."""

Id = Annotated[str, StringConstraints(min_length=1, max_length=ID_MAX_LENGTH)]
Revision = Annotated[int, WithJsonSchema({"type": "integer", "minimum": 1})]
LedgerContent = Annotated[str, WithJsonSchema({"type": "string", "minLength": 1, "maxLength": 500})]


class Wire(BaseModel):
    """만들 때는 필드 이름, 나갈 때는 계약의 camelCase 이름입니다."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        serialize_by_alias=True,
    )
