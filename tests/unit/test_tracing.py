"""키가 곧 스위치입니다 — 있을 때만 Langfuse 콜백이 붙습니다."""

from pydantic import SecretStr

from heymoa_ai.platform.config.settings import ObservabilitySettings
from heymoa_ai.platform.observability.tracing import build_tracing_callback_factory, flush_tracing


def test_공개_키가_없으면_빈_목록이다() -> None:
    settings = ObservabilitySettings(langfuse_public_key=SecretStr(""))

    assert build_tracing_callback_factory(settings)() == []


def test_공개_키가_있으면_핸들러가_하나_붙는다() -> None:
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    assert len(build_tracing_callback_factory(settings)()) == 1


def test_턴마다_다른_핸들러를_준다() -> None:
    """**핸들러를 나눠 쓰면 `last_trace_id`가 남의 턴을 가리킵니다.**

    동시에 도는 두 턴이 같은 핸들러를 보면 지연 점수가 엉뚱한 trace에 붙고, 예외도 안 나서
    숫자만 조용히 틀립니다. 그래서 목록이 아니라 팩토리입니다.
    """
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )
    factory = build_tracing_callback_factory(settings)

    assert factory()[0] is not factory()[0]


def test_클라이언트가_없어도_flush는_안_터진다() -> None:
    flush_tracing()
