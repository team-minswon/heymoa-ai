from dataclasses import replace

from benchmarks.correspondence import DECLARED, SAME, correspondence_of
from benchmarks.experiment.overrides import apply_overrides
from heymoa.infrastructure.policies.loading import load_policies

DEPLOYED = load_policies()
OVERRIDE = {"analysis.sections.overview.effort": "none"}


def test_덮어쓰기_없이_배포_그대로면_동작_같음이다() -> None:
    verdicts = correspondence_of({"baseline": {}}, {"baseline": DEPLOYED}, DEPLOYED)
    assert verdicts["baseline"] == SAME


def test_선언한_덮어쓰기는_선언된_차이다() -> None:
    applied = apply_overrides(DEPLOYED, OVERRIDE)
    verdicts = correspondence_of({"candidate": OVERRIDE}, {"candidate": applied}, DEPLOYED)
    assert verdicts["candidate"] == DECLARED


def test_선언_없이_정책이_다르면_동작_같음이_아니다() -> None:
    applied = apply_overrides(DEPLOYED, OVERRIDE)
    verdicts = correspondence_of({"baseline": {}}, {"baseline": applied}, DEPLOYED)
    assert verdicts["baseline"] == "선언 안 된 차이: 정책"


def test_선언_없이_프롬프트만_달라도_잡는다() -> None:
    fallbacks = {**DEPLOYED.prompt_fallbacks, "analysis/overview": "다른 지시"}
    applied = replace(DEPLOYED, prompt_fallbacks=fallbacks)
    verdicts = correspondence_of({"baseline": {}}, {"baseline": applied}, DEPLOYED)
    assert verdicts["baseline"] == "선언 안 된 차이: 프롬프트"


def test_선언한_덮어쓰기_밖의_차이는_선언_안_된_차이다() -> None:
    declared = apply_overrides(DEPLOYED, OVERRIDE)
    fallbacks = {**declared.prompt_fallbacks, "analysis/overview": "다른 지시"}
    applied = replace(declared, prompt_fallbacks=fallbacks)
    verdicts = correspondence_of({"candidate": OVERRIDE}, {"candidate": applied}, DEPLOYED)
    assert verdicts["candidate"] == "선언 안 된 차이: 프롬프트"
