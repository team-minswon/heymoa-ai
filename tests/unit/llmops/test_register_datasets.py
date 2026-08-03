"""업로드는 케이스 이름을 안정 id로 씁니다. 실제 케이스 파일을 읽어 올립니다."""

from typing import Any

import scripts.register_datasets as reg

from tests.evaluation.chatbot.loading import build_case

ANALYSIS, CHATBOT = reg.DATASETS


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

    reg._upsert_item(client, ANALYSIS, "some-case", raw)

    assert len(client.items) == 1
    item = client.items[0]
    assert item["id"] == "some-case"
    assert item["dataset_name"] == "analysis-golden"
    assert item["input"]["language"] == "ko"
    assert item["input"]["segments"] == [["민수", "안녕"]]
    assert item["expected_output"] == {"action_items": "empty"}
    assert item["metadata"]["why"] == "테스트"


def test_실제_분석_골든셋이_여섯건이다() -> None:
    assert len(list(reg._items(ANALYSIS))) == 6


def test_챗봇_케이스도_전부_올라간다() -> None:
    client = _Client()

    for name, raw in reg._items(CHATBOT):
        reg._upsert_item(client, CHATBOT, name, raw)

    assert len(client.items) == len(list(reg._items(CHATBOT)))


def test_챗봇_아이템은_챗봇_데이터셋으로_간다() -> None:
    client = _Client()
    name, raw = next(reg._items(CHATBOT))

    reg._upsert_item(client, CHATBOT, name, raw)

    assert client.items[0]["dataset_name"] == "chatbot-golden"


def test_챗봇_입력만으로_케이스를_다시_만든다() -> None:
    """스크립트가 아이템만 보고 답을 다시 만들 수 있어야 합니다."""
    _name, raw = next(reg._items(CHATBOT))
    payload, _expected = CHATBOT.payload(raw)

    assert build_case(payload).turns == build_case(raw).turns
