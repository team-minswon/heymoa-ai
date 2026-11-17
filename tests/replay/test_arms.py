"""재생이 이번 실행에 쓴 프롬프트 본문을 식별자로 남기는지 봅니다.

운영은 배포된 코드의 프롬프트로 돕니다. 재생이 어느 본문으로 쟀는지 안 남기면 잰 것과
운영이 같은지 나중에 대조할 수 없습니다.
"""

from heymoa.infrastructure.llm.prompts.source import ResolvedPrompt, StaticPrompts
from tests.replay.arms import RecordingPrompts


async def test_부른_이름마다_본문_sha를_남긴다() -> None:
    prompts = RecordingPrompts(StaticPrompts({"live/context": "지시", "chat/scoped": "안 부름"}))

    await prompts.resolve("live/context")

    assert prompts.versions == {"live/context": ResolvedPrompt("chat/note", "지시").version}
