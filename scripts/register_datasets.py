"""골든셋을 Langfuse 데이터셋으로 올리고, 갈렸는지 대조합니다 (멱등).

레포가 원본이고 Langfuse가 사본입니다. 대조는 케이스 파일 전체의 해시와 원격 본문을
둘 다 봅니다 — 이름만 보면 "케이스를 고치고 안 올린" 상태가, 해시만 보면 Langfuse에서
본문만 고친 상태가 안 보입니다.

**쪼개는 선(250줄)을 넘었지만 한 파일로 둡니다.** 여기 있는 넷(payload 변환 · 대조 ·
올리기와 archive · CLI)은 데이터셋 계약 하나가 바뀌면 같이 바뀝니다. 나누면 그 계약이
네 파일에 흩어지고, 부르는 자리는 여전히 이 스크립트 하나입니다. 데이터셋 종류가 아니라
**쓰는 쪽이 둘 이상**이 될 때 나눕니다.

레포에서 사라진 아이템은 **archive**합니다. 지우지 않습니다. 실험은 ACTIVE 아이템만
태우므로 archive만으로 빠지고, 케이스 파일을 되돌려 다시 올리면 되살아납니다.

실행: `uv run python -m scripts.register_datasets`
올리지 않고 갈렸는지만 보려면 `--check`입니다. 갈린 것이 있으면 종료 코드가 `1`입니다.
(Langfuse 키가 `.env`에 있어야 합니다. 키가 없으면 아무것도 안 하고 끝냅니다.)
"""

import argparse
import hashlib
import json
import logging
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

from langfuse.api import NotFoundError
from langfuse.api.commons.types.dataset_status import DatasetStatus

from heymoa.infrastructure.config.settings import ObservabilitySettings

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "tests" / "evaluation"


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


def _retrieval_payload(raw: dict[str, Any]) -> tuple[Any, Any]:
    """검색은 노트 대역과 질문이 입력이고, 기대값은 질문마다의 정답 노트 id입니다."""
    return {
        "notes": raw["notes"],
        "outsideNotes": raw["outsideNotes"],
        "queries": raw["queries"],
        "boundaryQuery": raw["boundaryQuery"],
    }, [query["expect"] for query in raw["queries"]]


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
        "chatbot-golden",
        "챗봇 골든셋 (합성 노트)",
        ROOT / "datasets" / "samples" / "chatbot-golden-11",
        _chatbot_payload,
    ),
    Dataset(
        "retrieval-golden",
        "검색 골든셋 (합성 워크스페이스)",
        EVAL / "retrieval" / "cases",
        _retrieval_payload,
    ),
)


