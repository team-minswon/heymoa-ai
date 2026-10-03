"""어떤 실패를 스스로 풀리는 것으로 보나. 풀리는 실패를 첫 발생부터 ERROR 로 내면 경보가 묻힙니다."""

import logging

import pytest
import sqlalchemy.exc

from heymoa.application.interfaces.storage import StorageUnavailableError
from heymoa.application.services.repeated_failures import level_by_transience


def test_연결_풀_대기_시한은_스스로_풀리는_실패입니다() -> None:
    """운영 로그의 「격리 TimeoutError」 가운데 풀 대기가 첫 발생부터 ERROR 였습니다."""
    error = sqlalchemy.exc.TimeoutError("QueuePool limit reached")

    assert level_by_transience(error) == logging.WARNING


@pytest.mark.xfail(
    strict=True,
    reason="DB 경계가 풀 대기 시한을 StorageUnavailableError 로 바꿔 이름 대조에 안 걸립니다(APP-862 시험 보고)",
)
def test_DB_경계가_옮긴_풀_대기_시한도_스스로_풀리는_실패입니다() -> None:
    """경계가 오류를 우리 말로 바꾼 뒤로는 위 이름이 lane 까지 오지 않습니다."""
    error = StorageUnavailableError("연결 풀에서 연결을 받지 못했습니다")

    assert level_by_transience(error) == logging.WARNING
