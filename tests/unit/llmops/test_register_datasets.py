"""업로드는 케이스 이름을 안정 id로 씁니다. 실제 케이스 파일을 읽어 올립니다.

대조는 이름이 아니라 `metadata.caseHash`로 합니다. 이름만 보면 "고치고 안 올린" 상태가
안 보입니다.
"""

import subprocess
from types import SimpleNamespace
from typing import Any

import pytest
import scripts.register_datasets as reg
from langfuse.api import NotFoundError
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
    def __init__(
        self,
        remote: dict[str, list[Any]] | None = None,
        fails: bool = False,
        absent: bool = False,
    ) -> None:
        self.items: list[dict[str, Any]] = []
        self.created: list[str] = []
        self.api = SimpleNamespace(dataset_items=_DatasetItems())
        self._remote = remote or {}
        self._fails = fails
        self._absent = absent

    def create_dataset_item(self, **kwargs: Any) -> None:
        self.items.append(kwargs)

    def create_dataset(self, **kwargs: Any) -> None:
        self.created.append(kwargs["name"])

    def get_dataset(self, name: str) -> Any:
        if self._absent:
            raise NotFoundError(body={"message": f"{name}이 없습니다"})
        if self._fails:
            raise RuntimeError("Langfuse가 응답하지 않습니다")
        return SimpleNamespace(items=self._remote.get(name, []))

    def flush(self) -> None:
        return None


def _remote_item(
    name: str,
    raw: dict[str, Any],
    case_hash: str | None,
    body: tuple[Any, Any] = ({"kept": True}, ["kept"]),
) -> Any:
    """원격 아이템 하나. **본문까지 담습니다** — metadata만 담으면 대조가 아이템의
    자기 보고만 보게 되고, Langfuse에서 본문만 고친 경우를 테스트가 못 잡습니다."""
    metadata: dict[str, Any] = {"why": raw.get("why", "")}
    if case_hash is not None:
        metadata["caseHash"] = case_hash
    return SimpleNamespace(id=name, input=body[0], expected_output=body[1], metadata=metadata)


def _synced(dataset: reg.Dataset) -> list[Any]:
    """레포와 실제로 같은 상태입니다. 본문이 레포에서 만든 payload 그대로입니다."""
    return [
        _remote_item(name, raw, reg.case_hash(raw), dataset.payload(raw))
        for name, raw in reg._items(dataset)
    ]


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


def test_데이터셋이_없으면_전부_올려야_한다() -> None:
    """없는 것은 장애가 아니라 아직 한 번도 안 올린 것입니다."""
    report = reg.audit(_Client(absent=True), ANALYSIS)

    assert report.outdated == tuple(sorted(name for name, _ in reg._items(ANALYSIS)))


def test_데이터셋이_없으면_갈린_것으로_센다() -> None:
    """뭉치면 없는 데이터셋이 종료 코드 0으로 조용히 지나갑니다."""
    assert reg.audit(_Client(absent=True), ANALYSIS).drifted is True


def test_장애는_갈린_것으로_세지_않는다() -> None:
    """Langfuse 장애를 드리프트로 보고하면 경고를 아무도 안 믿게 됩니다."""
    assert reg.audit(_Client(fails=True), ANALYSIS).drifted is False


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


# ── 동기화 루프: 한 건이 터져도 나머지가 끝나고, 실패가 성공으로 보이지 않는다 ──


class _FlakyClient(_Client):
    """아이템 하나만 거절합니다. 나머지가 계속 도는지 보려는 것입니다."""

    def __init__(self, boom: str, remote: dict[str, list[Any]] | None = None) -> None:
        super().__init__(remote)
        self._boom = boom

    def create_dataset_item(self, **kwargs: Any) -> None:
        if kwargs["id"] == self._boom:
            raise RuntimeError("Langfuse가 거절했습니다")
        super().create_dataset_item(**kwargs)


class _NoNewDatasetClient(_Client):
    """이미 있는 데이터셋을 다시 만들면 거절하는 서버입니다."""

    def create_dataset(self, **kwargs: Any) -> None:
        raise RuntimeError("이미 있습니다")


def _names(dataset: reg.Dataset) -> list[str]:
    return [name for name, _raw in reg._items(dataset)]


