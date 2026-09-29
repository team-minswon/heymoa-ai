"""Candidate workflow별 runtime binding 계산 확장점입니다."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from benchmarks.experiment.definition import Workflow
from benchmarks.settings import BenchmarkSettings
from heymoa.infrastructure.policies.loading import Policies

__all__ = [
    "CandidateWorkflowBinding",
    "candidate_workflow_binding_for",
    "register_candidate_workflow_binding",
]

StateOf = Callable[[Policies], object]


@dataclass(frozen=True, slots=True)
class CandidateWorkflowBinding:
    """Workflow가 실제 실행에 쓰는 설정·정책·모델·schema를 고르는 callback 묶음입니다."""

    settings_of: Callable[[BenchmarkSettings], object]
    output_schema_of: Callable[[Policies], object]
    policy_state_of: StateOf
    model_state_of: StateOf
    prompt_names_of: Callable[[Policies], tuple[str, ...]]


_BINDINGS: dict[Workflow, CandidateWorkflowBinding] = {}


def register_candidate_workflow_binding(
    workflow: Workflow, binding: CandidateWorkflowBinding
) -> None:
    """Workflow callback을 한 번 등록합니다. 중복 등록은 조용히 덮지 않습니다."""
    if workflow in _BINDINGS:
        raise ValueError(f"candidate workflow binding이 이미 등록됐습니다: {workflow.value}")
    _BINDINGS[workflow] = binding


def candidate_workflow_binding_for(workflow: Workflow) -> CandidateWorkflowBinding:
    """등록한 callback을 반환하고, 미등록 workflow는 실행 전에 차단합니다."""
    try:
        return _BINDINGS[workflow]
    except KeyError as error:
        raise KeyError(f"candidate workflow binding이 없습니다: {workflow.value}") from error


def _live_output_schema(policies: Policies) -> dict[str, Any]:
    from benchmarks.experiment.candidate_binding import output_schema_of

    return output_schema_of(policies)


register_candidate_workflow_binding(
    Workflow.LIVE,
    CandidateWorkflowBinding(
        settings_of=lambda settings: settings.live.model_dump(mode="json"),
        output_schema_of=_live_output_schema,
        policy_state_of=lambda policies: policies.live.model_dump(mode="json"),
        model_state_of=lambda policies: policies.live.context.model_dump(mode="json"),
        prompt_names_of=lambda policies: (policies.live.context.prompt,),
    ),
)
