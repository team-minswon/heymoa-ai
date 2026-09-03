"""heymoa-server 계약의 스칼라 표기입니다. 식별자와 숫자 범위를 본문 모델이 빌려 씁니다."""

from typing import Annotated

from pydantic import Field

__all__ = [
    "INT64_MAX",
    "CursorWire",
    "Int64Wire",
    "NonNegativeInt64Wire",
    "PositiveInt64Wire",
    "TsidWire",
]

type TsidWire = Annotated[str, Field(pattern=r"^[0-9A-F][0-9A-HJKMNP-TV-Z]{12}$")]
type CursorWire = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1
type Int64Wire = Annotated[int, Field(ge=INT64_MIN, le=INT64_MAX)]
type NonNegativeInt64Wire = Annotated[Int64Wire, Field(ge=0)]
type PositiveInt64Wire = Annotated[Int64Wire, Field(ge=1)]
