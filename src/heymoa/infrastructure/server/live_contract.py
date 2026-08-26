"""검증한 server 계약 없이는 실시간 lane을 켤 수 없게 막습니다."""

__all__ = [
    "SUPPORTED_SERVER_CONTRACT_SHA",
    "UnpinnedServerContractError",
    "require_pinned_server_contract",
]

SUPPORTED_SERVER_CONTRACT_SHA: str | None = "3db7f897"
"""우리가 붙어 본 heymoa-server 커밋입니다.

`[APP-453] 맥락 후보 원장 — 멱등 apply 와 불변식, 종료 분석 연결 (#164)` — server `dev`.
`InternalContextClassificationController` 가 `classification-snapshot` ·
`classification-runs/{runKey}` 를 열고 `runKey` 를 TSID 로 받는 판입니다.

**server 가 이 경계를 바꾸면 여기를 같이 올립니다.** 안 올리면 낡은 계약을 향해 worker 가
계속 돌고, 그 실패는 남의 DB 에 남아서 되돌리기가 비쌉니다."""


class UnpinnedServerContractError(RuntimeError):
    """계약을 pin하기 전에 실시간 lane을 켜려 했습니다."""


def require_pinned_server_contract() -> str:
    """설정 하나로 미검증 server를 읽고 쓰는 것을 막습니다."""
    if SUPPORTED_SERVER_CONTRACT_SHA is None:
        raise UnpinnedServerContractError(
            "server 계약을 pin하기 전에는 LIVE_CONTEXT_ENABLED를 켤 수 없습니다"
        )
    return SUPPORTED_SERVER_CONTRACT_SHA
