"""활성화 태스크가 DB 에 못 닿으면 0 이 아닌 코드로 끝나는가. 0 이면 배포가 서비스를 바꿉니다."""

import os
import subprocess
import sys

from tests.paths import ROOT


def test_DB에_못_닿으면_0이_아닌_코드로_끝난다() -> None:
    env = {**os.environ, "DATABASE_URL": "postgresql+psycopg://heymoa:heymoa@127.0.0.1:9/heymoa_ai"}
    done = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        [sys.executable, "-m", "scripts.activate_prompts", "--commit", "test"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode != 0
