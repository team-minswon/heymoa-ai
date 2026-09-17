"""관계 정책 파일의 무결성과 server 계약 대조입니다(PRO-48 D10)."""

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from heymoa.application.policies.relations import RelationPolicy
from heymoa.infrastructure.policies.loading import load_policies
from tests.contracts import read_contract

_POLICY_FILE = "src/heymoa/infrastructure/policies/relations.yml"


def _raw() -> dict[str, Any]:
    with open(_POLICY_FILE, encoding="utf-8") as file:
        raw: dict[str, Any] = yaml.safe_load(file)
    return raw


def test_끝점_변화의_반응을_하나라도_빼면_기동이_막힙니다() -> None:
    raw = _raw()
    del raw["reactions"]["MERGE"]
    with pytest.raises(ValidationError, match="MERGE"):
        RelationPolicy.model_validate(raw)


def test_겹침_정책이_없는_관계를_가리키면_기동이_막힙니다() -> None:
    raw = _raw()
    raw["pair_policies"][0]["kinds"] = ["SUPPORTS", "NOT_A_RELATION"]
    with pytest.raises(ValidationError, match="NOT_A_RELATION"):
        RelationPolicy.model_validate(raw)


def test_닫힌_상태를_읽을_상태로_두면_기동이_막힙니다() -> None:
    raw = _raw()
    raw["readable_statuses"] = ["PROPOSED", "INVALID"]
    with pytest.raises(ValidationError, match="닫힌"):
        RelationPolicy.model_validate(raw)


@pytest.mark.xfail(
    strict=True,
    reason="관계 사건 계약(PRO-48 D11)이 server 계약에 아직 없습니다. 생기면 이 테스트가 통과로 바뀌어 갱신을 강제합니다",
)
def test_정책의_관계_종류가_server_계약의_관계_사건_종류와_같습니다() -> None:
    schemas = read_contract("contracts/specs/openapi3-server.yml")["components"]["schemas"]
    contract_kinds = set(schemas["RelationEvent"]["properties"]["kind"]["enum"])
    assert contract_kinds == set(load_policies().relations.relations)
