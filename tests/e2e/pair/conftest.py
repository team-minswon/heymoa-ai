"""heymoa-server 와 heymoa-ai 를 컨테이너로 함께 띄우고 lane 을 끝까지 굴립니다.

**이 자리에서만 보이는 것이 있습니다.** 이미지 빌드 결과, 컨테이너 환경변수 전달, 서비스
이름 해석, 마이그레이션 선행, worker 기동, 그리고 무엇보다 **우리가 만들지 않은 계약과의
왕복**. 픽스처를 우리가 만들면 우리가 모르는 것은 픽스처에도 없습니다 — 실제로 경로 둘,
snapshot 필드, channel vocabulary, 도구 인자, 자격 증명 실패가 전부 여기서만 드러났습니다.

**`heymoa-app:local` 이미지가 있어야 돕니다.** 없으면 큰 소리로 실패합니다 — 조용히
skip 하면 이 검사가 통째로 사라진 것이 초록으로 보입니다.
"""

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "infra"
COMPOSE_FILE = "compose.pair.yml"
SERVER_IMAGE = "heymoa-app:local"
TOKEN = "local-internal-api-token"  # noqa: S105 — 짝 실행 전용 더미입니다
NOTE = "0K9GVJT2C4N01"
WORKSPACE = "0K9GVJT2C4W01"

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

REQUEST = """
import json, urllib.error, urllib.request

body = json.loads(r'''__BODY__''')
data = None if body is None else json.dumps(body).encode()
req = urllib.request.Request(
    "http://localhost:8000__PATH__",
    data=data,
    method="GET" if data is None else "POST",
    headers={
        "Content-Type": "application/json",
        "X-Internal-Token": "local-internal-api-token",
        "Accept": "text/event-stream",
    },
)
try:
    response = urllib.request.urlopen(req, timeout=120)
    print(response.status)
    for line in response:
        print(line.decode().rstrip())
except urllib.error.HTTPError as error:
    print(error.code)
    print(error.read().decode())
"""


def _compose(
    *args: str, check: bool = True, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, *args],
        cwd=COMPOSE,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        check=check,
    )


def _image_exists(name: str) -> bool:
    found = subprocess.run(
        ["docker", "image", "inspect", name], capture_output=True, text=True, check=False
    )
    return found.returncode == 0


@pytest.fixture(scope="session")
def pair() -> Iterator[None]:
    """짝을 띄웁니다. 이미 떠 있으면 그대로 씁니다.

    **`PAIR_KEEP=1` 이면 안 내립니다.** 손으로 이어서 볼 때 쓰는 손잡이입니다.
    """
    if os.environ.get("PAIR_SKIP"):
        pytest.skip("PAIR_SKIP")
    if not _image_exists(SERVER_IMAGE):
        pytest.fail(
            f"{SERVER_IMAGE} 이미지가 없습니다. heymoa-server 에서 먼저 빌드해야 합니다 — "
            "조용히 건너뛰면 짝 검사가 사라진 것이 초록으로 보입니다."
        )
    # **환경은 준비 코드가 갖습니다.** 밖에서 넣게 두면 안 넣고 돌린 판이 조용히 다르게
    # 굴러서, 도구 경로가 빠진 채로 초록이 됩니다.
    # **`--build` 를 붙입니다.** 이름이 고정된 이미지라, 안 붙이면 지난번에 만든
    # fake-model 로 계속 돌아서 새로 늘어난 게이트웨이 경로가 404 로 답합니다.
    _compose("up", "-d", "--wait", "--build", env={"TOOLCALL": "1", "PAIR_NOTE_ID": NOTE})
    try:
        yield None
    finally:
        if not os.environ.get("PAIR_KEEP"):
            _compose("down", "-v", check=False)


STREAM_KEY = "heymoa:turn:{turn_id}"
"""server 가 읽는 키입니다 — heymoa-server `AgentChatStreamKeys.PREFIX`. 우리 producer 의
`stream_key` 를 가져오지 않습니다. 같은 오타를 둘이 나눠 가지면 짝이 못 잡습니다."""