def case_hash(raw: dict[str, Any]) -> str:
    """케이스 파일 전체의 sha256입니다.

    정규화한 JSON을 재료로 써서, 파일을 다시 포맷하거나 키 순서가 바뀌어도 값이 안 변하고
    내용을 한 글자만 고쳐도 변합니다.
    """
    canonical = json.dumps(raw, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@cache
def _source_commit() -> str:
    """올리는 시점의 HEAD입니다. 되짚기용 참고이고 **대조에는 안 씁니다** — 커밋마다
    값이 달라져서 그것으로 판정하면 커밋 하나마다 전부 갈렸다고 나옵니다."""
    try:
        done = subprocess.run(  # noqa: S603
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except Exception:
        logger.debug("HEAD를 못 읽었습니다", exc_info=True)
        return "unknown"
    return done.stdout.strip() or "unknown"


def _items(dataset: Dataset) -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted(dataset.cases.glob("*.json")):
        yield path.stem, json.loads(path.read_text(encoding="utf-8"))


def _upsert_item(client: Any, dataset: Dataset, name: str, raw: dict[str, Any]) -> None:
    """아이템 하나를 `id=name`으로 올립니다. 같은 id 재업로드는 upsert입니다."""
    payload, expected = dataset.payload(raw)
    client.create_dataset_item(
        dataset_name=dataset.name,
        id=name,
        input=payload,
        expected_output=expected,
        metadata={
            "why": raw["why"],
            "caseHash": case_hash(raw),
            "sourceCommit": _source_commit(),
        },
        status=DatasetStatus.ACTIVE,
    )


def _archive(client: Any, dataset: Dataset, item: Any) -> None:
    """레포에서 사라진 아이템을 비활성으로 돌립니다.

    기존 `input`·`expected_output`을 그대로 되돌려 넣습니다. Langfuse는 부분 갱신이
    없어서 빼면 값이 `None`으로 덮입니다.
    """
    metadata = dict(item.metadata) if isinstance(item.metadata, dict) else {}
    metadata["archivedReason"] = "레포에 케이스 파일이 없습니다"
    client.create_dataset_item(
        dataset_name=dataset.name,
        id=item.id,
        input=item.input,
        expected_output=item.expected_output,
        metadata=metadata,
        status=DatasetStatus.ARCHIVED,
    )


@dataclass(frozen=True, slots=True)
class SyncReport:
    outdated: tuple[str, ...]
    """레포에 있는데 Langfuse의 해시가 다르거나 아이템이 없는 이름입니다."""

    extra: tuple[Any, ...]
    """Langfuse에만 남은 아이템입니다. archive에 기존 값을 되돌려 넣어야 해서
    이름이 아니라 아이템 자체를 듭니다."""

    unverified: tuple[str, ...]
    """데이터셋을 못 읽어 대조를 못 한 이름입니다. **갈림으로 세지 않습니다** —
    Langfuse 장애를 드리프트로 보고하면 경고를 아무도 안 믿게 됩니다."""

    @property
    def drifted(self) -> bool:
        return bool(self.outdated or self.extra)


def _needs_upload(item: Any, raw: dict[str, Any], dataset: Dataset) -> bool:
    """**둘 다 봅니다.** 하나만으로는 각각 놓치는 자리가 있습니다.

    원격 본문은 Langfuse UI에서 고칠 수 있습니다. 그때 `metadata.caseHash`는 그대로라
    해시만 보면 변조된 케이스를 `같음`이라 답합니다.

    해시는 케이스 파일 전체를 재료로 씁니다. `why`처럼 올라가는 payload에 안 담기는
    필드는 본문만 보면 안 잡힙니다.
    """
    if item is None:
        return True
    metadata = item.metadata if isinstance(item.metadata, dict) else {}
    if metadata.get("caseHash") != case_hash(raw):
        return True
    payload, expected = dataset.payload(raw)
    return _canonical(item.input) != _canonical(payload) or _canonical(
        item.expected_output
    ) != _canonical(expected)


def _canonical(value: Any) -> str:
    """키 순서와 표기 차이를 지웁니다. 내용이 같은지만 봅니다."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def audit(client: Any, dataset: Dataset) -> SyncReport:
    """레포 케이스와 Langfuse의 ACTIVE 아이템을 해시로 대조합니다.

    **데이터셋이 없는 것과 Langfuse가 안 되는 것은 다릅니다.** 없는 것은 아직 한 번도
    안 올렸다는 뜻이라 전부 갈린 것이고, 조회가 안 되는 것은 대조를 못 한 것입니다.
    둘을 뭉치면 없는 데이터셋이 종료 코드 0으로 조용히 지나갑니다.
    """
    repo = dict(_items(dataset))
    try:
        remote = {item.id: item for item in client.get_dataset(dataset.name).items}
    except NotFoundError:
        logger.warning("%s가 Langfuse에 없습니다. 아직 한 번도 안 올렸습니다", dataset.name)
        return SyncReport(tuple(sorted(repo)), (), ())
    except Exception:
        logger.debug("데이터셋 조회에 실패했습니다: %s", dataset.name, exc_info=True)
        return SyncReport((), (), tuple(sorted(repo)))

    report = SyncReport(
        tuple(
            name for name in sorted(repo) if _needs_upload(remote.get(name), repo[name], dataset)
        ),
        tuple(remote[name] for name in sorted(remote) if name not in repo),
        (),
    )
    _warn(report, dataset)
    return report


def _warn(report: SyncReport, dataset: Dataset) -> None:
    if report.outdated:
        logger.warning(
            "%s가 레포와 갈렸습니다: %s. `register_datasets`를 돌려야 합니다",
            dataset.name,
            ", ".join(report.outdated),
        )
    if report.extra:
        logger.warning(
            "%s에 레포에 없는 아이템이 남아 있습니다: %s",
            dataset.name,
            ", ".join(item.id for item in report.extra),
        )


def _label(name: str, report: SyncReport) -> str:
    if name in report.outdated:
        return "올려야 함"
    if name in report.unverified:
        return "확인 못 함"
    return "같음"


def _check(client: Any) -> int:
    """아무것도 안 쓰고 대조 결과만 찍습니다. 갈린 것이 있으면 `1`입니다."""
    drifted = False
    for dataset in DATASETS:
        report = audit(client, dataset)
        drifted = drifted or report.drifted
        for name, _raw in _items(dataset):
            print(f"{_label(name, report):>7}  {dataset.name}  {name}")
        for item in report.extra:
            print(f"{'지워야 함':>7}  {dataset.name}  {item.id}")
    return 1 if drifted else 0


def require_synced(client: Any, name: str) -> bool:
    """실험 직전 점검입니다. 갈렸으면 무엇이 갈렸는지 찍고 `False`를 돌려줍니다.

    조회가 실패한 것은 막지 않습니다. Langfuse가 흔들릴 때마다 실험이 통째로 멈추면
    안 되기 때문입니다. 대신 못 봤다는 사실을 과금 전에 보여줍니다.
    """
    dataset = next(d for d in DATASETS if d.name == name)
    report = audit(client, dataset)
    _print_unverified(report, dataset)
    if not report.drifted:
        return True
    for case_name in report.outdated:
        print(f"올려야 함  {name}  {case_name}")
    for item in report.extra:
        print(f"지워야 함  {name}  {item.id}")
    print("`uv run python -m scripts.register_datasets`를 먼저 돌리세요.")
    return False


class SyncOutcome(NamedTuple):
    failed: int
    """올리기나 비활성이 터진 아이템 수입니다."""

    unverified: tuple[str, ...]
    """대조를 못 해서 삭제 반영을 건너뛴 이름입니다. 종료 코드를 정할 때 실패와 같이 셉니다."""


def _print_unverified(report: SyncReport, dataset: Dataset) -> None:
    if report.unverified:
        print(f"확인 못 함  {dataset.name}  {', '.join(report.unverified)}")


def _upload(client: Any, dataset: Dataset, report: SyncReport) -> int:
    """갈린 것을 올립니다. 대조를 못 했으면 전부 올립니다 — upsert가 멱등입니다."""
    failed = 0
    for name, raw in _items(dataset):
        if not report.unverified and name not in report.outdated:
            print(f"{'같음':>7}  {dataset.name}  {name}")
            continue
        try:
            _upsert_item(client, dataset, name, raw)
        except Exception as error:  # noqa: BLE001
            failed += 1
            print(f"{'실패':>7}  {dataset.name}  {name}  {error}")
        else:
            print(f"{'올림':>7}  {dataset.name}  {name}")
    return failed


def _archive_extra(client: Any, dataset: Dataset, report: SyncReport) -> int:
    failed = 0
    for item in report.extra:
        try:
            _archive(client, dataset, item)
        except Exception as error:  # noqa: BLE001
            failed += 1
            print(f"{'실패':>7}  {dataset.name}  {item.id}  {error}")
        else:
            print(f"{'비활성':>7}  {dataset.name}  {item.id}")
    return failed


def _sync(client: Any, dataset: Dataset) -> SyncOutcome:
    """갈린 것을 올리고 사라진 것을 archive합니다. 아이템 하나가 터져도 나머지를 계속 합니다.

    조회가 실패했으면 archive를 건너뜁니다. 무엇이 남았는지 모르는 채로 지울 수 없습니다.
    """
    report = audit(client, dataset)
    _print_unverified(report, dataset)
    failed = _upload(client, dataset, report)
    if report.unverified:
        return SyncOutcome(failed, report.unverified)
    return SyncOutcome(failed + _archive_extra(client, dataset, report), ())


def _register(client: Any) -> int:
    """갈린 것을 올리고 결과를 종료 코드로 냅니다. 반쪽 동기화도 `1`입니다."""
    failed = 0
    unverified = 0
    for dataset in DATASETS:
        # 같은 이름 재호출은 멱등입니다. 이미 있으면 그대로 씁니다.
        try:
            client.create_dataset(name=dataset.name, description=dataset.description)
        except Exception:  # noqa: S110 — 이미 존재하면 넘어갑니다.
            pass
        outcome = _sync(client, dataset)
        failed += outcome.failed
        unverified += len(outcome.unverified)
    client.flush()
    if failed:
        print(f"{failed}건이 실패했습니다.")
    if unverified:
        print("대조를 못 해서 삭제 반영을 건너뛰었습니다. 다시 돌리세요.")
    return 1 if failed or unverified else 0


def _client(settings: ObservabilitySettings) -> Any:
    from langfuse import Langfuse

    return Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="올리지 않고 갈렸는지만 봅니다")
    args = parser.parse_args(argv)

    settings = ObservabilitySettings()
    if not settings.langfuse_public_key.get_secret_value():
        print("Langfuse 키가 없습니다. 아무것도 안 합니다.")
        return 0

    client = _client(settings)
    return _check(client) if args.check else _register(client)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
