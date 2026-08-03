"""골든셋을 Langfuse 데이터셋으로 올립니다 (멱등).

분석 6건은 `analysis-golden`으로, 챗봇 케이스는 `chatbot-golden`으로 갑니다.
케이스 이름이 아이템 id입니다. 같은 id 재업로드는 upsert라 여러 번 돌려도 안전합니다.

실행: `uv run python -m scripts.register_datasets`
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.)
"""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heymoa.infrastructure.config.settings import ObservabilitySettings

EVAL = Path(__file__).resolve().parent.parent / "tests" / "evaluation"


def _analysis_payload(raw: dict[str, Any]) -> tuple[Any, Any]:
    """`input`은 전사 복원에 필요한 것만 담습니다."""
    return {
        "segments": raw["segments"],
        "language": raw["language"],
        "participants": raw["participants"],
    }, raw["expect"]


def _chatbot_payload(raw: dict[str, Any]) -> tuple[Any, Any]:
    """챗봇은 케이스 전체가 입력입니다. 노트 대역과 검색 hit까지 있어야 답을 다시 만듭니다."""
    return raw, [turn["expect"] for turn in raw["turns"]]


@dataclass(frozen=True, slots=True)
class Dataset:
    name: str
    description: str
    cases: Path
    payload: Callable[[dict[str, Any]], tuple[Any, Any]]


DATASETS = (
    Dataset(
        "analysis-golden", "분석 골든셋 (합성 전사)", EVAL / "analysis" / "cases", _analysis_payload
    ),
    Dataset(
        "chatbot-golden", "챗봇 골든셋 (합성 노트)", EVAL / "chatbot" / "cases", _chatbot_payload
    ),
)


def _items(dataset: Dataset) -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted(dataset.cases.glob("*.json")):
        yield path.stem, json.loads(path.read_text(encoding="utf-8"))


def _upsert_item(client: Any, dataset: Dataset, name: str, raw: dict[str, Any]) -> None:
    """아이템 하나를 `id=name`으로 올립니다."""
    payload, expected = dataset.payload(raw)
    client.create_dataset_item(
        dataset_name=dataset.name,
        id=name,
        input=payload,
        expected_output=expected,
        metadata={"why": raw["why"]},
    )


def main() -> None:
    settings = ObservabilitySettings()
    if not settings.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return

    from langfuse import Langfuse

    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )
    for dataset in DATASETS:
        # 같은 이름 재호출은 멱등입니다. 이미 있으면 그대로 씁니다.
        try:
            client.create_dataset(name=dataset.name, description=dataset.description)
        except Exception:  # noqa: S110 — 이미 존재하면 넘어갑니다.
            pass
        for name, raw in _items(dataset):
            _upsert_item(client, dataset, name, raw)
            print(f"upsert  {dataset.name}  {name}")
    client.flush()


if __name__ == "__main__":
    main()
