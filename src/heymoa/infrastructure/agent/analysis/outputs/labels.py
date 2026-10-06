"""회의 분석 구조화 출력이 명제를 가리키는 라벨입니다.

명제는 입력에 보인 라벨(`D1`)을 그대로 받습니다. 라벨이면 종류 글자가 남아 선별의 종류 검사가 잡습니다.
"""

import re
from typing import Annotated

from pydantic import AfterValidator, StrictStr

__all__ = ["ProposalLabel"]

_LEADING_LABEL = re.compile(r"\s*\[?([A-Za-z]\d+)\b")


def _leading_label(text: str) -> str:
    """모델이 라벨 뒤에 종류 이름이나 설명을 붙여 써도(`D1(결정): …`) 앞의 라벨만 넘깁니다."""
    found = _LEADING_LABEL.match(text)
    return found.group(1) if found else text


ProposalLabel = Annotated[StrictStr, AfterValidator(_leading_label)]
"""모델이 낸 명제 라벨입니다. 라벨로 시작하지 않는 글은 그대로 넘겨 선별이 거절하게 합니다."""
