"""heymoa-server 와 heymoa-ai 를 컨테이너로 함께 띄우고 lane 을 끝까지 굴립니다.

**이 자리에서만 보이는 것이 있습니다.** 이미지 빌드 결과, 컨테이너 환경변수 전달, 서비스
이름 해석, 마이그레이션 선행, worker 기동, 그리고 무엇보다 **우리가 만들지 않은 계약과의
왕복**. 픽스처를 우리가 만들면 우리가 모르는 것은 픽스처에도 없습니다 — 실제로 경로 둘,
snapshot 필드, channel vocabulary, 도구 인자, 자격 증명 실패가 전부 여기서만 드러났습니다.

**`heymoa-app:local` 이미지가 있어야 돕니다.** 없으면 큰 소리로 실패합니다 — 조용히
skip 하면 이 검사가 통째로 사라진 것이 초록으로 보입니다.
"""

import base64
import hashlib
import hmac
import json
import os
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "infra"
COMPOSE_FILE = "compose.pair.yml"
SERVER_IMAGE = os.environ.get("PAIR_SERVER_IMAGE", "heymoa-app:local")
TOKEN = "local-internal-api-token"  # noqa: S105 — 짝 실행 전용 더미입니다
NOTE = "0K9GVJT2C4N01"
WORKSPACE = "0K9GVJT2C4W01"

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
    try:
        # 기동이 도중에 실패해도 반쯤 뜬 컨테이너를 내려야 하므로 `try` 안에서 올립니다.
        _compose("up", "-d", "--wait", "--build", env={"TOOLCALL": "1", "PAIR_NOTE_ID": NOTE})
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
    frames = [
        {"event": fields["event"], "stream_id": entry, **json.loads(fields["data"])}
        for entry, fields in entries
    ]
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
종료 프레임이 기한 안에 안 서면 실패입니다 — 부분 프레임을 성공처럼 돌려주지 않습니다.
`stream_id` 는 항목 id 이고 앞의 밀리초가 그 프레임이 선 시각입니다(`latency.py`)."""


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
def ai_exec(pair: None) -> Callable[..., subprocess.CompletedProcess[str]]:
    """`ai` 컨테이너 안에서 명령 하나를 돌립니다. 종료 코드는 부르는 쪽이 봅니다."""

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return _compose("exec", "-T", "ai", *args, check=False)

    return run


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


@pytest.fixture(scope="session")
def seed(pair: None) -> Callable[..., None]:
    """`infra/seed-pair.sh` 를 `prefix` 로 가른 회의 하나에 부릅니다. 기본 회의는 `seeded`·`say` 가 씁니다."""

    def run(prefix: str, *args: str) -> None:
        subprocess.run(
            [str(COMPOSE / "seed-pair.sh"), *args],
            cwd=COMPOSE,
            capture_output=True,
            check=True,
            env={**os.environ, "PAIR_PREFIX": prefix},
        )

    return run


MEMBER = "0K9GVJT2C4B01"
"""`seed-pair.sh init` 이 심는 회의 시작자입니다."""
ACCESS_SECRET = b"access-token-jwt-secret-12345678901234567890-!@#$%^&*()"  # noqa: S105 — 서버 local 프로필의 더미입니다

SERVER_REQUEST = """
import json, urllib.error, urllib.request

body = json.loads(r'''__BODY__''')
req = urllib.request.Request(
    "http://server:8080__PATH__",
    data=None if body is None else json.dumps(body).encode(),
    method="__METHOD__",
    headers={"Content-Type": "application/json", **__HEADERS__},
)
try:
    response = urllib.request.urlopen(req, timeout=30)
    print(response.status)
    print(response.read().decode())
except urllib.error.HTTPError as error:
    print(error.code)
    print(error.read().decode())
