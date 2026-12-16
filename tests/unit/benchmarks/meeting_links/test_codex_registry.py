"""구독 학생이 자리마다 추론 강도를 어떻게 고르는가. Codex 프로세스는 띄우지 않습니다."""

from benchmarks.meeting_links.codex import CodexRegistry
from heymoa.infrastructure.policies.loading import load_policies

SPEC = load_policies().agendas.final


def test_강도를_안_정하면_자리의_강도를_쓴다() -> None:
    model = CodexRegistry("gpt-6-luna", effort=None).chat_model(SPEC)
    assert model._effort == SPEC.effort.value  # type: ignore[attr-defined]


def test_강도를_정하면_자리와_상관없이_그_강도다() -> None:
    model = CodexRegistry("gpt-6-luna", effort="high").chat_model(SPEC)
    assert model._effort == "high"  # type: ignore[attr-defined]


def test_codex_가_안_받는_강도는_받는_값으로_옮긴다() -> None:
    model = CodexRegistry("gpt-6-luna", effort="minimal").chat_model(SPEC)
    assert model._effort == "low"  # type: ignore[attr-defined]
