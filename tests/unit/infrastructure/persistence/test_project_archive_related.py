"""관련 프로젝트 칸이 보관 형식의 버전 해시를 흔들지 않아야 배포 사이의 같은 요청이 충돌하지 않습니다."""

import json
from dataclasses import replace

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.job import (
    ProjectAnalysisJob,
    ProjectAnalysisRequest,
    ProjectPurpose,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.infrastructure.persistence.project_archive import input_version, snapshot_job
from heymoa.presentation.schemas.project_input import ProjectInputBody
from tests.unit.application.project_analysis import test_links as links

inputs = links.inputs
snapshot = links.snapshot

FIXTURE = "tests/fixtures/project_analysis/summary_exchange/request.json"
RECORDED = "6f8faaf02454f4d2985ef08d162e3d306db85dd0489792ef6c411e79da3c9b5c"
"""같은 폴더의 `receipt.json` 이 기록한 입력 버전입니다."""


def test_관련_프로젝트가_없는_입력의_버전은_기록된_값과_같다() -> None:
    request = json.loads(
        open(
            "tests/fixtures/project_analysis/summary_exchange/request.json", encoding="utf-8"
        ).read()
    )

    assert input_version(ProjectInputBody.model_validate(request["inputs"]).to_input()) == RECORDED


def test_관련_프로젝트가_있으면_스냅숏에_실리고_버전이_달라진다(inputs: ProjectInput) -> None:
    alone = replace(inputs, related=())
    job = ProjectAnalysisJob(
        ProjectAnalysisRequest(
            Tsid(1), ProjectPurpose.CROSS_PROJECT_LINKS, inputs, CallbackTarget("http://s/c", None)
        ),
        Tsid(2),
        input_version(inputs),
    )

    assert (
        input_version(inputs) != input_version(alone),
        len(json.loads(snapshot_job(job))["inputs"]["related"]),
    ) == (True, 1)
