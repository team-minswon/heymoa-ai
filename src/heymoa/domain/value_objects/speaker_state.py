from enum import StrEnum

__all__ = ["SpeakerState"]


class SpeakerState(StrEnum):
    """전사에 화자 정보가 얼마나 실렸는지입니다.

    셋을 가르는 이유는 품질이 아니라 **거짓 방지**입니다. 화자를 모르는 전사에 담당자를
    뽑으라고 하면 모델이 지어냅니다 — 「배포는 제가 할게요」의 「제가」가 누군지 모르는데
    이름을 답니다. **틀린 담당자가 박히는 것이 담당자가 비는 것보다 나쁩니다.**

    ```
    NONE     `speaker` 없음.        결정·변경은 뽑는다. 담당자는 못 뽑는다
    LABELED  `speaker`가 "화자 B".  + 누가 제안하고 누가 반대했나
    NAMED    `speaker`가 "김민수".  + 담당자 이름
    ```

    **`LABELED`를 `NONE`으로 접지 않습니다.** 실행 항목에 `화자 B`가 담기면 나중에 사람이
    이름을 붙이는 순간 채워지고, 그게 이름을 붙일 이유가 됩니다.

    **옛 heymoa-server는 이 값을 안 보냅니다.** 그래서 기본이 [NONE]이고, 그 동작이
    지금과 같습니다 — 이 비대칭이 ai를 server보다 먼저 배포할 수 있게 합니다.
    """

    NONE = "NONE"
    LABELED = "LABELED"
    NAMED = "NAMED"
