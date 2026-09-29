"""S1 template에 application 명제 정의를 결속합니다."""

from heymoa.application.policies.live_propositions import compile_proposition_definitions

__all__ = [
    "CandidatePromptTemplateError",
    "compile_live_candidate_prompt",
    "prepare_live_candidate_prompt",
]

_DEFINITIONS = "{{proposition_definitions}}"
_DYNAMIC_CONTEXT = "{{dynamic_live_context}}"
_COMPILED_HEADINGS = ("# 결과 목표", "# 명제 정의", "# Agent flow", "# 중단 규칙")


class CandidatePromptTemplateError(ValueError):
    pass


def _require_once(template: str, slot: str) -> None:
    if template.count(slot) != 1:
        raise CandidatePromptTemplateError(f"prompt에는 {slot} 슬롯이 정확히 하나 있어야 합니다")


def compile_live_candidate_prompt(template: str) -> str:
    """고정 system prompt를 만들고 별도 Human message인 입력 슬롯은 제거합니다."""
    _require_once(template, _DEFINITIONS)
    _require_once(template, _DYNAMIC_CONTEXT)
    if template.index(_DEFINITIONS) > template.index(_DYNAMIC_CONTEXT):
        raise CandidatePromptTemplateError("명제 정의는 동적 입력보다 앞에 있어야 합니다")
    if template.partition(_DYNAMIC_CONTEXT)[2].strip():
        raise CandidatePromptTemplateError("동적 입력 뒤에는 고정 prompt를 둘 수 없습니다")
    definitions = compile_proposition_definitions().rstrip()
    compiled = template.replace(_DEFINITIONS, definitions).replace(_DYNAMIC_CONTEXT, "")
    return compiled.rstrip() + "\n"


def prepare_live_candidate_prompt(source: str) -> str:
    """배포 template는 compile하고 동결된 최종 prompt는 bytes 그대로 사용합니다."""
    slots = (source.count(_DEFINITIONS), source.count(_DYNAMIC_CONTEXT))
    if slots == (1, 1):
        return compile_live_candidate_prompt(source)
    if slots == (0, 0) and all(heading in source for heading in _COMPILED_HEADINGS):
        return source
    raise CandidatePromptTemplateError("candidate prompt가 template 또는 compiled 계약이 아닙니다")
