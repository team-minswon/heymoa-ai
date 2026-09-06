# Codex 구현 하네스

Claude와 Codex는 `harness/current/`의 같은 스킬·규칙·역할 본문을 사용합니다.
`.agents/skills/`는 복사본이 아니라 상대 심볼릭 링크입니다. Git으로 함께 배포하며,
외부에서 설치한 다른 스킬은 기존처럼 추적하지 않습니다.

## 진입점

- 구현: `$implementing-an-issue` — Claude의 `/implement APP-n`과 같은 스킬입니다.
- 코드 리뷰: `$code-review` — Codex 작성 변경은 Claude CLI로 피어 리뷰합니다.
- 커밋: `$committing`
- PR 마감: `$landing-a-pr`

`moa`의 설계·계획·이슈 마감 스킬은 설치된 공용 플러그인을 사용합니다. 이 디렉터리로
복제하거나 고정된 플러그인 캐시 경로를 적지 않습니다. `AGENTS.md`에서 `CLAUDE.md`와
규칙 색인을 읽도록 안내하며, `.agents/rules`가 자동 로딩된다고 가정하지 않습니다.
스킬의 상대 참조는 심볼릭 링크의 실제 대상인 `harness/current/skills/`에서 해석합니다.

## tester를 부르는 방법

공유 구현 스킬이 tester 단계에 도달했을 때만 별도 에이전트를 사용합니다.
구현 단계는 주 세션이 직접 수행합니다.

1. 주 세션이 `harness/current/agents/tester/AGENT.md`와 구현 스킬의
   `references/tests.md`를 읽습니다.
2. Codex 세션이 제공하는 서브에이전트 도구로 tester를 호출합니다. 이 환경에서는
   `collaboration.spawn_agent`를 사용하며, 별도의 모델 지정 없이 현재 모델을 상속합니다.
3. 작업 경로·이슈·spec/plan 경로·대상 커밋·수정 가능한 테스트 범위를 전달합니다.
   역할 본문을 읽고 실패·경계 테스트와 검증 표를 내도록 지시합니다.
4. tester는 하네스·지침·권한 설정을 수정하거나 유료 eval을 실행하지 않습니다.
   주 세션은 보고만 믿지 않고 실제 diff·커밋·검사 종료 코드를 확인합니다.

역할 파일의 YAML에 있는 Claude 전용 `model: opus`, `tools`, `skills`, `color`는
Codex 설정이 아닙니다. 없는 모델·도구·플러그인 스킬을 있다고 가정하지 않습니다.
필수 기능이나 별도 에이전트 도구가 없으면 그 사실을 알리고 멈춥니다.
주 세션에서 수행한 자체 검사를 독립 tester의 검증으로 보고하지 않습니다.

## 훅과 승인 경계

`.claude/settings.json`의 `PreToolUse` 훅은 Claude 전용입니다. 파일을 연결해도
Codex에 같은 차단 기능이 적용되지는 않습니다. Codex에서는 위 지침과 실제 diff 확인을 따르며,
이를 도구 수준의 강제 차단이라고 설명하지 않습니다. 공용 계측은 `moa-transition`과
설치된 플러그인이 맡습니다.

## 확인

레포 루트에서 아래 명령을 실행합니다. 모델 호출 없이 `codex debug prompt-input`의
실제 스킬 목록과 링크의 Git 추적을 검사하며, 누락·잘못된 링크·CLI 실패는 성공으로 처리하지 않습니다.
원본 프롬프트와 개인 설정은 출력하지 않습니다.
새 링크는 ignore 예외를 추가하고 해당 경로를 `git add -N` 또는 스테이징한 뒤 검사합니다.

```bash
python3 harness/current/scripts/check-codex-harness.py
```

새 세션에서 확인하는 것이 가장 확실합니다. 현재 세션에서 목록이 갱신되지 않으면
Codex를 다시 시작합니다. 공식 기준: [스킬 발견과 심볼릭 링크](https://developers.openai.com/codex/skills),
[AGENTS.md 발견](https://developers.openai.com/codex/guides/agents-md).
