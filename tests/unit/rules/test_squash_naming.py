"""squash 커밋이 `dev`에서 읽히는가.

**`dev`에 남는 커밋은 PR 하나당 squash 하나뿐입니다.** GitHub이 채워주는 대로 두면
제목은 type을 잃고 본문은 커밋 메시지를 전부 이어 붙인 것이 됩니다. 커밋이 서른을
넘으면 `git log`에서 읽을 수가 없습니다.

형식의 원본은 `working-an-issue` skill의 "명사형 제목" 표입니다.
"""

import pytest
from scripts.harness_loop.land import squash_body, squash_subject


@pytest.mark.parametrize(
    ("branch", "expected"),
    [
        ("refactor/app-298/layer-restructure", "refactor"),
        ("feat/app-76/agent-chat-loop", "feat"),
        ("fix/app-170/sse-keepalive", "fix"),
    ],
)
def test_type은_브랜치_앞머리에서_온다(branch: str, expected: str) -> None:
    assert squash_subject("[APP-1] 제목", branch, 80).startswith(f"{expected}: ")


def test_type이_없는_브랜치는_chore다() -> None:
    """형식을 못 지킨 브랜치가 type 없는 커밋을 만드는 것보다 낫습니다."""
    assert squash_subject("[APP-1] 제목", "app-298-layer", 80).startswith("chore: ")


def test_제목에_PR_번호가_붙는다() -> None:
    """`(#80)`이 없으면 커밋에서 PR로 돌아갈 길이 없습니다."""
    assert squash_subject("[APP-298] 제목", "refactor/app-298/x", 80).endswith(" (#80)")


def test_본문은_사람이_읽는_첫_문단이다() -> None:
    """`Closes APP-N`은 규약상 항상 맨 앞이라, 그냥 첫 문단을 집으면 그것만 남습니다."""
    body = "Closes APP-298\n\n무엇이 왜 달라졌습니다.\n\n## 표\n| a |\n"

    assert "무엇이 왜 달라졌습니다." in squash_body("https://x/80", body)


def test_본문에_제목_줄이_안_섞인다() -> None:
    """`##`로 시작하는 문단을 첫 문단으로 잡으면 커밋 본문이 표 조각으로 시작합니다."""
    assert "##" not in squash_body("https://x/80", "## 무게가 어디로 갔나\n\n본론입니다.\n")


def test_본문_끝에_PR_링크가_남는다() -> None:
    assert squash_body("https://x/80", "본론입니다.\n").endswith("https://x/80")
