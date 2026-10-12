from typing import Annotated, Literal

from pydantic import ConfigDict, Field

from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.wire import TsidWire

__all__ = ["ApprovedReferenceBody"]


class _ProjectValueBody(ServerBody):
    model_config = ConfigDict(extra="forbid")


class ApprovedReferenceBody(_ProjectValueBody):
    type: Literal["APPROVED"]
    item_id: TsidWire
    revision: Annotated[int, Field(strict=True, gt=0)]
