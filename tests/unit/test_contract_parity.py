"""생성된 OpenAPI가 계약과 같은 경로·operationId·상태코드를 갖는가.

**본문 스키마는 비교하지 않습니다.** 계약은 사람이 쓴 yml이고 우리 건 pydantic이 만든 것이라
표현이 달라서, 필드까지 대조하면 의미 없는 실패만 납니다. 여기서 잡으려는 건 하나입니다 —
계약에 있는 경로가 구현에 없거나, 이름이 어긋나거나, 계약에 없는 응답이 나가는 것.

계약의 원본은 `../docs`의 `origin/main`입니다. 워킹 트리는 남의 브랜치일 수 있어서 안 읽습니다.
"""

import json
import os.path
import subprocess
from typing import Any

import pytest
import yaml
from fastapi import FastAPI

from heymoa_ai.platform.bootstrap.app import create_app
from heymoa_ai.platform.config.settings import Settings

CONTRACT = "develop/MVP1/contracts/openapi3-ai.yml"
"""`../docs`가 계약을 `develop/MVP1/` 아래로 옮겼습니다 (APP-171 이후 두 번째 이동입니다).

CI는 이 레포만 체크아웃해서 아래 `skip`으로 빠집니다. 그래서 경로가 낡아도 CI는 초록이고
로컬에서만 빨갛습니다 — 이 상수가 틀리면 계약 대조가 통째로 안 도는 것과 같습니다.
"""

DOCS_REPO = "../docs"


def _contract() -> dict[str, Any]:
    if not os.path.isdir(DOCS_REPO):
        pytest.skip(f"{DOCS_REPO}가 없습니다. CI에서는 이 레포만 체크아웃합니다 (APP-277)")
    result = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["git", "-C", DOCS_REPO, "show", f"origin/main:{CONTRACT}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(
            f"계약을 읽지 못했습니다. 파일명이 또 바뀌었는지 확인해 주세요: {result.stderr.strip()}"
        )
    return yaml.safe_load(result.stdout)  # type: ignore[no-any-return]


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """스키마만 뽑습니다. lifespan을 안 열어서 DB도 LLM도 안 건드립니다."""
    return create_app(Settings())


def _ours(app: FastAPI) -> dict[str, Any]:
    return app.openapi()


def test_계약의_모든_경로가_구현에_있다(app: FastAPI) -> None:
    """계약의 경로가 전부 구현됐습니다. 하나라도 빠지면 여기서 잡힙니다."""
    contracted = set(_contract()["paths"])
    implemented = set(_ours(app)["paths"])
    known_missing: set[str] = set()

    assert contracted - implemented == known_missing, (
        f"계약에 있는데 구현에 없다: {contracted - implemented - known_missing}"
    )


def test_operationId가_계약과_같다(app: FastAPI) -> None:
    """생성 클라이언트의 메서드 이름이 여기서 나옵니다. 어긋나면 server가 못 붙입니다."""
    contract, ours = _contract(), _ours(app)

    for path, methods in ours["paths"].items():
        for method, spec in methods.items():
            expected = contract["paths"].get(path, {}).get(method, {}).get("operationId")
            if expected:
                assert spec["operationId"] == expected, f"{method.upper()} {path}"


def test_계약에_없는_응답을_내보내지_않는다(app: FastAPI) -> None:
    """FastAPI가 자동으로 붙이는 422가 대표적입니다. 문서가 거짓말을 하면 안 됩니다."""
    contract, ours = _contract(), _ours(app)

    for path, methods in ours["paths"].items():
        for method, spec in methods.items():
            contracted = contract["paths"].get(path, {}).get(method, {}).get("responses")
            if contracted:
                assert set(spec["responses"]) == set(contracted), (
                    f"{method.upper()} {path}: {json.dumps(sorted(spec['responses']))}"
                )
