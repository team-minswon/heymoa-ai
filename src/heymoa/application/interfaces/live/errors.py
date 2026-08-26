__all__ = [
    "LiveAuthError",
    "LiveContextError",
    "LiveContractError",
    "LiveRecoveryTransientError",
    "LiveRetryableError",
    "LiveSnapshotRequeryError",
    "LiveSnapshotStoppedError",
    "LiveUnknownApplyResultError",
]


class LiveContextError(Exception):
    pass


class LiveAuthError(LiveContextError):
    pass


class LiveContractError(LiveContextError):
    pass


class LiveRetryableError(LiveContextError):
    pass


class LiveSnapshotStoppedError(LiveContextError):
    pass


class LiveSnapshotRequeryError(LiveContextError):
    pass


class LiveUnknownApplyResultError(LiveContextError):
    pass


class LiveRecoveryTransientError(LiveContextError):
    pass