STREAM = """
import json, os, sys, time
import redis

TERMINAL = {"message_end", "error", "tool_approval_request"}
client = redis.Redis.from_url(os.environ["VALKEY_URL"], decode_responses=True)
deadline = time.monotonic() + 120
while True:
    entries = client.xrange("__KEY__", "-", "+")
    frames = [{"event": fields["event"], **json.loads(fields["data"])} for _, fields in entries]
    if frames and frames[-1]["event"] in TERMINAL:
        break
    if time.monotonic() > deadline:
        print(json.dumps([frame["event"] for frame in frames], ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
    time.sleep(0.2)
print(json.dumps(frames, ensure_ascii=False))
"""
"""턴 스트림을 종료 프레임까지 읽습니다. server 의 리더(APP-541)가 하는 일과 같습니다.
`ai` 컨테이너 안에서 돌리는 것은 Valkey 가 그 네트워크에만 있어서이고, 키는 위 계약 상수입니다.
종료 프레임이 기한 안에 안 서면 실패입니다 — 부분 프레임을 성공처럼 돌려주지 않습니다."""


@pytest.fixture(scope="session")
def turn_frames(pair: None) -> Callable[[str], list[dict[str, Any]]]:
    """그 턴의 프레임을 `{"event", ...data}` 목록으로 돌려줍니다. 종료 프레임까지 기다립니다."""

    def read(turn_id: str) -> list[dict[str, Any]]:
        done = subprocess.run(
            ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", "ai", "python", "-"],
            cwd=COMPOSE,
            input=STREAM.replace("__KEY__", STREAM_KEY.format(turn_id=turn_id)),
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            raise AssertionError(f"종료 프레임이 안 왔습니다: {done.stderr.strip()}")
        frames: list[dict[str, Any]] = json.loads(done.stdout.splitlines()[-1])
        return frames

    return read


@pytest.fixture(scope="session")
def ai_call(pair: None) -> Callable[..., tuple[int, list[str]]]:
    """`ai` 컨테이너 안에서 우리 API 를 부릅니다. 호스트 포트 매핑에 안 기댑니다."""

    def call(path: str, body: dict[str, object] | None = None) -> tuple[int, list[str]]:
        script = REQUEST.replace("__PATH__", path).replace("__BODY__", json.dumps(body))
        done = subprocess.run(
            ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", "ai", "python", "-"],
            cwd=COMPOSE,
            input=script,
            capture_output=True,
            text=True,
            check=True,
        )
        lines = done.stdout.splitlines()
        return int(lines[0]), lines[1:]

    return call


FAKE_MODEL = """
import json, urllib.request

body = json.loads(r'''__BODY__''')
data = None if body is None else json.dumps(body).encode()
req = urllib.request.Request(
    "http://fake-model:8100__PATH__",
    data=data,
    method="GET" if data is None else "POST",
    headers={"Content-Type": "application/json"},
)
print(urllib.request.urlopen(req, timeout=30).read().decode())
"""


@pytest.fixture(scope="session")
def fake_model(pair: None) -> Callable[..., dict[str, Any]]:
    """가짜 모델의 손잡이를 실행 중에 바꾸거나(`/configure`) 마지막으로 본 입력을 읽습니다(`/seen`).

    `ai` 컨테이너 안에서 부릅니다 — 가짜 모델은 그 네트워크에만 있습니다.
    """

    def call(path: str, body: dict[str, object] | None = None) -> dict[str, Any]:
        script = FAKE_MODEL.replace("__PATH__", path).replace("__BODY__", json.dumps(body))
        done = subprocess.run(
            ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", "ai", "python", "-"],
            cwd=COMPOSE,
            input=script,
            capture_output=True,
            text=True,
            check=True,
        )
        result: dict[str, Any] = json.loads(done.stdout.splitlines()[-1])
        return result

    return call


@pytest.fixture(scope="session")
def ai_sql(pair: None) -> Callable[[str], str]:
    def query(sql: str) -> str:
        return _compose(
            "exec", "-T", "ai-db", "psql", "-U", "heymoa", "-d", "heymoa_ai", "-tAc", sql
        ).stdout.strip()

    return query


@pytest.fixture(scope="session")
def server_sql(pair: None) -> Callable[[str], str]:
    def query(sql: str) -> str:
        return _compose(
            "exec", "-T", "server-db", "psql", "-U", "heymoa", "-d", "heymoa", "-tAc", sql
        ).stdout.strip()

    return query


@pytest.fixture(scope="session")
def seeded(pair: None, server_sql: Callable[[str], str]) -> None:
    """회의 하나와 첫 발화를 심습니다. `infra/seed-pair.sh` 가 정본입니다."""
    subprocess.run(
        [str(COMPOSE / "seed-pair.sh"), "init"], cwd=COMPOSE, capture_output=True, check=True
    )


@pytest.fixture(scope="session")
def say() -> Callable[[str], None]:
    def emit(text: str) -> None:
        subprocess.run(
            [str(COMPOSE / "seed-pair.sh"), "say", text],
            cwd=COMPOSE,
            capture_output=True,
            check=True,
        )

    return emit
