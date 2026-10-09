"""코드의 프롬프트 상수를 Langfuse production으로 올립니다 (멱등).

`AgentProfile`·`Section`의 `instruction`이 곧 fallback입니다 — 이 스크립트가 그 상수를
그대로 올려 코드와 Langfuse가 안 갈리게 합니다. production이 이미 같으면 건너뜁니다.

실행: `uv run python -m scripts.register_prompts`
올리지 않고 갈렸는지만 보려면 `--check`입니다. 갈렸거나 못 읽었으면 종료 코드가 `1`입니다.
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.
배포처럼 키가 꼭 있어야 하는 자리는 `--require-keys`를 붙입니다. 그때는 키가 없으면 `2`입니다.)
`LANGFUSE_ENABLED=false`면 키가 있어도 `--require-keys`와 상관없이 아무것도 안 하고 `0`으로 끝납니다 —
끈 배포가 Langfuse 장애(크레딧 소진 등)로 실패하면 안 되기 때문입니다(APP-1021).
"""

import argparse
import asyncio
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from heymoa.infrastructure.config.settings import ObservabilitySettings
from heymoa.infrastructure.llm import drift
from heymoa.infrastructure.llm.prompts import ProductionPrompts
from heymoa.infrastructure.policies.loading import load_policies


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
    """이름마다 대조 결과를 찍고, **갈렸거나 못 읽었으면 `1`을 돌려줍니다.**

    못 읽은 것을 0으로 내면 "대조를 안 했다"가 "같다"로 보고됩니다. 실행 중인
    대조(`drift.watch`)가 못 읽음을 갈림으로 안 세는 것과 다릅니다 — 그쪽은 서비스를
    살리는 자리이고 여기는 사람이 돌리는 게이트입니다.
    """
    fetch = load_policies().prompt_fetch
    report = asyncio.run(drift.audit(ProductionPrompts(fetch, client=client), fallbacks))
    for name in sorted(fallbacks):
        if name in report.drifted:
            label = "갈림"
        elif name in report.unverified:
            label = "확인 못 함"
        else:
            label = "같음"
        print(f"{label}  {name}")
    return 1 if report.drifted or report.unverified else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="올리지 않고 갈렸는지만 봅니다")
    parser.add_argument(
        "--require-keys", action="store_true", help="키가 없으면 아무것도 안 하고 2로 끝냅니다"
    )
    args = parser.parse_args(argv)

    settings = ObservabilitySettings()
    # 끈 배포는 Langfuse 에 의존하지 않는다. 크레딧이 소진돼 API 가 403 이어도 배포가 실패하면 안 된다(APP-1021).
    # 끈 상태에서는 프롬프트를 코드의 값으로 쓰므로 올릴 것도, 키가 꼭 있어야 할 이유도 없다
    if not settings.langfuse_enabled:
        print("LANGFUSE_ENABLED=false 라 Langfuse 를 쓰지 않습니다. 아무것도 안 합니다.")
        return 0
    if not settings.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return 2 if args.require_keys else 0

    from langfuse import Langfuse

    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )

    # **원본은 `prompts.yml`입니다.** 이름과 본문이 거기 한 벌로 있어서, 올리는 쪽이
    # 목록을 따로 갖지 않습니다. 갖는 순간 둘이 갈라집니다.
    fallbacks = load_policies().prompt_fallbacks
    if args.check:
        return _check(client, fallbacks)
    _register(client, fallbacks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
