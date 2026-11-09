"""채팅 중지가 server → Valkey → ai 로 닿는가 (PRO-72).

server 의 공개 API 로 턴을 보내고 중지합니다. server 는 취소 키를 세운 뒤 알림을 보내고, ai 는 알림으로
바로 끊어야 합니다. 알림 없이 키만 서는 경우(옛 server)는 주기 확인이 끊어야 합니다.

**모델이 조각 사이에서 오래 멈추게 둡니다**(`PIECE_PAUSE_SECONDS`). 채팅 답은 모델 응답이 끝난 뒤에
쓰이므로 그동안 스트림에는 `message_start` 만 있습니다. ai 가 프레임을 안 쓰니 쓰기 안의 키 확인은 중지를
못 보고, 알림이나 주기 확인만 볼 수 있습니다.
"""

import subprocess
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from tests.e2e.pair.conftest import COMPOSE, COMPOSE_FILE, WORKSPACE

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

PAUSE_SECONDS = 12
"""모델이 조각 사이에서 멈추는 시간입니다. 주기 확인(3초)보다 넉넉히 길고, 조각 셋의 멈춤 둘(24초)이
모델 호출 상한(30초) 안이어야 중지 전에 시간 초과로 끝나지 않습니다."""

STREAM_HEAD = """
import json, os, sys, time
import redis

client = redis.Redis.from_url(os.environ["VALKEY_URL"], decode_responses=True)
deadline = time.monotonic() + 60
while time.monotonic() < deadline:
    events = [fields["event"] for _, fields in client.xrange("heymoa:turn:__TURN__", "-", "+")]
    if "message_start" in events:
        print(json.dumps(events))
        sys.exit(0)
    time.sleep(0.05)
sys.exit(1)
"""
"""`message_start` 가 설 때까지 기다립니다. ai 가 모델을 부르기 시작한 뒤입니다."""


def _exec(service: str, *command: str, stdin: str | None = None) -> str:
    done = subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", service, *command],
        cwd=COMPOSE,
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def _logs(service: str, since: str) -> str:
    done = subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, "logs", "--no-color", "--since", since, service],
        cwd=COMPOSE,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def _await_stop(
    turn_id: str, since: str, timeout: float, started: float | None = None
) -> tuple[str, float]:
    """ai 가 이 턴을 끊었다고 남긴 길과 `started`(기본은 지금)부터 그 로그를 본 때까지입니다.

    로그를 다시 읽는 간격(0.1초)과 `docker compose logs` 호출 시간이 더해지므로 실제 지연보다 깁니다.
    기한 안에 안 끊기면 실패입니다."""
    started = time.monotonic() if started is None else started
    while time.monotonic() - started < timeout:
        for line in _logs("ai", since).splitlines():
            if f"turn_id={turn_id}" in line and "중지를 보고 턴을 끊었습니다" in line:
                path = line.split("path=", 1)[1].split()[0].strip('",}')
                return path, time.monotonic() - started
        time.sleep(0.1)
    raise AssertionError(f"{timeout}초 안에 ai 가 턴을 끊지 않았습니다: {turn_id}")


@pytest.fixture
def stalled_model(fake_model: Callable[..., dict[str, Any]]) -> Iterator[None]:
    fake_model(
        "/configure",
        {
            "TOOLCALL": "0",
            "ANSWER_TEXT": "첫 조각입니다. 두 번째 조각입니다. 세 번째 조각입니다.",
            "ANSWER_CHUNKS": "3",
            "PIECE_PAUSE_SECONDS": str(PAUSE_SECONDS),
        },
    )
    yield
    fake_model("/configure", {})


def _start_turn(server_api: Callable[..., tuple[int, Any]]) -> tuple[str, str]:
    _, created = server_api("POST", f"/v1/workspaces/{WORKSPACE}/agent-chats", {"title": "중지 짝"})
    chat = created["data"]["chatId"]
    status, sent = server_api(
        "POST",
        f"/v1/agent-chats/{chat}/messages",
        {"message": "회의 내용을 알려 주세요", "noteIds": [], "projectIds": []},
    )
    assert status in (200, 201, 202), sent
    turn = sent["data"]["turnId"]
    _exec("ai", "python", "-", stdin=STREAM_HEAD.replace("__TURN__", turn))
    return chat, turn


