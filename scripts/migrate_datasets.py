"""데이터셋 원본을 `datasets/` 의 카드와 색인으로 옮깁니다.

원본마다 하위 명령이 하나입니다. 옮긴 뒤 카드마다 검증기를 돌려, 실물과 어긋나면 멈춥니다.
`body-sha` 는 옮기지 않고, 커밋된 색인에 이 기계의 store 본문으로 `body_sha` 만 채웁니다.

실행:
  uv run python -m scripts.migrate_datasets ontology --source ../heymoa-ontology
  uv run python -m scripts.migrate_datasets notes --source ../datasets-store
  uv run python -m scripts.migrate_datasets ami --source ../datasets-store/ami/manual
  uv run python -m scripts.migrate_datasets parlamint --source <ParlaMint-ES.TEI> --store <store>
  uv run python -m scripts.migrate_datasets parlamint-ko --source <번역 캐시> --store <store>
  uv run python -m scripts.migrate_datasets body-sha --store ../heymoa-ai/datasets/store
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from scripts.migration.ami import migrate_ami
from scripts.migration.catalog import backfill_body_shas
from scripts.migration.notes_series import migrate_notes
from scripts.migration.ontology import migrate as migrate_ontology
from scripts.migration.parlamint import migrate_parlamint, migrate_parlamint_ko

_COMMANDS: dict[str, tuple[Callable[..., tuple[str, ...]], str, str]] = {
    "ontology": (
        migrate_ontology,
        "heymoa-ontology 의 datasets/ 를 옮깁니다",
        "heymoa-ontology 체크아웃",
    ),
    "notes": (migrate_notes, "공개 회의록 시리즈를 옮깁니다", "시리즈 clone 들이 든 폴더"),
    "ami": (migrate_ami, "AMI 코퍼스를 옮깁니다", "AMI 수동 주석의 manual 폴더"),
    "parlamint": (
        migrate_parlamint,
        "ParlaMint-ES 본회의 연속 회의를 옮깁니다",
        "ParlaMint-ES.TEI 폴더",
    ),
    "parlamint-ko": (
        migrate_parlamint_ko,
        "ParlaMint-ES 원문의 한국어 번역본을 만듭니다",
        "번역 캐시 폴더",
    ),
}

_TAKES_STORE = frozenset({"parlamint", "parlamint-ko"})
"""본문을 `--datasets` 밖의 store 에 쓸 수 있는 하위 명령입니다. 워크트리의 store 는 비어 있습니다."""

_BACKFILL = "body-sha"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, summary, source) in _COMMANDS.items():
        command = commands.add_parser(name, help=summary)
        command.add_argument("--source", type=Path, required=True, help=source)
        command.add_argument("--datasets", type=Path, default=Path("datasets"))
        if name in _TAKES_STORE:
            command.add_argument("--store", type=Path, help="본문을 쓸 store 폴더")
    backfill = commands.add_parser(_BACKFILL, help="커밋된 parquet 색인에 body_sha 를 채웁니다")
    backfill.add_argument("--store", type=Path, required=True, help="세션 본문이 든 store 폴더")
    backfill.add_argument("--datasets", type=Path, default=Path("datasets"))
    args = parser.parse_args(argv)

    if args.command == _BACKFILL:
        return _backfill(args.store, args.datasets)
    migrate = _COMMANDS[args.command][0]
    store = {"store": args.store} if args.command in _TAKES_STORE else {}
    names = migrate(args.source, out=args.datasets, **store)
    print(f"{len(names)} 개를 옮겼고 전부 검증기를 통과했습니다", file=sys.stderr)
    return 0


def _backfill(store: Path, datasets: Path) -> int:
    """카드마다 채운 행 수를 적습니다. store 폴더가 없으면 채운 것이 없는 채로 성공하지 않습니다."""
    if not store.is_dir():
        print(f"store 폴더가 없습니다: {store}", file=sys.stderr)
        return 2
    for name, filled in backfill_body_shas(store, out=datasets).items():
        print(f"{name}\t{'세션 본문 없음' if filled is None else filled}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
