"""검사 넷의 캐시가 검사를 조용히 건너뛰지 않는가.

빈 캐시를 그대로 읽으면 "✗가 없다"가 되어 통과로 나옵니다. 실제로 한 번 생겼습니다.
검사를 안 돌리고 초록을 내는 것이라 다른 어떤 실패보다 비쌉니다.
"""

import subprocess
from pathlib import Path

LIB = Path("harness/current/lib/assert.sh").resolve()

STUB = """
set -uo pipefail
source "{lib}"
# 진짜 검사를 돌리지 않습니다. 캐시 판정만 봅니다
uv() {{ return 0; }}
export FLOW_WORK="{work}"
verify_four >/dev/null 2>&1
"""


def _run(work: Path) -> None:
    subprocess.run(  # noqa: S603  인자를 이 파일이 다 만듭니다
        ["bash", "-c", STUB.format(lib=LIB, work=work)],
        cwd=Path.cwd(),
        check=False,
        capture_output=True,
    )


def test_빈_캐시를_통과로_읽지_않는다(tmp_path: Path) -> None:
    """빈 파일을 심어두고 부르면, 검사를 다시 돌려 내용이 채워져야 합니다."""
    _run(tmp_path)
    caches = list(tmp_path.glob("verify-*"))
    for cache in caches:
        cache.write_text("", encoding="utf-8")

    _run(tmp_path)

    assert all(cache.read_text(encoding="utf-8") for cache in caches)
