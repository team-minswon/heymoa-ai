from heymoa.infrastructure.agent.live.candidate_prompt import (
    AGENT_FLOW,
    compile_live_candidate_prompt,
)


def test_candidate_prompt는_agent_flow와_명제_정의를_분리해_조립합니다() -> None:
    prompt = compile_live_candidate_prompt()

    assert prompt.startswith(AGENT_FLOW)
    assert prompt.index("# Agent flow") < prompt.index("# 명제 정의") < prompt.index("# 입력")
    assert "DraftUnit" in prompt
    assert "{{dynamic_live_context}}" in prompt
