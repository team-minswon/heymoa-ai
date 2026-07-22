"""키가 곧 스위치입니다 — 있을 때만 Langfuse 콜백이 붙습니다."""

from pydantic import SecretStr

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.tracing import build_tracing_callbacks, flush_tracing


def test_공개_키가_없으면_빈_목록이다() -> None:
    settings = Settings(langfuse_public_key=SecretStr(""))

    assert build_tracing_callbacks(settings) == []


def test_공개_키가_있으면_핸들러가_하나_붙는다() -> None:
    settings = Settings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    callbacks = build_tracing_callbacks(settings)

    assert len(callbacks) == 1


def test_클라이언트가_없어도_flush는_안_터진다() -> None:
    flush_tracing()
