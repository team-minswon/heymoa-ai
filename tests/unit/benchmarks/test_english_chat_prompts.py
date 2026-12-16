"""영어 묶음이 채팅 실행기가 부르는 지시문·문구를 모두 갖고, 한국어판과 같은 슬롯을 갖는가."""

import re

import pytest

from benchmarks.experiment.definition import Workflow
from benchmarks.languages.calls import called_phrases, called_prompts
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import load_policies

KO = load_policies()
EN = load_policies(language=Language.EN)
CALLED = sorted(called_prompts(Workflow.CHAT, EN) or ())
PHRASES = sorted(called_phrases(Workflow.CHAT))
_SLOT = re.compile(r"\{\{\s*\w+\s*\}\}")
_PLACEHOLDER = re.compile(r"\{[a-z_]+\}")


def test_채팅이_부르는_지시문이_있다() -> None:
    assert CALLED


@pytest.mark.parametrize("name", CALLED)
def test_영어_묶음은_채팅_지시문을_한국어와_다른_글로_갖는다(name: str) -> None:
    assert EN.prompt_fallbacks[name] != KO.prompt_fallbacks[name]


@pytest.mark.parametrize("name", CALLED)
def test_영어_채팅_지시문은_한국어와_같은_슬롯을_갖는다(name: str) -> None:
    assert _SLOT.findall(EN.prompt_fallbacks[name]) == _SLOT.findall(KO.prompt_fallbacks[name])


def test_영어_문구는_채팅이_끼우는_문구를_모두_갖는다() -> None:
    assert set(PHRASES) - EN.phrases.keys() == set()


@pytest.mark.parametrize("name", [name for name in PHRASES if name in KO.phrases])
def test_영어_채팅_문구는_한국어와_같은_자리표시를_갖는다(name: str) -> None:
    assert sorted(_PLACEHOLDER.findall(EN.phrases[name])) == sorted(
        _PLACEHOLDER.findall(KO.phrases[name])
    )