def _cancel_by_user(
    server_api: Callable[..., tuple[int, Any]], *, attempts: int = 2
) -> tuple[str, str, float]:
    """턴을 보내고 server 공개 API 로 중지합니다. 시계는 중지 요청 **전에** 켭니다.

    server 의 `SET` 과 `PUBLISH` 사이(1ms 안팎)에 주기 확인의 조회가 끝나면 정상적으로 `sweep` 이 먼저 끊습니다.
    알림 경로를 보려는 시험이라 그때는 한 번 더 돌립니다 — 두 번 연달아 겹칠 일은 사실상 없습니다."""
    for _ in range(attempts):
        chat, turn = _start_turn(server_api)
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))
        started = time.monotonic()
        status, _ = server_api("POST", f"/v1/agent-chats/{chat}/turns/{turn}/cancel")
        assert status in (200, 202, 204)
        path, seconds = _await_stop(turn, since, timeout=10, started=started)
        if path == "notify":
            return turn, since, seconds
    raise AssertionError(f"{attempts}번 모두 알림보다 주기 확인이 먼저 끊었습니다")


def test_사용자가_중지하면_server_알림으로_ai_가_바로_끊는다(
    seeded: None, stalled_model: None, server_api: Callable[..., tuple[int, Any]]
) -> None:
    turn, since, seconds = _cancel_by_user(server_api)

    # 중지 요청부터 ai 가 끊었다는 로그를 본 때까지입니다. 주기 확인 간격(3초)보다 훨씬 짧아야 합니다.
    assert seconds < 1.5, seconds
    value = _exec("valkey", "valkey-cli", "GET", f"heymoa:turn:{turn}:cancel").strip()
    assert value.isdigit() and int(value) > 10**12, value
    assert "취소 알림 발행 실패" not in _logs("server", since)
    value = _exec("valkey", "valkey-cli", "GET", f"heymoa:turn:{turn}:cancel").strip()
    assert value.isdigit() and int(value) > 10**12, value
    assert "취소 알림 발행 실패" not in _logs("server", since)


def test_알림_없이_키만_서도_주기_확인이_끊는다(
    seeded: None, stalled_model: None, server_api: Callable[..., tuple[int, Any]]
) -> None:
    """옛 server 처럼 값 `1` 로 키만 세웁니다. 롤링 배포 중 옛 server 와 새 ai 가 섞인 경우입니다."""
    _, turn = _start_turn(server_api)
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))

    _exec("valkey", "valkey-cli", "SET", f"heymoa:turn:{turn}:cancel", "1", "EX", "600")
    path, seconds = _await_stop(turn, since, timeout=10)

    assert path == "sweep" and seconds < PAUSE_SECONDS, (path, seconds)


def test_구독을_끊어도_다시_붙어_다음_중지는_알림으로_끊는다(
    seeded: None, stalled_model: None, server_api: Callable[..., tuple[int, Any]]
) -> None:
    """Valkey 장애 조치처럼 구독 연결이 끊긴 뒤입니다. 끊긴 동안의 알림은 주기 확인이 줍습니다."""
    killed = _exec("valkey", "valkey-cli", "CLIENT", "KILL", "TYPE", "pubsub").strip()
    assert int(killed) >= 1, killed
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        numsub = _exec("valkey", "valkey-cli", "PUBSUB", "NUMSUB", "heymoa:turn-cancel").split()
        if int(numsub[-1]) >= 1:
            break
        time.sleep(0.2)
    else:
        raise AssertionError("ai 가 구독을 다시 붙이지 않았습니다")

    _cancel_by_user(server_api)
    assert "취소 알림 구독이 끊겨 다시 붙습니다" in _logs("ai", "5m")