"""


@pytest.fixture(scope="session")
def server_api(pair: None) -> Callable[..., tuple[int, Any]]:
    """회의 시작자로 heymoa-server 의 공개 API 를 부릅니다. `ai` 컨테이너 안에서 서비스 이름으로 닿습니다."""

    def call(method: str, path: str, body: dict[str, object] | None = None) -> tuple[int, Any]:
        return _server_request(
            method, path, body, {"Cookie": f"access_token={_access_token(MEMBER)}"}
        )

    return call


@pytest.fixture(scope="session")
def server_internal_api(pair: None) -> Callable[[str], tuple[int, Any]]:
    """내부 계약 조회를 실제 server HTTP로 호출합니다. 자격 증명은 결과에 싣지 않습니다."""

    def call(path: str) -> tuple[int, Any]:
        return _server_request("GET", path, None, {"X-Internal-Token": TOKEN})

    return call


def _server_request(
    method: str, path: str, body: dict[str, object] | None, headers: dict[str, str]
) -> tuple[int, Any]:
    script = (
        SERVER_REQUEST.replace("__PATH__", path)
        .replace("__METHOD__", method)
        .replace("__BODY__", json.dumps(body))
        .replace("__HEADERS__", json.dumps(headers))
    )
    done = subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", "ai", "python", "-"],
        cwd=COMPOSE,
        input=script,
        capture_output=True,
        text=True,
        check=True,
    )
    status, *rest = done.stdout.splitlines()
    text = "\n".join(rest).strip()
    return int(status), json.loads(text) if text else None


def _access_token(user: str) -> str:
    """서버가 쿠키로 받는 HS256 접근 토큰입니다. 로그인 흐름은 이 검사의 대상이 아닙니다."""

    def encode(raw: bytes) -> bytes:
        return base64.urlsafe_b64encode(raw).rstrip(b"=")

    now = int(time.time())
    claims = {"sub": user, "token_type": "access", "iat": now, "exp": now + 3600}
    signing = (
        encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
        + b"."
        + encode(json.dumps(claims).encode())
    )
    signature = hmac.new(ACCESS_SECRET, signing, hashlib.sha256).digest()
    return (signing + b"." + encode(signature)).decode()


APPROVED_MEETING = "0K9GVJT2M4"
"""분석하고 확정까지 하는 회의입니다. 승인 지식 lane 도 이 확정이 만든 항목·관계를 읽습니다."""
TASK_UTTERANCE = "배포 체크리스트는 제가 할게요"
"""`init` 의 첫 발화가 결정을, 이것이 할 일을 만듭니다(가짜 모델의 `TASK_WORD`)."""
SETTLED = ("REVIEWABLE", "ANALYSIS_FAILED", "CONFIRMED")


def wait_until(read: Callable[[], str], done: Callable[[str], bool], *, seconds: int = 90) -> str:
    """조건이 설 때까지 기다립니다. 시간을 넘기면 마지막 값을 담아 실패합니다.

    조용히 돌려주면 전제가 깨진 것이 두 단계 뒤의 다른 증상으로만 보입니다.
    """
    deadline = time.monotonic() + seconds
    seen = read()
    while not done(seen):
        if time.monotonic() >= deadline:
            raise AssertionError(f"{seconds}초 안에 조건이 서지 않았습니다: 마지막 값={seen!r}")
        time.sleep(1)
        seen = read()
    return seen


DIARIZATION_STEPS = {"SUCCEEDED": "diarize", "FAILED": "diarize-failed"}
"""`seed-pair.sh` 의 화자 분리 단계입니다. None 은 잡을 안 만든 회의(pyannote 꺼짐·소리 없음)입니다."""


@pytest.fixture(scope="session")
def analyse(
    seed: Callable[..., None],
    server_api: Callable[..., tuple[int, Any]],
) -> Callable[..., str]:
    """`prefix` 의 회의를 발화 직후 곧바로 끝내고 분석이 멈출 때까지 기다립니다. 노트 id 를 돌려줍니다.

    서버는 종료 경계까지 반영이 끝나면 화자 분리와 상관없이 요약 요청(A)을 스스로 한 번 보냅니다. 그래서 마지막
    발화가 반영되기 전에 회의가 끝나는 경합을 모든 시나리오가 지납니다.
    """

    def run(
        prefix: str, diarization: str | None = "SUCCEEDED", utterance: str = TASK_UTTERANCE
    ) -> str:
        note = f"{prefix}N01"
        seed(prefix, "init")
        seed(prefix, "say", utterance)
        seed(prefix, "meeting")
        if diarization is not None:
            seed(prefix, DIARIZATION_STEPS[diarization])
        # 종료가 **갱신된 노트**를 돌려줍니다 (APP-685). 204 였던 동안 화면이 종료 뒤 상태를
        # 스스로 지어냈고 종료 시각은 브라우저의 시계였습니다.
        assert server_api("POST", f"/v1/notes/{note}/meeting-end")[0] == 200
        wait_until(lambda: flow_status(server_api, note), lambda s: s in SETTLED)
        return note

    return run


def flow_status(server_api: Callable[..., tuple[int, Any]], note: str) -> str:
    status: str = server_api("GET", f"/v1/notes/{note}/analyses/flow")[1]["data"]["status"]
    return status


@pytest.fixture(scope="session")
def analysed(analyse: Callable[[str], str]) -> str:
    return analyse(APPROVED_MEETING)


@pytest.fixture(scope="session")
def approved(
    analysed: str, server_sql: Callable[[str], str], server_api: Callable[..., tuple[int, Any]]
) -> int:
    """분석한 회의의 결정·할 일을 프로젝트에 선택한 뒤 확정합니다.

    회의 끝 남은 도착분의 관계는 실시간 흐름이 분석과 따로 원장에 덧붙입니다. 확정은 그때까지의 원장만 지식으로
    옮기므로, 그 관계가 원장에 선 뒤에 확정합니다.

    결정과 할 일은 항목마다 `projectSelected` 로 골라야 프로젝트에 들어갑니다(APP-1269). 안 고르면 확정은
    200 인데 승인 지식도 프로젝트 할 일도 0건이라, 뒤 테스트가 전부 원인 모를 빈 결과로 실패합니다.
    """
    wait_until(
        lambda: server_sql(f"SELECT count(*) > 0 FROM relation_events WHERE note_id='{analysed}'"),
        lambda value: value == "t",
    )
    review = _select_project_items(server_api, analysed)
    status, response = server_api(
        "POST",
        f"/v1/notes/{analysed}/approval",
        {
            "requestId": f"{APPROVED_MEETING}K01",
            "reviewId": review["reviewId"],
            "reviewRevision": review["reviewVersion"],
            "projectSelectionConfirmed": True,
        },
    )
    assert status == 200, response
    return status


def _select_project_items(
    server_api: Callable[..., tuple[int, Any]], note_id: str
) -> dict[str, Any]:
    """결정·할 일을 공개 API로 선택하며 매번 최신 검토 판을 받습니다."""
    path = f"/v1/notes/{note_id}/meeting-review"
    status, response = server_api("GET", path)
    assert status == 200, response
    review: dict[str, Any] = response["data"]
    selected = [
        item["itemId"] for item in review["items"] if item["kind"] in {"DECISION", "ACTION_ITEM"}
    ]
    for item_id in selected:
        item = next(item for item in review["items"] if item["itemId"] == item_id)
        status, response = server_api(
            "PATCH",
            f"{path}/items/{item_id}",
            {
                "expectedReviewVersion": review["reviewVersion"],
                "expectedItemRevision": item["revision"],
                "projectSelected": True,
            },
        )
        assert status == 200, response
        review = response["data"]
    return review
