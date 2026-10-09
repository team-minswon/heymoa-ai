"""지시문·기준을 고칠 때마다 거치는 절차의 도구입니다. 결과는 `~/heymoa-experiments/live-agenda/reviews/` 에 남습니다.

    uv run python -m benchmarks.live_agenda.prompt_review check    # 원칙 검사(모델 없음)
    uv run python -m benchmarks.live_agenda.prompt_review review   # Codex gpt-6-sol 독립 리뷰
    uv run python -m benchmarks.live_agenda.prompt_review polish   # Codex gpt-6-sol 한국어 윤문안

리뷰와 윤문안은 제안일 뿐입니다. 받을지는 주 세션이 정의·코드와 대조해 정하고, 안 받은 지적은 이유를 일지에 적습니다.
"""

import re
import subprocess
import sys
import time
from pathlib import Path

PROMPTS = Path(__file__).parent / "prompts"
OUT = Path.home() / "heymoa-experiments/live-agenda/reviews"
_CRITERIA = Path(__file__).parent / "criteria.py"
_TIMEOUT = 1200
_FORBIDDEN = {
    "굵게": re.compile(r"\*\*"),
    "느낌표": re.compile(r"!"),
    "예시 절": re.compile(r"^#+\s*예시", re.M),
    "실험 회의 이름": re.compile(r"\b(ES20|IS10|TS30|Bed0)\d"),
}
_TARGET_WORDS = ("리모컨", "칩", "티타늄", "라텍스", "iPod", "회의 모아", "다른 회의")
"""실험 회의에 나온 고유한 말입니다. 지시문에 나오면 표적 문장일 가능성이 큽니다."""
_SHARED = (
    "안건은 회의에서 이어서 다루는 핵심 주제이고, 한 회의에 몇 개뿐입니다.",
    "요약의 수나 진행 순서가 아니라 무엇을 논의하는지로 구분합니다.",
)
"""기록자·관계 흐름·기준·배치가 같은 뜻으로 재야 하는 정의 문장입니다. 하나라도 빠지면 다른 것을 잽니다."""

_RUBRIC = """\
지시문 원칙(사용자 결정)
- 최소 원리 지침만. 특정 예시나 실험 데이터 사례를 겨냥한 문장, 예시 절 금지. 고칠 때 덧대지 않고 문장을 다시 씀
- 구성: 역할 → 목적(사용자에게 무엇이 보이고 왜) → 정의 → 절차(멈춤 조건 포함) → 출력. 값 이름은 출력 절에만
- 정의는 기록자(tracker)·관계 흐름(assign)·기준(reference)·회의 뒤(batch)가 같은 뜻이어야 함. 기준과 학생이 다른 것을 재면 점수가 무의미
- 금지: 굵게, 느낌표, 상투어, 번역투, 같은 말 반복, 점수 장치(개수 목표·답을 겨냥한 규칙)
- 비즈니스 목표: 안건 = 회의의 핵심 줄기 몇 개. 붙이기가 기본, 단발 이슈·메모는 안건 밖이 정상. 실시간은 헤드라인만, 설명은 회의 뒤. 이탈은 진행자 알림이라 정밀도 우선
"""


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "check"
    {"check": check, "review": review, "polish": polish}[command]()


def check() -> None:
    """모델 없이 셀 수 있는 원칙만 봅니다. 하나라도 걸리면 종료 코드 1 입니다."""
    problems = []
    for path in sorted(PROMPTS.glob("*.md")):
        text = path.read_text("utf-8")
        for name, pattern in _FORBIDDEN.items():
            for m in pattern.finditer(text):
                problems.append(f"{path.name}:{text[: m.start()].count(chr(10)) + 1} {name}")
        problems += [
            f"{path.name} 표적 의심 낱말 「{w}」"
            for w in _TARGET_WORDS
            if re.search(rf"(?<![가-힣]){re.escape(w)}", text)
        ]
        problems += [f"{path.name} 공통 정의 빠짐: {s}" for s in _SHARED if s not in text]
    print("\n".join(problems) or "원칙 검사 통과")
    sys.exit(1 if problems else 0)


def review() -> None:
    _codex(
        "review",
        f"""실시간 회의 안건 지시문 넷을 독립적으로 리뷰해 주세요. 파일은 읽기만 하고 고치지 마세요.
지시문: {PROMPTS}/*.md · 입력 렌더링: {PROMPTS.parent}/tracker.py·assign.py·batch.py·reference.py 의 _render/_ask · 성공 기준: {_CRITERIA}

{_RUBRIC}
봐 주실 것 — 항목마다 P1(치명)/P2(중요)/P3(사소), 파일:줄, 고칠 문장
1. 네 지시문의 정의가 같은 뜻인가, 기준(reference)이 학생과 같은 것을 재는가
2. 모호해서 모델마다 달리 읽힐 문장, 서로 부딪히는 규칙
3. 출력 칸 설명이 실제 스키마·렌더링 입력과 맞는가
4. 점수 장치·표적 문장·불필요한 문장
5. 성공 기준이 비즈니스 목표를 재는가, 한쪽으로 쏠린 답(안 붙이기·다 붙이기)에 상을 주지 않는가
6. 방법론: 구성, 멈춤 조건, 고정부/가변부 분리
마지막 줄: P1 n · P2 n""",
    )


def polish() -> None:
    _codex(
        "polish",
        f"""{PROMPTS}/*.md 의 한국어를 윤문한 전문을 지시문마다 제안해 주세요. 파일은 고치지 마세요.
뜻·구성·값 이름·출력 칸은 바꾸지 않습니다. 고칠 것: 번역투, 명사 나열, 어색한 어미(존댓말 통일), 같은 말 반복,
모델이 다르게 읽을 수 있는 모호한 낱말. 줄이는 것은 좋고 늘리는 것은 뜻이 흐려질 때만.
{_RUBRIC}
지시문마다 「바꾼 곳 → 이유」 목록과 윤문한 전문을 냅니다.""",
    )


def _codex(kind: str, brief: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}.md"
    result = subprocess.run(  # noqa: S603 - 고정된 Codex CLI 를 부릅니다
        [  # noqa: S607
            "codex",
            "exec",
            "-m",
            "gpt-6-sol",
            "-c",
            "model_reasoning_effort=medium",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            brief,
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=_TIMEOUT,
        check=False,
    )
    target.write_text(
        f"exit={result.returncode}\n\n{result.stdout}\n{result.stderr[-2000:]}", "utf-8"
    )
    print(target)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
