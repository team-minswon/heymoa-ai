"""스트림 키가 계약의 채널 주소와 같은가.

접두어가 한 글자라도 다르면 server 는 빈 스트림을 5분 기다리다 실패로 굳힙니다.
"""

from heymoa.infrastructure.persistence.valkey.turn_stream import (
    CANCEL_CHANNEL,
    cancel_key,
    stream_key,
)
from tests.contracts import read_contract

CONTRACT = "contracts/specs/asyncapi-server-ai.yml"


def test_스트림_키가_계약의_채널_주소다() -> None:
    address = read_contract(CONTRACT)["channels"]["agentChatTurnStream"]["address"]

    assert stream_key("0K9TURN000001") == address.replace("{turnId}", "0K9TURN000001")


def test_취소_키는_스트림_키_뒤에_cancel_이_붙는다() -> None:
    assert cancel_key("0K9TURN000001") == "heymoa:turn:0K9TURN000001:cancel"


def test_취소_알림_채널이_계약의_채널_주소다() -> None:
    """한 글자라도 다르면 알림은 아무에게도 안 가고, 중지가 주기 확인 간격만큼 늦어집니다."""
    channel = read_contract(CONTRACT)["channels"]["agentChatTurnCancel"]

    assert CANCEL_CHANNEL == channel["address"]