def _uploaded(client: _Client) -> list[str]:
    return [item["id"] for item in client.items]


def _gone(name: str) -> Any:
    return _remote_item(name, {"why": "옛것"}, "abc")


def test_아이템_하나가_터져도_나머지를_올린다() -> None:
    first, *rest = _names(ANALYSIS)
    client = _FlakyClient(first)

    reg._sync(client, ANALYSIS)

    assert _uploaded(client) == rest


def test_올리기가_실패하면_실패_건수로_센다() -> None:
    client = _FlakyClient(_names(ANALYSIS)[0])

    assert reg._sync(client, ANALYSIS).failed == 1


def test_올리기가_실패하면_등록이_1로_끝난다() -> None:
    client = _FlakyClient(_names(ANALYSIS)[0])

    assert reg._register(client) == 1


def test_전부_올라가면_등록이_0으로_끝난다() -> None:
    client = _Client()

    assert reg._register(client) == 0


def test_데이터셋_생성이_거절돼도_아이템을_올린다() -> None:
    client = _NoNewDatasetClient()

    reg._register(client)

    assert _uploaded(client) == _names(ANALYSIS) + _names(CHATBOT) + _names(RETRIEVAL)


def test_등록이_retrieval_데이터셋도_만든다() -> None:
    client = _Client()

    reg._register(client)

    assert "retrieval-golden" in client.created


def test_동기화가_레포에_없는_아이템을_비활성한다() -> None:
    remote = [*_synced(ANALYSIS), _gone("gone-a")]
    client = _Client({"analysis-golden": remote})

    reg._sync(client, ANALYSIS)

    assert client.items[0]["status"] is DatasetStatus.ARCHIVED


def test_비활성이_터져도_다음_아이템을_계속_비활성한다() -> None:
    remote = [*_synced(ANALYSIS), _gone("gone-a"), _gone("gone-b")]
    client = _FlakyClient("gone-a", {"analysis-golden": remote})

    reg._sync(client, ANALYSIS)

    assert _uploaded(client) == ["gone-b"]


def test_비활성이_터지면_실패_건수로_센다() -> None:
    remote = [*_synced(ANALYSIS), _gone("gone-a")]
    client = _FlakyClient("gone-a", {"analysis-golden": remote})

    assert reg._sync(client, ANALYSIS).failed == 1


def test_해시가_같으면_동기화가_아무것도_안_쓴다() -> None:
    client = _Client({"analysis-golden": _synced(ANALYSIS)})

    reg._sync(client, ANALYSIS)

    assert client.items == []


# ── 조회가 실패해도 등록이 침묵하지 않는다 ──


def test_조회에_실패하면_대조를_포기하고_전부_올린다() -> None:
    """못 읽었다고 안 올리면 등록 명령이 이름값을 못 합니다."""
    client = _Client(fails=True)

    reg._sync(client, ANALYSIS)

    assert _uploaded(client) == _names(ANALYSIS)


def test_조회에_실패하면_비활성을_건너뛴다() -> None:
    """무엇이 남았는지 모르는 채로 지울 수 없습니다."""
    client = _Client(fails=True)

    reg._sync(client, ANALYSIS)

    assert [item for item in client.items if item["status"] is DatasetStatus.ARCHIVED] == []


def test_조회에_실패하면_등록이_1로_끝난다() -> None:
    """올리기는 했어도 삭제 반영을 못 했습니다. 0으로 보고하면 실패 은폐입니다."""
    client = _Client(fails=True)

    assert reg._register(client) == 1


