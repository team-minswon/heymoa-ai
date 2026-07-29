"""조립이 만들어 `app.state`에 담는 것.

**슬라이스별 컨테이너를 그대로 안습니다.** 여기서 필드를 다시 펴면 각 슬라이스가
자기 것만 보게 한 의미가 사라집니다.
"""

from dataclasses import dataclass

from heymoa_ai.analysis.api.deps import AnalysisServices
from heymoa_ai.chat.api.deps import ChatServices

__all__ = ["Services"]


@dataclass(frozen=True, slots=True)
class Services:
    analysis: AnalysisServices
    chat: ChatServices
