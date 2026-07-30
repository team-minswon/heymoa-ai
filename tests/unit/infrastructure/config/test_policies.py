"""패키지에 담긴 yml이 실제로 읽히고, 프롬프트 이름이 서로 맞는가.

정책 자체의 규칙(순환 거절·역할 겹침 거절)은 `application/policies`가 갖고 그쪽에서 봅니다.
여기서 보는 것은 **파일이 패키지에 실려 있고 지금 코드로 파싱된다**는 것뿐입니다.
휠에서 yml이 빠지면 기동이 `FileNotFoundError`로 죽습니다.
"""

from heymoa.infrastructure.config.policies import (
    load_analysis_policy,
    load_chat_policy,
    load_prompts,
)


def test_섹션_정책이_패키지에서_읽힌다() -> None:
    assert load_analysis_policy().sections


def test_역할_정책이_패키지에서_읽힌다() -> None:
    assert load_chat_policy().profiles


def test_프롬프트_fallback이_패키지에서_읽힌다() -> None:
    assert load_prompts()


CODE_PROMPTS = {"chat/rejection"}
"""yml이 아니라 코드 상수로 있는 이름입니다 (`agent/builder.py`의 `REJECTION_PROMPT`).

거절 문구는 역할마다 다를 이유가 없어서 정책에 안 넣었습니다. 이름을 여기 베껴 적는
이유는 이 파일이 그래프 모듈을 import하지 않기 위해서고, 상수가 바뀌면 그쪽 테스트가 잡습니다.
"""


def _used_prompts() -> set[str]:
    chat = load_chat_policy()
    return (
        {section.prompt for section in load_analysis_policy().sections}
        | {spec.orchestrator.prompt for spec in chat.profiles.values()}
        | {spec.prompt for spec in chat.providers.values()}
        | CODE_PROMPTS
    )


def test_모든_프롬프트_이름에_fallback이_있다() -> None:
    """**없으면 그 노드가 첫 호출에서 `KeyError`로 죽습니다.**

    Langfuse를 켜도 마찬가지입니다. fallback은 조회 실패 대비가 아니라 인자라서
    이름이 없으면 조회를 시작하지도 못합니다.
    """
    assert _used_prompts() <= set(load_prompts())


def test_안_쓰는_fallback이_없다() -> None:
    """남아 있으면 프롬프트를 고치러 온 사람이 안 쓰는 것을 고칩니다."""
    assert set(load_prompts()) - _used_prompts() == set()
