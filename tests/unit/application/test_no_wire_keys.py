"""application 은 server wire(camelCase 키)를 읽지 않습니다. 해석은 infrastructure 의 몫입니다."""

import re
from pathlib import Path

APPLICATION = Path(__file__).resolve().parents[3] / "src/heymoa/application"
_WIRE_KEY = re.compile(r"""\[\s*["'][a-z]+[A-Z]\w*["']\s*\]|\.get\(\s*["'][a-z]+[A-Z]\w*["']""")


def test_application_에_camelCase_키_읽기가_없습니다() -> None:
    offenders = [
        f"{path.relative_to(APPLICATION).as_posix()}:{number}"
        for path in sorted(APPLICATION.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if _WIRE_KEY.search(line)
    ]

    assert offenders == []
