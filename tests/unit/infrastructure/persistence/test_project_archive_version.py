"""보관 형식이 바뀌면 배포 사이에 걸친 같은 요청이 「입력이 다르다」 는 충돌로 끝납니다."""

import json

from heymoa.infrastructure.persistence.runs.project_archive import input_version
from heymoa.presentation.schemas.project_input import ProjectInputBody

FIXTURE = "tests/fixtures/project_analysis/summary_exchange/request.json"
RECORDED = "fd20bfe5b3ef5db464d2b9d20ea806c7c6cc636dbbf0b4241e1927db5d0c4b25"
"""같은 폴더의 `receipt.json` 이 기록한 입력 버전입니다."""


def test_입력의_버전은_기록된_값과_같다() -> None:
    with open(FIXTURE, encoding="utf-8") as file:
        request = json.load(file)

    assert input_version(ProjectInputBody.model_validate(request["inputs"]).to_input()) == RECORDED
