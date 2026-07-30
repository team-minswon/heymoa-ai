"""업로드는 케이스 이름을 안정 id로 씁니다. 실제 6건을 읽어 올립니다."""

from typing import Any

import scripts.register_datasets as reg


class _Client:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def create_dataset_item(self, **kwargs: Any) -> None:
        self.items.append(kwargs)


def test_케이스_이름을_id로_올린다() -> None:
    client = _Client()
    raw = {
        "segments": [["민수", "안녕"]],
        "language": "ko",
        "participants": ["민수"],
        "why": "테스트",
        "expect": {"action_items": "empty"},
    }

    reg._upsert_item(client, "some-case", raw)

    assert len(client.items) == 1
    item = client.items[0]
    assert item["id"] == "some-case"
    assert item["dataset_name"] == reg.DATASET_NAME
    assert item["input"]["language"] == "ko"
    assert item["input"]["segments"] == [["민수", "안녕"]]
    assert item["expected_output"] == {"action_items": "empty"}
    assert item["metadata"]["why"] == "테스트"


def test_실제_골든셋이_여섯건이다() -> None:
    assert len(list(reg._items())) == 6
