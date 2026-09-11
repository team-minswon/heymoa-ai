"""데이터셋 원본을 `datasets/` 의 카드와 색인으로 옮깁니다.

원본마다 하위 명령이 하나입니다. 옮긴 뒤 카드마다 검증기를 돌려, 실물과 어긋나면 멈춥니다.

실행:
  uv run python -m scripts.migrate_datasets ontology --source ../heymoa-ontology
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from scripts.migration.ontology import migrate


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    ontology = commands.add_parser("ontology", help="heymoa-ontology 의 datasets/ 를 옮깁니다")
    ontology.add_argument("--source", type=Path, required=True, help="heymoa-ontology 체크아웃")
    ontology.add_argument("--datasets", type=Path, default=Path("datasets"))
    args = parser.parse_args(argv)

    names = migrate(args.source, out=args.datasets)
    print(f"{len(names)} 개를 옮겼고 전부 검증기를 통과했습니다", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
