"""heymoa-server wire 모델의 공통 바탕을 담습니다."""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

__all__ = ["ServerBody"]


class ServerBody(BaseModel):
    """snake_case 필드를 계약의 camelCase 이름으로 주고받는 바탕 모델입니다."""

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )
