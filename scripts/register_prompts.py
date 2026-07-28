"""코드의 프롬프트 상수를 Langfuse production으로 올립니다 (멱등).

`AgentProfile`·`Section`의 `instruction`이 곧 fallback입니다 — 이 스크립트가 그 상수를
그대로 올려 코드와 Langfuse가 안 갈리게 합니다. production이 이미 같으면 건너뜁니다.

실행: `uv run python -m scripts.register_prompts`
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.)
"""

from typing import Any

from heymoa_ai.infrastructure.analysis.sections import SECTIONS
from heymoa_ai.infrastructure.chat.profiles import PROFILES
from heymoa_ai.infrastructure.config import Settings


def _upsert(client: Any, name: str, content: str) -> str:
    """production이 `content`와 같으면 `"skipped"`, 아니면 새 버전을 만들고 `"created"`."""
    try:
        # cache_ttl_seconds=0으로 캐시를 건너뛰고 실제 production을 봅니다.
        current = client.get_prompt(name, label="production", cache_ttl_seconds=0)
    except Exception:
        current = None
    if current is not None and current.prompt == content:
        return "skipped"
    client.create_prompt(name=name, prompt=content, labels=["production"], type="text")
    return "created"


def main() -> None:
    settings = Settings()
    if not settings.observability.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return

    from langfuse import Langfuse

    client = Langfuse(
        public_key=settings.observability.langfuse_public_key.get_secret_value(),
        secret_key=settings.observability.langfuse_secret_key.get_secret_value(),
        base_url=settings.observability.langfuse_base_url,
        environment=settings.observability.langfuse_environment,
    )

    items = [(s.prompt_name, s.instruction) for s in SECTIONS]
    items += [(p.prompt_name, p.instruction) for p in PROFILES.values()]
    for name, content in items:
        result = _upsert(client, name, content)
        print(f"{result:>7}  {name}")
    client.flush()


if __name__ == "__main__":
    main()
