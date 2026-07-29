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
from pydantic import BaseModel

from heymoa_ai.analysis.adapters.callbacks import AnalysisError, FailedCallback, SucceededCallback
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


CONSTRAINTS = ("minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum")
"""**우리가 실제로 쓰는 제약만 봅니다.** 전부 훑으면 계약이 안 쓰는 키워드까지 요구하게 됩니다."""


def _schemas(document: dict[str, Any]) -> dict[str, Any]:
    schemas: dict[str, Any] = document["components"]["schemas"]
    return schemas


def _ours_schemas(app: FastAPI) -> dict[str, Any]:
    """생성 스키마에 우리가 **보내는** 모델을 얹습니다. 계약 이름으로 담습니다."""
    return {
        **_schemas(_ours(app)),
        **{name: model.model_json_schema() for name, model in OUTBOUND.items()},
    }


def _constraints(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """`필드 → {제약: 값}`으로 폅니다. 제약이 없는 필드는 안 담습니다."""
    return {
        name: found
        for name, spec in schema.get("properties", {}).items()
        if (found := {key: spec[key] for key in CONSTRAINTS if key in spec})
    }


ALIASES = {"TranscriptSegment": "TranscriptSegmentIn"}
"""계약과 구현의 이름이 다른 것입니다.

**이 표가 없으면 그 스키마가 대조에서 통째로 빠집니다** — `name in ours`가 거짓이라
조용히 건너뜁니다 (PR #74 리뷰 2회차 P2).
"""

OUTBOUND: dict[str, type[BaseModel]] = {
    "AnalysisSucceededCallback": SucceededCallback,
    "AnalysisFailedCallback": FailedCallback,
    "AnalysisError": AnalysisError,
}
"""**우리가 보내는** 것이라 OpenAPI에 안 나옵니다. pydantic 모델이 그 자리를 대신합니다.

우리가 서비스하는 경로가 아니라서 생성 스키마에 없을 뿐, 계약이 정한 모양은 있습니다.
빼두면 server가 파싱하는 본문이 검사 밖에 남습니다.
"""

NOT_A_SHAPE = {"AnalysisResultCallback"}
"""`oneOf` 묶음이라 자기 필드가 없습니다. 대조할 제약이 없습니다."""

AHEAD_OF_CONTRACT: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "CreateAnalysisRequest": (
        {
            "analysisId": {"minLength": 1, "maxLength": 32},
            "noteId": {"minLength": 1, "maxLength": 32},
            "segments": {"minItems": 1},
        },
        {},
    ),
    "AgentChatMessageRequest": ({"message": {"minLength": 1}}, {}),
}
"""계약보다 엄격한 채로 **아직 남아 있는** 제약입니다. 값까지 적습니다.

모델 이름만 적으면 그 모델 안에서 제약이 바뀌어도(예: `maxLength`를 31로) 안 걸립니다 —
예외가 회귀를 가리게 됩니다 (PR #74 리뷰 1회차 P2).

계약 쪽 PR(team-minswon/docs#5)이 병합되면 이 표가 비어야 합니다. **영구 예외가 아니라
진행 중이라는 표시입니다** (APP-234).

**양쪽을 다 적습니다.** 우리 것만 적으면 계약 쪽이 바뀌어도(예: `minItems: 2`가 생겨도)
안 걸립니다 — 예외가 계약 변경을 가리게 됩니다 (PR #74 리뷰 2회차 P2).

**이 청소는 로컬에서만 강제됩니다.** CI에는 `../docs`가 없어 계약을 읽는 검사가 통째로
skip되기 때문입니다 (APP-277). 그것이 풀리기 전까지는 사람이 봐야 합니다.
"""


def test_필드_제약이_계약과_같다(app: FastAPI) -> None:
    """**구현이 계약보다 엄격해도 계약 위반입니다.**

    `segments`에 `min_length=1`이 걸려 있는데 계약에는 `minItems`가 없어서, 계약상 유효한
    payload를 우리가 400으로 거절하고 있었습니다 (APP-234). 경로·operationId·응답만 보던
    이 파일이 그것을 못 잡았습니다.

    **이 검사를 붙이자 같은 종류가 넷 더 나왔습니다** — id 둘의 길이 제약과 메시지 최소 길이.
    """
    contracted, ours = _schemas(_contract()), _ours_schemas(app)
    pairs = {
        name: (_constraints(ours[ALIASES.get(name, name)]), _constraints(schema))
        for name, schema in contracted.items()
        if ALIASES.get(name, name) in ours
    }
    mismatched = {name: pair for name, pair in pairs.items() if pair[0] != pair[1]}

    assert mismatched == {k: v for k, v in AHEAD_OF_CONTRACT.items() if k in contracted}


def test_계약의_모든_스키마가_대조된다() -> None:
    """**조용히 건너뛰는 것이 없어야 합니다.**

    구현 쪽 이름을 바꾸고 `ALIASES`를 안 고치면, 그 스키마의 제약이 검사에서 통째로
    빠지는데 테스트는 초록입니다 (PR #74 리뷰 3회차 P2). 뺄 것은 명시적으로만 뺍니다.
    """
    contracted = set(_schemas(_contract()))
    ours = set(_ours_schemas(create_app(Settings())))
    unmapped = {name for name in contracted if ALIASES.get(name, name) not in ours}

    assert unmapped == NOT_A_SHAPE & contracted
