"""heymoa-server와 주고받는 모델의 바닥이다.

계약은 camelCase이고 우리 코드는 snake_case다. **그 변환을 손으로 하지 않는다.**
필드는 snake_case로 쓰고 계약 이름은 pydantic이 만든다.

`extra`를 막지 않는다. 우리가 **읽는** 쪽이라서, server가 필드를 더해도 조회가 깨지면
안 된다. 내보내는 쪽(callback)은 우리가 모양을 정하므로 더할 일이 없다.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

__all__ = ["ServerBody"]


class ServerBody(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )
