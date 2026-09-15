from heymoa.application.policies.live_propositions import compile_proposition_definitions


def test_명제_정의_prompt는_관문과_대조쌍을_종류별로_만듭니다() -> None:
    prompt = compile_proposition_definitions()

    assert prompt.count("### ") == 5
    assert "ACCEPT" in prompt and "ABSTAIN" in prompt and "REJECT" in prompt
    assert prompt.count("- positive:") == 5
    assert prompt.count("- hard-negative:") == 5
    assert "별도 기한이 없어도 이슈" in prompt
    assert "후속 결정이나 행동이 없어도" in prompt
    assert "### AGENDA" not in prompt
    assert "### QUESTION" not in prompt
