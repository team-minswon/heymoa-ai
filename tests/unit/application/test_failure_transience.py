"""어떤 실패를 스스로 풀리는 것으로 보나. 풀리는 실패를 첫 발생부터 ERROR 로 내면 경보가 묻힙니다."""

import logging

from heymoa.application.interfaces.storage import StorageUnavailableError
from heymoa.application.services.repeated_failures import level_by_transience


def test_DB_경계가_옮긴_풀_대기_시한도_스스로_풀리는_실패입니다() -> None:
    """운영 로그의 「격리 TimeoutError」 가운데 풀 대기가 첫 발생부터 ERROR 였습니다. 경계가 우리 말로 바꿔 옵니다."""
    error = StorageUnavailableError("연결 풀에서 연결을 받지 못했습니다")

    assert level_by_transience(error) == logging.WARNING
