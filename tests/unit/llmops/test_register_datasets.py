"""업로드는 케이스 이름을 안정 id로 씁니다. 실제 케이스 파일을 읽어 올립니다.

대조는 이름이 아니라 `metadata.caseHash`로 합니다. 이름만 보면 "고치고 안 올린" 상태가
안 보입니다.
"""

from types import SimpleNamespace
from typing import Any

import pytest
import scripts.register_datasets as reg
from langfuse.api.commons.types.dataset_status import DatasetStatus

from tests.evaluation.chatbot.loading import build_case

ANALYSIS, CHATBOT, RETRIEVAL = reg.DATASETS


class _DatasetItems:
    """`client.api.dataset_items`입니다. 영구 삭제를 부르는지만 봅니다."""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete(self, id: str) -> None:  # noqa: A002 — SDK 인자 이름입니다.
        self.deleted.append(id)


class _Client:
    def __init__(self, remote: dict[str, list[Any]] | None = None, fails: bool = False) -> None:
        self.items: list[dict[str, Any]] = []
        self.created: list[str] = []
        self.api = SimpleNamespace(dataset_items=_DatasetItems())
        self._remote = remote or {}
        self._fails = fails

    def create_dataset_item(self, **kwargs: Any) -> None:
        self.items.append(kwargs)

    def create_dataset(self, **kwargs: Any) -> None:
        self.created.append(kwargs["name"])

    def get_dataset(self, name: str) -> Any:
        if self._fails:
            raise RuntimeError("Langfuse가 응답하지 않습니다")
        return SimpleNamespace(items=self._remote.get(name, []))

    def flush(self) -> None:
        return None


def _remote_item(name: str, raw: dict[str, Any], case_hash: str | None) -> Any:
    metadata: dict[str, Any] = {"why": raw.get("why", "")}
    if case_hash is not None:
        metadata["caseHash"] = case_hash
    return SimpleNamespace(
        id=name, input={"kept": True}, expected_output=["kept"], metadata=metadata
    )


def _synced(dataset: reg.Dataset) -> list[Any]:
    return [_remote_item(name, raw, reg.case_hash(raw)) for name, raw in reg._items(dataset)]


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


# 1. 재현 참조
def test_올린_아이템에_케이스_해시가_남는다() -> None:
    client = _Client()
    _name, raw = next(reg._items(ANALYSIS))

    reg._upsert_item(client, ANALYSIS, "some-case", raw)

    case_hash = client.items[0]["metadata"]["caseHash"]
    assert len(case_hash) == 64
    assert set(case_hash) <= set("0123456789abcdef")


# 2. 해시는 키 순서에 안 흔들린다
def test_키_순서가_달라도_해시가_같다() -> None:
    first = reg.case_hash({"a": 1, "b": {"c": 2, "d": 3}})
    second = reg.case_hash({"b": {"d": 3, "c": 2}, "a": 1})

    assert first == second


def test_내용이_달라지면_해시가_달라진다() -> None:
    assert reg.case_hash({"why": "가"}) != reg.case_hash({"why": "나"})


# 3. 맞으면 아무것도 안 쓴다
def test_해시가_같으면_올릴_것이_없다() -> None:
    client = _Client({"analysis-golden": _synced(ANALYSIS)})

    report = reg.audit(client, ANALYSIS)

    assert report.outdated == ()
    assert client.items == []


# 4. 지금 실물이 이 상태다
def test_해시가_없는_아이템은_올려야_한다() -> None:
    name, raw = next(reg._items(ANALYSIS))
    client = _Client({"analysis-golden": [_remote_item(name, raw, None)]})

    report = reg.audit(client, ANALYSIS)

    assert name in report.outdated


# 5. 장애를 드리프트로 세지 않는다
def test_조회에_실패하면_확인_못_함으로_둔다() -> None:
    client = _Client(fails=True)

    report = reg.audit(client, ANALYSIS)

    assert report.unverified == tuple(sorted(name for name, _ in reg._items(ANALYSIS)))
    assert report.outdated == ()
    assert report.extra == ()


# 6. archive가 데이터를 지우지 않는다
def test_레포에_없는_아이템은_값을_지키며_archive한다() -> None:
    remote = [*_synced(ANALYSIS), _remote_item("사라진-케이스", {"why": "옛것"}, "abc")]
    client = _Client({"analysis-golden": remote})

    report = reg.audit(client, ANALYSIS)
    reg._archive(client, ANALYSIS, report.extra[0])

    assert [item.id for item in report.extra] == ["사라진-케이스"]
    archived = client.items[0]
    assert archived["input"] == {"kept": True}
    assert archived["expected_output"] == ["kept"]
    assert archived["status"] is DatasetStatus.ARCHIVED


# 10. 되돌릴 수 없는 삭제를 안 부른다
def test_archive는_영구_삭제를_부르지_않는다() -> None:
    remote = [_remote_item("사라진-케이스", {"why": "옛것"}, "abc")]
    client = _Client({"analysis-golden": remote})

    report = reg.audit(client, ANALYSIS)
    reg._archive(client, ANALYSIS, report.extra[0])

    assert client.api.dataset_items.deleted == []


# 7. retrieval 입력만으로 케이스가 복원된다
def test_retrieval_입력이_케이스를_그대로_담는다() -> None:
    _name, raw = next(reg._items(RETRIEVAL))
    payload, _expected = RETRIEVAL.payload(raw)

    assert {k: raw[k] for k in ("notes", "outsideNotes", "queries", "boundaryQuery")} == payload


# 8. retrieval 기대값
def test_retrieval_기대값이_질문마다_노트_id를_담는다() -> None:
    _name, raw = next(reg._items(RETRIEVAL))
    _payload, expected = RETRIEVAL.payload(raw)

    assert expected == [query["expect"] for query in raw["queries"]]


# 9. 회귀 방지 — retrieval이 빠졌던 것이 이 검사가 없어서다
def test_케이스_폴더가_전부_데이터셋에_있다() -> None:
    assert {dataset.cases for dataset in reg.DATASETS} == set(reg.EVAL.glob("*/cases"))


# 11. --check는 갈리면 실패로 끝난다
def test_체크는_갈린_것이_있으면_1을_돌려준다() -> None:
    name, raw = next(reg._items(ANALYSIS))
    client = _Client({"analysis-golden": [_remote_item(name, raw, None)]})

    code = reg._check(client)

    assert code == 1
    assert client.items == []


# 12. 장애는 갈림이 아니다
def test_체크는_확인_못_한_것만_있으면_0을_돌려준다(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = _Client(fails=True)

    assert reg._check(client) == 0
    assert "확인 못 함" in capsys.readouterr().out


# 13·14. 실험 직전 사전 점검
def test_갈렸으면_실험을_막고_이름을_알려준다(capsys: pytest.CaptureFixture[str]) -> None:
    name, raw = next(reg._items(ANALYSIS))
    client = _Client({"analysis-golden": [_remote_item(name, raw, None)]})

    synced = reg.require_synced(client, "analysis-golden")

    assert synced is False
    assert name in capsys.readouterr().out


def test_맞으면_실험을_그대로_보낸다() -> None:
    client = _Client({"analysis-golden": _synced(ANALYSIS)})

    assert reg.require_synced(client, "analysis-golden") is True
