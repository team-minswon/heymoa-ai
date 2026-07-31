"""분석 골든셋 6건을 Langfuse 데이터셋으로 올립니다 (멱등).

케이스 이름이 아이템 id입니다. 같은 id 재업로드는 upsert라 여러 번 돌려도 안전합니다.
`register_prompts.py`와 같은 구조입니다.

실행: `uv run python -m scripts.register_datasets`
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.)
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from heymoa_ai.platform.config.settings import Settings

CASES = Path(__file__).resolve().parent.parent / "tests" / "evaluation" / "analysis" / "cases"
DATASET_NAME = "analysis-golden"


def _items() -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted(CASES.glob("*.json")):
        yield path.stem, json.loads(path.read_text(encoding="utf-8"))


def _upsert_item(client: Any, name: str, raw: dict[str, Any]) -> None:
    """아이템 하나를 `id=name`으로 올립니다. `input`은 전사 복원에 필요한 것만 담습니다."""
    client.create_dataset_item(
        dataset_name=DATASET_NAME,
        id=name,
        input={
            "segments": raw["segments"],
            "language": raw["language"],
            "participants": raw["participants"],
        },
        expected_output=raw["expect"],
        metadata={"why": raw["why"]},
    )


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
    # 같은 이름 재호출은 멱등입니다. 이미 있으면 그대로 씁니다.
    try:
        client.create_dataset(name=DATASET_NAME, description="분석 골든셋 (합성 전사)")
    except Exception:  # noqa: S110 — 이미 존재하면 넘어갑니다.
        pass
    for name, raw in _items():
        _upsert_item(client, name, raw)
        print(f"upsert  {name}")
    client.flush()


if __name__ == "__main__":
    main()
