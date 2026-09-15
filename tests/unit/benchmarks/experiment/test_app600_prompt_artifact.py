from heymoa.infrastructure.agent.live.candidate_prompt import compile_live_candidate_prompt
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import ROOT


def test_app600_compiled_prompt는_runtime_compiler_bytes와_같다() -> None:
    expected = compile_live_candidate_prompt(load_policies().prompt_fallbacks["live/candidate"])
    artifact = ROOT / "benchmarks" / "experiment" / "candidates" / "app-600" / "compiled-prompt.md"

    assert artifact.read_text(encoding="utf-8") == expected
