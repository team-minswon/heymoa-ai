"""회의 분석 결과가 명제 하나의 특정 revision 을 가리키는 wire 참조입니다."""

from typing import Annotated

from pydantic import ConfigDict, Field

from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = ["RelationReferenceBody"]


class RelationReferenceBody(ServerBody):
    model_config = ConfigDict(extra="forbid")
    proposal_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]
