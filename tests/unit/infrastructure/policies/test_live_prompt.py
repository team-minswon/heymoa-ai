from heymoa.infrastructure.policies.loading import load_policies


def test_live_prompt는_안건과_질의를_새_명제로_만들지_않습니다() -> None:
    prompt = load_policies().prompt_fallbacks["live/context"]

    assert "새 명제의 kind는 위 다섯 종류뿐" in prompt
    assert "AGENDA와 QUESTION을 만들지 않습니다" in prompt
    assert "그 상태를 ISSUE로 정규화합니다" in prompt
    assert "- QUESTION:" not in prompt
    assert "- AGENDA:" not in prompt
