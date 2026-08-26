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
"""`analysis_results.analysis_id` 컬럼 폭입니다.

여기서 안 막으면 202를 주고 모델을 다 돌린 뒤 저장에서 터집니다. 그러면 heymoa-server는
callback을 영영 못 받습니다.
"""

Id = Annotated[str, StringConstraints(min_length=1, max_length=ID_MAX_LENGTH)]
Revision = Annotated[int, WithJsonSchema({"type": "integer", "minimum": 1})]
LedgerContent = Annotated[str, WithJsonSchema({"type": "string", "minLength": 1, "maxLength": 500})]


class Wire(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        # 우리 코드는 필드 이름으로 만듭니다. 테스트와 매퍼가 계약 표기를 몰라도 됩니다.
        populate_by_name=True,
        extra="forbid",
        # 나갈 때는 계약 이름입니다. 호출부마다 `by_alias=True`를 챌 필요가 없습니다.
        serialize_by_alias=True,
    )
