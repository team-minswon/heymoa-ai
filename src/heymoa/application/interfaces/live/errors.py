__all__ = [
    "LiveAttemptGoneError",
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
        """server 가 답한 HTTP 상태입니다. 응답을 받지 못했으면 None 입니다."""


class LiveAuthError(LiveContextError):
    pass


class LiveContractError(LiveContextError):
    pass


class LiveRetryableError(LiveContextError):
    pass


class LiveModelRetryableError(LiveRetryableError):
    """모델 호출이 다시 할 실패로 끝났습니다. 서버가 받았으므로 배달 횟수에 셉니다."""


class LiveModelBlockedError(LiveContextError):
    """provider 가 이 입력에 답하지 않았습니다(콘텐츠 필터·거절). 바로 다시 불러도 같습니다.

    배달 횟수에 세고, 상한에 닿으면 그 구간을 처리 불가로 닫습니다.
    """


class LiveSnapshotStoppedError(LiveContextError):
    pass


class LiveSnapshotRequeryError(LiveContextError):
    pass


class LiveUnknownApplyResultError(LiveContextError):
    pass


class LiveRecoveryTransientError(LiveContextError):
    pass


class LiveAttemptGoneError(Exception):
    """닫으려던 시도 행이 없습니다. 노트 삭제 정리가 먼저 지운 자리입니다."""
