"""활성화 태스크가 DB 에 못 닿으면 0 이 아닌 코드로 끝나는가. 0 이면 배포가 서비스를 바꿉니다."""

import os
import subprocess
import sys

from tests.paths import ROOT


def test_DB에_못_닿으면_0이_아닌_코드로_끝난다() -> None:
    # 없는 유닉스 소켓이라 망 상태와 상관없이 바로 실패합니다. TCP 주소는 패킷을 버리는 망에서 매달립니다.
    env = {
        **os.environ,
        "DATABASE_URL": "postgresql+psycopg://heymoa:heymoa@/heymoa_ai?host=/nonexistent-heymoa-socket",
    }
    done = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        [sys.executable, "-m", "scripts.activate_prompts", "--commit", "test"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode != 0
