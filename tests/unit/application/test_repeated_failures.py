"""접힌 격리 로그도 오류가 난 우리 코드 위치를 남기는지 봅니다."""

import logging
import re

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.repeated_failures import RepeatedFailureLog, level_by_transience


def test_isolated_failure_names_where_it_was_raised(caplog: pytest.LogCaptureFixture) -> None:
    log = RepeatedFailureLog(
        logging.getLogger("test_repeated_failures"),
        "격리했습니다",
        level_of=level_by_transience,
        monotonic=lambda: 0.0,
    )
    try:
        parse_tsid("x")
    except ValueError as error:
        log.record("note", error)

    assert re.search(r"where=tsid\.parse_tsid:\d+>tsid\.validate_tsid_wire:\d+", caplog.text)
