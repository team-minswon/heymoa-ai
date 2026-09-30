"""실패 로그가 오류가 난 우리 코드 위치를 남기고, 입력 값과 반복 스택은 싣지 않는지 봅니다."""

import re

from pydantic import BaseModel, ConfigDict

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.failure_sites import failure_where, first_stack
from heymoa.domain.exceptions import AnalysisFailedError


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int


def _raise_value_error() -> None:
    parse_tsid(3)  # type: ignore[arg-type]


def _caught(raiser: object) -> Exception:
    try:
        raiser()  # type: ignore[operator]
    except Exception as error:
        return error
    raise AssertionError("예외가 나지 않았습니다")


def test_위치는_오류를_낸_우리_코드_줄이고_메시지는_뺍니다() -> None:
    where = failure_where(_caught(_raise_value_error))

    assert (
        bool(re.match(r"where=tsid\.parse_tsid:\d+>tsid\.validate_tsid_wire:\d+(\n|$)", where)),
        "canonical" in where,
    ) == (True, False)


def test_스키마_거절은_필드와_사유를_남깁니다() -> None:
    error = _caught(lambda: _Output.model_validate({"count": "셋"}))

    assert failure_where(error).endswith(" fields=count:int_parsing")


def test_스키마_거절은_지어낸_키를_싣지_않습니다() -> None:
    """모델이 지어낸 키 이름에 본문이 섞일 수 있습니다."""
    error = _caught(lambda: _Output.model_validate({"count": 1, "지어낸키": "본문"}))

    assert "지어낸키" not in failure_where(error)


def test_한_위치의_첫_실패만_메시지_없는_스택을_싣습니다() -> None:
    missing = "비밀 본문"
    errors = [_caught(lambda: {"": 1}[missing]) for _ in range(2)]
    first, second = first_stack(errors[0]), first_stack(errors[1])

    assert (
        bool(re.search(r"test_failure_sites\.py:\d+ in <lambda>", first)),
        "비밀" in first,
        second,
    ) == (True, False, "")


def test_우리_예외는_스택을_싣지_않습니다() -> None:
    def raise_ours() -> None:
        raise AnalysisFailedError()

    assert first_stack(_caught(raise_ours)) == ""
