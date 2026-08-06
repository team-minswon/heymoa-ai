"""코드의 프롬프트 상수를 Langfuse production으로 올립니다 (멱등).

`AgentProfile`·`Section`의 `instruction`이 곧 fallback입니다 — 이 스크립트가 그 상수를
그대로 올려 코드와 Langfuse가 안 갈리게 합니다. production이 이미 같으면 건너뜁니다.

실행: `uv run python -m scripts.register_prompts`
올리지 않고 갈렸는지만 보려면 `--check`입니다. 갈린 것이 있으면 종료 코드가 `1`입니다.
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.)
"""

import argparse
import asyncio
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from heymoa.infrastructure.config.policies import load_prompts
from heymoa.infrastructure.config.settings import ObservabilitySettings
from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.prompts import PromptSource, ResolvedPrompt


class _ProductionPrompts(PromptSource):
    """등록된 production만 봅니다. fallback으로 내려가면 대조할 것이 없어집니다."""

    def __init__(self, client: Any) -> None:
        self._client = client

    async def resolve(self, name: str) -> ResolvedPrompt:
        # cache_ttl_seconds=0으로 캐시를 건너뛰고 실제 production을 봅니다.
        prompt = self._client.get_prompt(name, label="production", cache_ttl_seconds=0)
        return ResolvedPrompt(prompt.prompt, prompt)


def _upsert(client: Any, name: str, content: str) -> str:
    """production이 `content`와 같으면 `"skipped"`, 아니면 새 버전을 만들고 `"created"`."""
    try:
        # cache_ttl_seconds=0으로 캐시를 건너뛰고 실제 production을 봅니다.
        current = client.get_prompt(name, label="production", cache_ttl_seconds=0)
    except Exception:
        current = None
    if current is not None and drift.same_text(content, current.prompt):
        return "skipped"
    client.create_prompt(name=name, prompt=content, labels=["production"], type="text")
    return "created"


def _register(client: Any, fallbacks: Mapping[str, str]) -> None:
    for name, content in sorted(fallbacks.items()):
        result = _upsert(client, name, content)
        print(f"{result:>7}  {name}")
    client.flush()


def _check(client: Any, fallbacks: Mapping[str, str]) -> int:
    """이름마다 대조 결과를 찍고, 갈린 것이 있으면 `1`을 돌려줍니다."""
    report = asyncio.run(drift.audit(_ProductionPrompts(client), fallbacks))
    for name in sorted(fallbacks):
        if name in report.drifted:
            label = "갈림"
        elif name in report.unverified:
            label = "확인 못 함"
        else:
            label = "같음"
        print(f"{label}  {name}")
    return 1 if report.drifted else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="올리지 않고 갈렸는지만 봅니다")
    args = parser.parse_args(argv)

    settings = ObservabilitySettings()
    if not settings.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return 0

    from langfuse import Langfuse

    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )

    # **원본은 `prompts.yml`입니다.** 이름과 본문이 거기 한 벌로 있어서, 올리는 쪽이
    # 목록을 따로 갖지 않습니다. 갖는 순간 둘이 갈라집니다.
    fallbacks = load_prompts()
    if args.check:
        return _check(client, fallbacks)
    _register(client, fallbacks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
