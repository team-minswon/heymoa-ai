"""리포 안의 자리를 한 곳에서 답합니다.

테스트가 폴더를 옮길 때마다 `parents[N]`을 세지 않으려는 것입니다.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
"""리포 루트입니다. 이 파일이 `tests/` 직속이라 깊이가 고정입니다."""

SRC = ROOT / "src"
DOCS = ROOT / "docs"
SCRIPTS = ROOT / "scripts"
DATASETS = ROOT / "datasets"
