"""프로젝트 간 연결의 렌더와 출력 복원입니다. 프로젝트 번호·항목 번호가 실제 참조로 돌아옵니다."""

import json
from typing import Any

import pytest
from pydantic import ValidationError
from tests.unit.application.project_analysis import test_links as links

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.infrastructure.agent.analysis.project_links_output import LinksOutput
from heymoa.infrastructure.rendering.project import render_projects

OTHER = links.OTHER
inputs = links.inputs
snapshot = links.snapshot


def payload() -> dict[str, Any]:
    return {
        "links": [
            {
                "source": {"project": 1, "items": [{"number": 1, "revision": 1}]},
                "target": {"project": 2, "items": [{"number": 2, "revision": 2}]},
                "kind": "DEPENDS_ON",
                "judgment": "PROPOSED",
                "reason": "결제 결정이 정산 작업을 전제합니다",
                "conditions": None,
            }
        ],
        "proposals": [
            {
                "title": "정산 자동화",
                "purpose": "대사 자동화",
                "scope": "두 프로젝트의 결정이 닿는 범위",
                "reason": "양쪽 결정이 같은 대사를 전제합니다",
                "basis": [{"project": 2, "items": [{"number": 1, "revision": 1}]}],
            }
        ],
        "limitations": [],
    }


def test_프로젝트마다_번호를_달고_각자의_승인본을_싣습니다(inputs: ProjectInput) -> None:
    rendered = json.loads(render_projects(inputs))["projects"]

    assert [(p["number"], p["approval_version"], len(p["items"])) for p in rendered] == [
        (1, 1, 2),
        (2, 1, 2),
    ]


def test_모델_번호를_프로젝트와_승인항목_참조로_복원하고_제안_식별자는_코드가_매깁니다(
    inputs: ProjectInput,
) -> None:
    result = LinksOutput.model_validate(payload()).to_result(inputs)
    found = result.links[0]

    assert (
        found.target.project_id,
        found.target.items,
        found.label,
        result.proposals[0].proposal_id,
        result.proposals[0].basis[0].project_id,
    ) == (OTHER, (inputs.related[0].items[1].reference,), "의존", "next-1", OTHER)


@pytest.mark.parametrize("fault", ["project", "revision", "kind"])
def test_없는_프로젝트_번호_옛_revision_모르는_종류는_읽지_않습니다(
    inputs: ProjectInput, fault: str
) -> None:
    data = payload()
    if fault == "project":
        data["links"][0]["target"]["project"] = 3
    elif fault == "revision":
        data["links"][0]["target"]["items"][0]["revision"] = 9
    else:
        data["links"][0]["kind"] = "BLOCKS"
    with pytest.raises((ValueError, ValidationError)):
        LinksOutput.model_validate(data).to_result(inputs)
