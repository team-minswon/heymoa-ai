"""데이터셋 원본을 `datasets/` 의 카드와 색인으로 옮깁니다.

원본마다 하위 명령이 하나입니다. 옮긴 뒤 카드마다 검증기를 돌려, 실물과 어긋나면 멈춥니다.

실행:
  uv run python -m scripts.migrate_datasets ontology --source ../heymoa-ontology
  uv run python -m scripts.migrate_datasets notes --source ../datasets-store
  uv run python -m scripts.migrate_datasets ami --source ../datasets-store/ami/manual
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from scripts.migration.ami import migrate_ami
from scripts.migration.notes_series import migrate_notes
from scripts.migration.ontology import migrate as migrate_ontology

_COMMANDS: dict[str, tuple[Callable[..., tuple[str, ...]], str, str]] = {
    "ontology": (
        migrate_ontology,
        "heymoa-ontology 의 datasets/ 를 옮깁니다",
        "heymoa-ontology 체크아웃",
    ),
    "notes": (migrate_notes, "공개 회의록 시리즈를 옮깁니다", "시리즈 clone 들이 든 폴더"),
    "ami": (migrate_ami, "AMI 코퍼스를 옮깁니다", "AMI 수동 주석의 manual 폴더"),
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, summary, source) in _COMMANDS.items():
        command = commands.add_parser(name, help=summary)
        command.add_argument("--source", type=Path, required=True, help=source)
        command.add_argument("--datasets", type=Path, default=Path("datasets"))
    args = parser.parse_args(argv)

    migrate = _COMMANDS[args.command][0]
    names = migrate(args.source, out=args.datasets)
    print(f"{len(names)} 개를 옮겼고 전부 검증기를 통과했습니다", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
