"""검증한 server 계약 없이는 실시간 lane을 켤 수 없게 막습니다."""

__all__ = [
    "SUPPORTED_SERVER_CONTRACT_SHA",
    "UnpinnedServerContractError",
    "require_pinned_server_contract",
]

SUPPORTED_SERVER_CONTRACT_SHA: str | None = None
"""APP-451/453의 생성 OpenAPI artifact를 pin하면 그 commit SHA가 여기 들어옵니다."""


class UnpinnedServerContractError(RuntimeError):
    """계약을 pin하기 전에 실시간 lane을 켜려 했습니다."""


def require_pinned_server_contract() -> str:
    """설정 하나로 미검증 server를 읽고 쓰는 것을 막습니다."""
    if SUPPORTED_SERVER_CONTRACT_SHA is None:
        raise UnpinnedServerContractError(
            "server 계약을 pin하기 전에는 LIVE_CONTEXT_ENABLED를 켤 수 없습니다"
        )
    return SUPPORTED_SERVER_CONTRACT_SHA
