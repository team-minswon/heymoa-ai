__all__ = [
    "LiveAuthError",
    "LiveContextError",
    "LiveContractError",
    "LiveModelRetryableError",
    "LiveRecoveryTransientError",
    "LiveRetryableError",
    "LiveSnapshotRequeryError",
    "LiveSnapshotStoppedError",
    "LiveUnknownApplyResultError",
]


class LiveContextError(Exception):
    def __init__(self, *args: object, status: int | None = None) -> None:
        super().__init__(*args)
        self.status = status
        """server 가 답한 HTTP 상태입니다. 응답을 못 받았으면 없습니다."""


class LiveAuthError(LiveContextError):
    pass


class LiveContractError(LiveContextError):
    pass


class LiveRetryableError(LiveContextError):
    pass


class LiveModelRetryableError(LiveRetryableError):
    """모델 호출이 다시 하라고 끝났습니다. 서버는 받았으니 배달 횟수에 듭니다(`counts_as_delivery`)."""


class LiveSnapshotStoppedError(LiveContextError):
    pass


class LiveSnapshotRequeryError(LiveContextError):
    pass


class LiveUnknownApplyResultError(LiveContextError):
    pass


class LiveRecoveryTransientError(LiveContextError):
    pass
