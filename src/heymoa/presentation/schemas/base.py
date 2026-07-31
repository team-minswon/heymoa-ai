"""wire 모델의 공통 바닥입니다.

계약은 camelCase이고 우리 코드는 snake_case입니다. 그 변환을 손으로 하지 않습니다.

계약에 없는 필드가 들어오거나 나가는 것도 막습니다. 서로 다른 필드를 믿고 있으면 조용히
어긋나고, 그건 배포 뒤에나 드러납니다.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

__all__ = ["Wire"]


class Wire(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        # 우리 코드는 필드 이름으로 만듭니다. 테스트와 매퍼가 계약 표기를 몰라도 됩니다.
        populate_by_name=True,
        extra="forbid",
        # 나갈 때는 계약 이름입니다. 호출부마다 `by_alias=True`를 챌 필요가 없습니다.
        serialize_by_alias=True,
    )
