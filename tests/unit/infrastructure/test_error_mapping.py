"""오류 대응표 데코레이터와, 여러 축의 결과에서 버그를 걸러 올리는 것입니다."""

import pytest

from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.persistence.search.unavailable import surviving


class NarrowError(Exception):
    pass


class WideError(Exception):
    pass


class _ConflictError(LookupError):
    pass


@error_mapped({_ConflictError: NarrowError, LookupError: WideError})
async def _fail(error: Exception) -> None:
    raise error


async def test_앞에서부터_맞춰_좁은_것이_먼저_바뀝니다() -> None:
    with pytest.raises(NarrowError):
        await _fail(_ConflictError("겹침"))


async def test_넓은_것은_뒤의_줄로_바뀝니다() -> None:
    with pytest.raises(WideError):
        await _fail(KeyError("없음"))


async def test_표에_없는_예외는_그대로_올립니다() -> None:
    with pytest.raises(TypeError):
        await _fail(TypeError("버그"))


async def test_바꾼_오류는_원래_오류의_이름만_싣습니다() -> None:
    """원문에는 질의와 본문이 섞입니다."""
    with pytest.raises(WideError) as caught:
        await _fail(KeyError("회의 본문"))

    assert str(caught.value) == "KeyError"


async def test_원래_오류는_cause_로_남깁니다() -> None:
    cause = KeyError("없음")
    with pytest.raises(WideError) as caught:
        await _fail(cause)

    assert caught.value.__cause__ is cause


async def _answer() -> list[int]:
    return [1]


async def _unavailable() -> list[int]:
    raise SearchUnavailableError("끊김")


async def test_못_찾은_축은_넘기고_답한_축만_남깁니다() -> None:
    assert await surviving([_answer, _unavailable, _answer]) == [[1], [1]]


async def test_축_하나의_버그는_다시_올립니다() -> None:
    async def broken() -> list[int]:
        raise TypeError("버그")

    with pytest.raises(TypeError):
        await surviving([_answer, broken])
