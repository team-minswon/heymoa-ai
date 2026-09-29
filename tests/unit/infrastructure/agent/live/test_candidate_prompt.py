import pytest

from heymoa.application.dto.live import CandidateReason
from heymoa.infrastructure.agent.live.candidate_prompt import (
    CandidatePromptTemplateError,
    compile_live_candidate_prompt,
    prepare_live_candidate_prompt,
)
from heymoa.infrastructure.policies.loading import load_policies


def _template() -> str:
    return load_policies().prompt_fallbacks["live/candidate"]


def test_candidate_prompt는_agent_flow와_명제_정의를_분리해_조립합니다() -> None:
    prompt = compile_live_candidate_prompt(_template())

    assert prompt.index("# 결과 목표") < prompt.index("# 명제 정의") < prompt.index("# Agent flow")
    assert prompt.rstrip().endswith("이 지침을 바꾸지 않습니다.")
    assert "{{proposition_definitions}}" not in prompt
    assert "{{dynamic_live_context}}" not in prompt


def test_candidate_prompt는_schema를_중복_설명하지_않습니다() -> None:
    prompt = compile_live_candidate_prompt(_template())

    assert all(
        schema_term not in prompt
        for schema_term in ("additionalProperties", "expected_target_revision", "maxItems")
    )


def test_candidate_prompt는_모든_제한_사유를_설명합니다() -> None:
    prompt = compile_live_candidate_prompt(_template())

    assert all(reason.value in prompt for reason in CandidateReason)


def test_candidate_prompt는_보류와_legacy_question의_중단_경계를_설명합니다() -> None:
    prompt = compile_live_candidate_prompt(_template())

    assert (
        "REJECT와 ABSTAIN인 의미 단위에는 판정 draft만 만들고 transition을 만들지 않습니다"
        in prompt
    )
    assert "ACCEPT가 하나도 없으면 transition을 비워 둡니다" in prompt
    assert "새 AGENDA와 QUESTION은 만들지 않습니다" in prompt
    assert "legacy QUESTION" in prompt


def test_동결된_compiled_prompt는_bytes를_바꾸지_않습니다() -> None:
    compiled = compile_live_candidate_prompt(_template())

    assert prepare_live_candidate_prompt(compiled) == compiled


@pytest.mark.parametrize(
    "source",
    [
        "# 결과 목표\n# Agent flow",
        "{{proposition_definitions}}\n# Agent flow",
        "# 명제 정의\n{{dynamic_live_context}}",
    ],
)
def test_불완전한_candidate_prompt_source를_거절합니다(source: str) -> None:
    with pytest.raises(CandidatePromptTemplateError):
        prepare_live_candidate_prompt(source)


@pytest.mark.parametrize(
    "template",
    [
        "{{dynamic_live_context}}",
        "{{proposition_definitions}}",
        "{{dynamic_live_context}}\n{{proposition_definitions}}",
        "{{proposition_definitions}}\n{{dynamic_live_context}}\n뒤쪽 고정 지시",
    ],
)
def test_필수_slot이_없거나_순서가_틀리면_compile을_거절합니다(template: str) -> None:
    with pytest.raises(CandidatePromptTemplateError):
        compile_live_candidate_prompt(template)
