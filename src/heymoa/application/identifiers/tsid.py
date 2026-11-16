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
"""발행하는 스키마의 `pattern` 입니다. `contracts/specs/openapi3-server.yml` 의 `Tsid` 와
같은 값을 씁니다 — 여기를 좁히면 계약이 받는 값을 우리만 거절합니다.

**철자 판정은 이 표현식이 하지 않습니다.** JSON Schema 로는 대소문자 별칭과 64비트 초과를
표현할 수 없어 `validate_tsid_wire` 가 라이브러리에게 묻습니다.
"""


def validate_tsid_wire(value: object) -> str:
    """canonical 표기인지 라이브러리에게 묻습니다.

    Crockford base32 는 관대해서 `01jseg0000001`·`0lJSEG000000I` 가 전부 같은 id 로
    읽힙니다. 문자열로 저장하는 값이라 철자가 하나여야 조회와 배열 비교가 맞습니다.
    다시 찍어 같은지 보는 것이 그 판정이고, 64비트를 넘는 값(`Z…`)도 여기서 걸립니다.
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
"""요청 · 응답 스키마가 canonical TSID 칸에 쓰는 한 벌입니다. `pattern` 은 문서에, 철자 판정은 검증에 갑니다."""
