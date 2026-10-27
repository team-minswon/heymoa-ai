"""가짜 모델도 현재 제품 출력 경계를 끝까지 통과하는지 확인합니다."""

import importlib.util
import json
from types import ModuleType

import pytest

from heymoa.infrastructure.agent.agendas.model_io import SettleOutput
from heymoa.infrastructure.agent.live.link.relate_checks import RelateChecks
from tests.paths import ROOT


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    directory = ROOT / "infra/fake-model"
    monkeypatch.syspath_prepend(str(directory))
    spec = importlib.util.spec_from_file_location("pair_model", directory / "app.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_안건_소속의_자유_문자열_스키마에서도_실제_입력_번호로_답합니다(model: ModuleType) -> None:
    answer = model.final_summary_output(
        "SettleOutput",
        SettleOutput.model_json_schema(),
        "Summaries:\nP1 (DECISION) Ship Friday\nP2 (ACTION_ITEM) Run QA",
    )
    parsed = SettleOutput.model_validate(answer)
    assert ([member.p for member in parsed.members], parsed.agendas[0].title) == (
        ["P1", "P2"],
        "Pair agenda",
    )


def test_관계_가짜_응답이_현재_검사표_스키마를_통과합니다(model: ModuleType) -> None:
    payload = {
        "input": [
            {
                "content": json.dumps(
                    {
                        "candidates": [
                            {"number": "1", "field": "supports"},
                            {"number": "2", "field": "challenges"},
                        ]
                    }
                )
            }
        ]
    }
    parsed = RelateChecks.model_validate(model._relate_output(payload))
    assert [(check.number, check.verdict) for check in parsed.checks] == [
        ("1", "VALID"),
        ("2", "INVALID"),
    ]
