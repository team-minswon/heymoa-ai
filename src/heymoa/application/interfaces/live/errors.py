__all__ = [
    "LiveAuthError",
    "LiveContextError",
    "LiveContractError",
    "LiveModelBlockedError",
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


class LiveModelBlockedError(LiveContextError):
    """provider 가 이 입력에 답하기를 막았습니다(콘텐츠 필터·거절). 바로 다시 불러도 같은 답입니다.

    다른 실패처럼 배달 횟수에 들고, 상한에 닿으면 그 구간을 처리 불가로 닫습니다.
    """


class LiveSnapshotStoppedError(LiveContextError):
    pass


class LiveSnapshotRequeryError(LiveContextError):
    pass


class LiveUnknownApplyResultError(LiveContextError):
    pass


class LiveRecoveryTransientError(LiveContextError):
    pass
