from heymoa.infrastructure.agent.live.candidate_prompt import compile_live_candidate_prompt
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import ROOT


def test_app600_compiled_prompt는_runtime_compiler_bytes와_같다() -> None:
    expected = compile_live_candidate_prompt(load_policies().prompt_fallbacks["live/candidate"])
    artifact = ROOT / "benchmarks" / "experiment" / "candidates" / "app-600" / "compiled-prompt.md"

    assert artifact.read_text(encoding="utf-8") == expected


def test_app600_agent_flow는_일반_담화_결속과_주제_유사성을_구분한다() -> None:
    prompt = compile_live_candidate_prompt(load_policies().prompt_fallbacks["live/candidate"])

    assert "의미 anchor" in prompt
    assert "담화 기능" in prompt
    assert "제안에 대한 수락·거절" in prompt
    assert "질문에 대한 답" in prompt
    assert "같은 주장에 대한 정정·철회" in prompt
    assert "lexical·embedding 유사도만으로는 군집화하지 않습니다" in prompt
    assert "원인·영향·관련성을 새로 추론하지 않고" in prompt