def test_조회에_실패하면_등록이_확인_못_한_이름을_찍는다(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = _Client(fails=True)

    reg._register(client)

    assert "확인 못 함" in capsys.readouterr().out


def test_조회에_실패해도_실험은_보내되_확인_못_함을_찍는다(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """장애 때 실험을 막지는 않되, 과금 전에 못 봤다는 사실은 보여야 합니다."""
    client = _Client(fails=True)

    assert reg.require_synced(client, "analysis-golden") is True
    assert "확인 못 함" in capsys.readouterr().out


# ── `--check`의 종료 코드 ──


def test_체크는_남은_아이템만_있어도_1을_돌려준다() -> None:
    client = _Client(
        {
            "analysis-golden": [*_synced(ANALYSIS), _gone("gone-a")],
            "chatbot-golden": _synced(CHATBOT),
            "retrieval-golden": _synced(RETRIEVAL),
        }
    )

    assert reg._check(client) == 1


def test_체크는_앞쪽_데이터셋만_갈려도_1을_돌려준다() -> None:
    """뒤 데이터셋의 판정이 앞의 갈림을 덮으면 안 됩니다."""
    client = _Client(
        {
            "analysis-golden": [],
            "chatbot-golden": _synced(CHATBOT),
            "retrieval-golden": _synced(RETRIEVAL),
        }
    )

    assert reg._check(client) == 1


def test_체크는_전부_맞으면_0을_돌려준다() -> None:
    client = _Client(
        {
            "analysis-golden": _synced(ANALYSIS),
            "chatbot-golden": _synced(CHATBOT),
            "retrieval-golden": _synced(RETRIEVAL),
        }
    )

    assert reg._check(client) == 0


# ── 실험 직전 점검의 계약 ──


def test_조회에_실패해도_실험을_막지_않는다() -> None:
    """Langfuse 장애는 갈림이 아닙니다. 여기서 막으면 장애 때 실험이 통째로 멈춥니다."""
    client = _Client(fails=True)

    assert reg.require_synced(client, "analysis-golden") is True


def test_남은_아이템만_있어도_실험을_막는다() -> None:
    remote = [*_synced(ANALYSIS), _gone("gone-a")]
    client = _Client({"analysis-golden": remote})

    assert reg.require_synced(client, "analysis-golden") is False


@pytest.mark.parametrize("module", ["scripts.run_analysis_eval", "scripts.run_chatbot_eval"])
def test_실험_러너가_쓰는_데이터셋_이름이_실재한다(module: str) -> None:
    """모르는 이름을 주면 `require_synced`가 `StopIteration`으로 터집니다."""
    from importlib import import_module

    name = import_module(module).DATASET_NAME

    assert name in {dataset.name for dataset in reg.DATASETS}


# ── 올릴 때 metadata에 담기는 것 ──


def test_올릴_때_활성_상태로_되돌린다() -> None:
    """케이스 파일을 되돌리면 archive된 아이템이 되살아나야 합니다."""
    client = _Client()
    _name, raw = next(reg._items(ANALYSIS))

    reg._upsert_item(client, ANALYSIS, "some-case", raw)

    assert client.items[0]["status"] is DatasetStatus.ACTIVE


def test_올린_아이템에_소스_커밋이_남는다() -> None:
    client = _Client()
    _name, raw = next(reg._items(ANALYSIS))

    reg._upsert_item(client, ANALYSIS, "some-case", raw)

    assert client.items[0]["metadata"]["sourceCommit"]


def test_git을_못_부르면_소스_커밋이_unknown이다(monkeypatch: pytest.MonkeyPatch) -> None:
    """되짚기 참조를 못 읽는다고 등록이 멈추면 안 됩니다."""

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("git이 없습니다")

    monkeypatch.setattr(subprocess, "run", boom)
    reg._source_commit.cache_clear()
    try:
        assert reg._source_commit() == "unknown"
    finally:
        reg._source_commit.cache_clear()


def test_metadata가_없는_아이템도_올려야_한다() -> None:
    """대조가 `None` metadata에서 터지면 그 데이터셋 전체가 `unverified`로 숨습니다."""
    name = _names(ANALYSIS)[0]
    remote = SimpleNamespace(id=name, input=None, expected_output=None, metadata=None)
    client = _Client({"analysis-golden": [remote]})

    assert name in reg.audit(client, ANALYSIS).outdated


# ── 키가 없는 환경 ──


def test_키가_없으면_클라이언트를_안_만들고_0으로_끝난다(monkeypatch: pytest.MonkeyPatch) -> None:
    """CI처럼 키가 없는 자리에서 조용히 통과해야 합니다. 네트워크를 타면 안 됩니다."""

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("키가 없는데 Langfuse에 붙었습니다")

    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")
    monkeypatch.setattr(reg, "_client", boom)

    assert reg.main([]) == 0


# ── 고치고 안 올린 상태 (성공 기준 1번) ──


class _OneDatasetUnreadableClient(_Client):
    """데이터셋 하나만 못 읽는 서버입니다. 한 건의 장애가 나머지를 삼키는지 봅니다."""

    def __init__(self, unreadable: str, remote: dict[str, list[Any]] | None = None) -> None:
        super().__init__(remote)
        self._unreadable = unreadable

    def get_dataset(self, name: str) -> Any:
        if name == self._unreadable:
            raise RuntimeError("Langfuse가 응답하지 않습니다")
        return super().get_dataset(name)


class _UnreadableFlakyClient(_FlakyClient):
    """조회는 실패하고 올리기도 한 건 거절합니다."""

    def get_dataset(self, name: str) -> Any:
        raise RuntimeError("Langfuse가 응답하지 않습니다")


def _stale(dataset: reg.Dataset) -> list[Any]:
    """첫 케이스만 옛 해시로 남아 있는 원격 상태입니다."""
    name, raw = next(reg._items(dataset))
    return [_remote_item(name, raw, "옛-해시"), *_synced(dataset)[1:]]


def test_케이스를_고치고_안_올리면_올려야_함으로_잡힌다() -> None:
    """이름만 대조하면 여기가 통째로 사각지대가 됩니다."""
    name = _names(ANALYSIS)[0]
    client = _Client({"analysis-golden": _stale(ANALYSIS)})

    assert reg.audit(client, ANALYSIS).outdated == (name,)


def test_케이스를_고치면_그_아이템만_다시_올라간다() -> None:
    """전부 다시 올리면 `sourceCommit`이 안 바뀐 케이스까지 덮입니다."""
    client = _Client({"analysis-golden": _stale(ANALYSIS)})

    reg._sync(client, ANALYSIS)

    assert _uploaded(client) == [_names(ANALYSIS)[0]]


# ── 한 데이터셋의 장애가 나머지를 삼키지 않는다 ──


def test_한_데이터셋만_조회에_실패해도_등록이_1로_끝난다() -> None:
    """뒤 데이터셋이 멀쩡하면 0으로 뭉개지는 자리입니다."""
    client = _OneDatasetUnreadableClient(
        "analysis-golden",
        {"chatbot-golden": _synced(CHATBOT), "retrieval-golden": _synced(RETRIEVAL)},
    )

    assert reg._register(client) == 1


def test_한_데이터셋의_조회가_실패해도_다른_데이터셋을_대조한다() -> None:
    """앞 데이터셋의 예외가 밖으로 새면 뒤 데이터셋은 영영 안 봅니다."""
    client = _OneDatasetUnreadableClient(
        "analysis-golden",
        {"chatbot-golden": _synced(CHATBOT), "retrieval-golden": _synced(RETRIEVAL)},
    )

    reg._register(client)

    assert _uploaded(client) == _names(ANALYSIS)


def test_체크는_확인_못_함이_섞여도_갈림을_1로_낸다() -> None:
    """장애가 갈림을 덮으면 고치고 안 올린 케이스가 초록으로 보입니다."""
    client = _OneDatasetUnreadableClient(
        "analysis-golden",
        {"chatbot-golden": [], "retrieval-golden": _synced(RETRIEVAL)},
    )

    assert reg._check(client) == 1


def test_체크가_남은_아이템의_이름을_찍는다(capsys: pytest.CaptureFixture[str]) -> None:
    """종료 코드만 1이면 무엇을 지워야 하는지 모릅니다."""
    client = _Client({"analysis-golden": [*_synced(ANALYSIS), _gone("gone-a")]})

    reg._check(client)

    assert "gone-a" in capsys.readouterr().out


# ── archive가 기존 값을 지킨다 ──


def test_archive가_이유를_남긴다() -> None:
    """왜 비활성됐는지가 없으면 UI에서 사고와 구분이 안 됩니다."""
    client = _Client({"analysis-golden": [_gone("gone-a")]})
    item = reg.audit(client, ANALYSIS).extra[0]

    reg._archive(client, ANALYSIS, item)

    assert client.items[0]["metadata"]["archivedReason"]


def test_archive가_기존_metadata를_지운다면_안_된다() -> None:
    """되살릴 때 쓰는 값입니다. 빼면 `None`으로 덮입니다."""
    client = _Client({"analysis-golden": [_gone("gone-a")]})
    item = reg.audit(client, ANALYSIS).extra[0]

    reg._archive(client, ANALYSIS, item)

    assert client.items[0]["metadata"]["why"] == "옛것"


def test_metadata가_없는_아이템도_archive된다() -> None:
    """`None` metadata에서 터지면 그 데이터셋의 삭제 반영이 통째로 멈춥니다."""
    remote = SimpleNamespace(id="gone-a", input=None, expected_output=None, metadata=None)
    client = _Client({"analysis-golden": [*_synced(ANALYSIS), remote]})

    reg._sync(client, ANALYSIS)

    assert client.items[0]["status"] is DatasetStatus.ARCHIVED


# ── 조회 실패 경로에도 예외 격리가 산다 ──


def test_조회에_실패한_채_하나가_터져도_나머지를_올린다() -> None:
    first, *rest = _names(ANALYSIS)
    client = _UnreadableFlakyClient(first)

    reg._sync(client, ANALYSIS)

    assert _uploaded(client) == rest


def test_조회에_실패하면_동기화가_확인_못_한_이름을_돌려준다() -> None:
    """종료 코드가 이 값으로 정해집니다. 비면 반쪽 동기화가 0으로 보고됩니다."""
    client = _Client(fails=True)

    assert reg._sync(client, ANALYSIS).unverified == tuple(sorted(_names(ANALYSIS)))


# ── 판정이 명령의 종료 코드까지 오는가 ──


def _cli(monkeypatch: pytest.MonkeyPatch, client: _Client) -> None:
    """키가 있는 환경으로 만들고 Langfuse 대신 이 클라이언트를 쓰게 합니다."""
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setattr(reg, "_client", lambda _settings: client)


def _all_synced() -> dict[str, list[Any]]:
    return {dataset.name: _synced(dataset) for dataset in reg.DATASETS}


def test_전부_맞으면_체크_명령이_0으로_끝난다(monkeypatch: pytest.MonkeyPatch) -> None:
    """이것이 없으면 아래 `1` 검사가 "항상 1"이어도 통과합니다."""
    _cli(monkeypatch, _Client(_all_synced()))

    assert reg.main(["--check"]) == 0


def test_케이스를_고치고_안_올리면_체크_명령이_1로_끝난다(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_check`의 판정이 종료 코드까지 안 오면 파이프라인은 초록으로 봅니다."""
    _cli(monkeypatch, _Client({**_all_synced(), "analysis-golden": _stale(ANALYSIS)}))

    assert reg.main(["--check"]) == 1


def test_올리기가_실패하면_등록_명령이_1로_끝난다(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_register`가 센 실패가 종료 코드로 안 나오면 실패가 성공으로 보고됩니다."""
    _cli(monkeypatch, _FlakyClient(_names(ANALYSIS)[0]))

    assert reg.main([]) == 1


def test_체크_명령은_아무것도_안_올린다(monkeypatch: pytest.MonkeyPatch) -> None:
    """진단이 대상을 바꾸면 갈렸는지를 두 번 다시 못 봅니다."""
    client = _Client({**_all_synced(), "analysis-golden": _stale(ANALYSIS)})
    _cli(monkeypatch, client)

    reg.main(["--check"])

    assert client.items == []


def test_원격_본문만_고쳐도_올려야_함으로_잡힌다() -> None:
    """metadata의 해시는 아이템이 자기에 대해 하는 말입니다. 본문을 봅니다."""
    tampered = [
        _remote_item(name, raw, reg.case_hash(raw), ({"변조됨": True}, ["변조됨"]))
        for name, raw in reg._items(ANALYSIS)
    ]

    report = reg.audit(_Client({ANALYSIS.name: tampered}), ANALYSIS)

    assert report.outdated == tuple(sorted(name for name, _ in reg._items(ANALYSIS)))


def test_why만_고쳐도_올려야_함으로_잡힌다() -> None:
    """해시는 케이스 파일 전체를 재료로 씁니다. payload에 안 담기는 필드도 봅니다."""
    name, raw = next(reg._items(ANALYSIS))
    stale = _remote_item(name, raw, reg.case_hash({**raw, "why": "옛 이유"}), ANALYSIS.payload(raw))

    report = reg.audit(_Client({ANALYSIS.name: [stale]}), ANALYSIS)

    assert name in report.outdated
