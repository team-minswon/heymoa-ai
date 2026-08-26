__all__ = ["LiveContextError", "LiveContractError", "LiveRetryableError"]


class LiveContextError(Exception):
    pass


class LiveContractError(LiveContextError):
    pass


class LiveRetryableError(LiveContextError):
    pass
