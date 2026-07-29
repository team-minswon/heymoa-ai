"""wire 모델의 공통 바닥입니다.

계약에 없는 필드가 들어오거나 나가는 걸 막습니다. heymoa-server와 우리가 서로
다른 필드를 믿고 있으면 조용히 어긋나는데, 그건 배포 뒤에나 드러납니다.
"""

from pydantic import BaseModel, ConfigDict

__all__ = ["Wire"]


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid")
