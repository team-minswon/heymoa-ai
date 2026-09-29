"""어떤 실패를 스스로 풀리는 것으로 보나. 풀리는 실패를 첫 발생부터 ERROR 로 내면 경보가 묻힙니다."""

import logging

import sqlalchemy.exc

from heymoa.application.services.repeated_failures import level_by_transience


def test_연결_풀_대기_시한은_스스로_풀리는_실패입니다() -> None:
    """운영 로그의 「격리 TimeoutError」 가운데 풀 대기가 첫 발생부터 ERROR 였습니다."""
    error = sqlalchemy.exc.TimeoutError("QueuePool limit reached")

    assert level_by_transience(error) == logging.WARNING
