"""키가 곧 스위치입니다 — 있을 때만 Langfuse 콜백이 붙습니다."""

import inspect

from pydantic import SecretStr

from heymoa.infrastructure.config.settings import ObservabilitySettings
from heymoa.infrastructure.observability.tracing import build_callback_factory, flush


def test_공개_키가_없으면_빈_목록이다() -> None:
    settings = ObservabilitySettings(langfuse_public_key=SecretStr(""))

    assert build_callback_factory(settings)() == []


def test_공개_키가_있으면_핸들러가_하나_붙는다() -> None:
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    assert len(build_callback_factory(settings)()) == 1


def test_턴마다_다른_핸들러를_준다() -> None:
    """**핸들러를 나눠 쓰면 `last_trace_id`가 남의 턴을 가리킵니다.**

    동시에 도는 두 턴이 같은 핸들러를 보면 지연 점수가 엉뚱한 trace에 붙고, 예외도 안 나서
    숫자만 조용히 틀립니다. 그래서 목록이 아니라 팩토리입니다.
    """
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )
    factory = build_callback_factory(settings)

    assert factory()[0] is not factory()[0]


def test_조각_콜백은_스레드_풀을_거치지_않는다() -> None:
    """langchain 은 동기 콜백을 사건마다 스레드 풀로 넘깁니다. 조각은 턴당 수백 개라 그 왕복이
    운영 채팅 CPU 를 먹습니다. 코루틴이면 루프에서 바로 부릅니다."""
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    handler = build_callback_factory(settings)()[0]

    assert inspect.iscoroutinefunction(handler.on_llm_new_token)


def test_시작과_끝_콜백은_지금처럼_복사한_컨텍스트에서_돈다() -> None:
    """시작 콜백이 OTel 컨텍스트를 붙입니다. 루프에서 바로 돌리면 그 span 이 우리 태스크의 부모가
    되어 Tempo trace 가 Langfuse 에만 있는 span 을 가리킵니다."""
    settings = ObservabilitySettings(
        langfuse_public_key=SecretStr("pk-lf-test"),
        langfuse_secret_key=SecretStr("sk-lf-test"),
    )

    handler = build_callback_factory(settings)()[0]

    assert (handler.run_inline, inspect.iscoroutinefunction(handler.on_chain_start)) == (
        False,
        False,
    )


def test_클라이언트가_없어도_flush는_안_터진다() -> None:
    flush()
