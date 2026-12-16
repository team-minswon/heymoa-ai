"""짝 검사의 모델 대역이 지금의 관계 호출 입력을 읽고 그 출력 스키마로 답하는지 봅니다.

관계 호출의 입력·출력 모양이 바뀌었는데 대역을 안 고치면, 짝 검사에서 관계가 0건이 되어
회의 확정 단계 전체가 원인 모를 시간 초과로만 보입니다(APP-1271 뒤에 그랬습니다).
"""

import importlib.util
from types import ModuleType

import pytest

from heymoa.infrastructure.agent.live.link.relate_checks import (
    RelateChecks,
    render_relate_request,
)
from tests.paths import ROOT
from tests.unit.infrastructure.agent.live.test_relate_call import REQUEST


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    folder = ROOT / "infra/fake-model"
    monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location("pair_model", folder / "app.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _payload(model: ModuleType) -> dict[str, object]:
    rendered = f"관계 후보를 판정합니다.\n\n{render_relate_request(REQUEST)}"
    return {
        "input": [{"role": "user", "content": rendered}],
        "text": {"format": {"name": model.RELATE_SCHEMA}},
    }


def test_관계_호출의_답이_지금의_출력_스키마를_지킨다(model: ModuleType) -> None:
    checks = RelateChecks.model_validate(model._output(_payload(model)))

    assert not checks.has_unknown_numbers(REQUEST)


def test_관계_후보마다_판정을_하나씩_낸다(model: ModuleType) -> None:
    checks = RelateChecks.model_validate(model._output(_payload(model)))

    assert len(checks.checks) == len(REQUEST.candidates)
