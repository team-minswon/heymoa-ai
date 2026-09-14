"""채팅 게이트가 도는 골든 케이스입니다. 본문은 데이터셋 `chatbot-golden-11` 에 있습니다."""

from benchmarks.chat.cases import load_cases
from tests.paths import DATASETS

_CASES = load_cases(DATASETS / "samples" / "chatbot-golden-11")

CHAT_CASES = tuple(_CASES.values())
CHAT_IDS = tuple(_CASES)
