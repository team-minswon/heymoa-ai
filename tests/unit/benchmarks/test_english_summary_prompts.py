"""영어 묶음이 회의 요약 실행기가 부르는 지시문을 모두 갖고, 한국어판과 같은 슬롯을 갖는가."""

import re

import pytest

from benchmarks.experiment.definition import Workflow
from benchmarks.languages.calls import called_prompts
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import load_policies

KO = load_policies()
EN = load_policies(language=Language.EN)
CALLED = sorted(called_prompts(Workflow.MEETING_SUMMARY, EN) or ())
_SLOT = re.compile(r"\{\{\s*\w+\s*\}\}")


@pytest.mark.parametrize("name", CALLED)
def test_영어_묶음은_요약_지시문을_한국어와_다른_글로_갖는다(name: str) -> None:
    assert EN.prompt_fallbacks[name] != KO.prompt_fallbacks[name]


@pytest.mark.parametrize("name", CALLED)
def test_영어_요약_지시문은_한국어와_같은_슬롯을_갖는다(name: str) -> None:
    assert _SLOT.findall(EN.prompt_fallbacks[name]) == _SLOT.findall(KO.prompt_fallbacks[name])
