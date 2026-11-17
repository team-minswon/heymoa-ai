from enum import StrEnum

__all__ = ["SpeakerState"]


class SpeakerState(StrEnum):
    """전사에 화자 정보가 얼마나 실렸는지 나타냅니다.

    ```
    NONE     `speaker` 없음.        결정·변경은 뽑고 담당자는 뽑지 않습니다
    LABELED  `speaker`가 "화자 B".  + 누가 제안하고 누가 반대했나
    NAMED    `speaker`가 "김민수".  + 담당자 이름
    ```
    """

    NONE = "NONE"
    LABELED = "LABELED"
    NAMED = "NAMED"
