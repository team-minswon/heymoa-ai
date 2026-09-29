"""실패 로그가 오류가 난 우리 코드 위치를 남기고, 입력 값과 반복 스택은 싣지 않는지 봅니다."""

import logging
import re

import pytest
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


def test_where_points_at_the_raising_line_of_our_code() -> None:
    error = _caught(_raise_value_error)

    assert re.match(
        r"where=tsid\.parse_tsid:\d+>tsid\.validate_tsid_wire:\d+(\n|$)", failure_where(error)
    )


def test_where_leaves_out_the_message() -> None:
    error = _caught(_raise_value_error)

    assert "canonical" not in failure_where(error)


def test_where_names_the_rejected_schema_fields() -> None:
    error = _caught(lambda: _Output.model_validate({"count": "셋"}))

    assert failure_where(error).endswith(" fields=count:int_parsing")


def test_fields_hide_the_input_value_and_invented_key() -> None:
    error = _caught(lambda: _Output.model_validate({"count": 1, "지어낸키": "본문"}))

    assert "지어낸키" not in failure_where(error)


def test_fields_are_only_for_schema_rejections() -> None:
    assert " fields=" not in failure_where(_caught(_raise_value_error))


def test_first_unexpected_failure_at_a_site_carries_its_stack() -> None:
    missing = "비밀 본문"
    error = _caught(lambda: {"": 1}[missing])

    assert re.search(r"test_failure_sites\.py:\d+ in <lambda>", first_stack(error))


def test_stack_leaves_out_the_message() -> None:
    missing = "비밀 본문"
    error = _caught(lambda: {"": 0}[missing])

    assert "비밀" not in first_stack(error)


def test_second_failure_at_the_same_site_folds_the_stack() -> None:
    errors = [_caught(lambda: [][1]) for _ in range(2)]
    first_stack(errors[0])

    assert first_stack(errors[1]) == ""


def test_our_own_failures_never_carry_a_stack() -> None:
    def raise_ours() -> None:
        raise AnalysisFailedError()

    assert first_stack(_caught(raise_ours)) == ""


def test_where_carries_the_stack_only_the_first_time(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("test_failure_sites")
    for _ in range(2):
        error = _caught(lambda: int("x"))
        logger.warning("실패: %s", failure_where(error))

    assert ["Traceback" in record.getMessage() for record in caplog.records] == [True, False]
