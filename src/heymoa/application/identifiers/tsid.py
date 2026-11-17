from typing import Annotated

from pydantic import AfterValidator, Field
from tsidpy import TSID

__all__ = [
    "CANONICAL_TSID",
    "CanonicalTsid",
    "Tsid",
    "new_tsid",
    "parse_tsid",
    "validate_tsid_wire",
]

Tsid = TSID

CANONICAL_TSID = r"^[0-9A-HJKMNP-TV-Z]{13}$"
"""발행하는 스키마의 `pattern` 입니다. 계약 `openapi3-server.yml` 의 `Tsid` 와 같은 값입니다."""


def validate_tsid_wire(value: object) -> str:
    """canonical TSID 표기인지 검사하고 그대로 돌려줍니다.

    Raises:
        ValueError: 문자열이 아니거나, TSID 로 읽히지 않거나, 다시 찍은 표기와 다를 때입니다.
    """
    if not isinstance(value, str):
        raise ValueError("canonical TSID 문자열이 아닙니다")
    try:
        parsed = TSID.from_string(value)
    except (ValueError, LookupError) as error:
        raise ValueError("canonical TSID 문자열이 아닙니다") from error
    if parsed.to_string() != value:
        raise ValueError("canonical TSID 문자열이 아닙니다")
    return value


def parse_tsid(value: str) -> Tsid:
    return TSID.from_string(validate_tsid_wire(value))


def new_tsid() -> Tsid:
    return TSID.create()


type CanonicalTsid = Annotated[
    str, Field(strict=True, pattern=CANONICAL_TSID), AfterValidator(validate_tsid_wire)
]
"""요청·응답 스키마의 canonical TSID 칸 타입입니다."""
