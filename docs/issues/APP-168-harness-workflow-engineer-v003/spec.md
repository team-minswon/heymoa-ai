# APP-168 하네스 자기수정 직군과 v003 승격 — spec

## 무엇을 / 왜

하네스(rules·skills·agents·hooks·드라이버)를 고치는 일에 전담 직군도, 완료를 기계로
가르는 절차도 없다. 지금은 아무 워커나 프롬프트로 "하네스 고치지 마" 지시를 받을 뿐이고,
성공 기준 통과 여부도 세션의 자기평가에 맡겨져 있다. 이 이슈는 네 가지를 넣고 하네스를
v003으로 자른다.

1. `harness-workflow-engineer` — 하네스 변경 전담 직군. 자기 승인 금지, PR은 사람 게이트
2. `completion-gate` — 이슈 성공 기준을 결정론 명령으로 판정 (ralph 차용)
3. `decomposing-issues` — 큰 이슈를 blocking edge가 있는 티켓들로 분해 (mattpocock 차용)
4. `diagnosing-bugs` — 재현→최소화→가설→계측→수정 고정 절차 (mattpocock 차용)

편집 화이트리스트 hook은 **이미 v002에 구현·연결돼 있다** — `block-harness-edits.sh` +
`.claude/settings.json`의 `PreToolUse(Write|Edit)`. 새로 만들지 않고 v003으로 복사만 한다.
이미 있음을 대조로 확인했다(hook은 cwd가 `*/harness-loop/*`인 워커만 막고, 자기 자신을
고치는 PR은 통과시킨다).

## v003 구성

```mermaid
flowchart TD
    subgraph V003["harness/v003-2026-07-25/"]
        R["rules 5<br/>(v002 그대로)"]
        S["skills 8<br/>(기존 5 + 신규 3)"]
        A["agents 8<br/>(기존 7 + harness-workflow-engineer)"]
        H["hooks 1<br/>(block-harness-edits, 복사만)"]
    end
    subgraph LINK[".claude / .codex 심링크"]
        LR[".claude/rules"] --> R
        LS[".claude/skills"] --> S
        LA[".claude/agents"] --> A
        LC[".codex/skills"] --> S
    end
    SET["settings.json<br/>hook 경로"] --> H
    V002["harness/v002-2026-07-23/<br/>그대로 둔다"]
```

신규는 파일 4개(agent 1 + skill 3)뿐이다. 나머지는 v002에서 복사하고 README만 다시 쓴다.

## 하네스 편집이 흐르는 길

```mermaid
sequenceDiagram
    participant W as 워커 세션
    participant HWE as harness-workflow-engineer
    participant Hook as block-harness-edits
    participant PR as PR
    participant Human as 사람

    W->>HWE: 하네스 변경 작업 위임
    Note over HWE: skill-creator·claude-md-management<br/>·claude-code-setup 플러그인 사용
    HWE->>Hook: Write/Edit로 harness/ 편집 시도
    Hook-->>HWE: 워커 worktree면 차단 (exit 2)
    Note over HWE: 우회는 Bash 기록(plan 참조)
    HWE->>PR: 변경을 PR로 올림
    PR->>Human: land가 pr_touches_harness로<br/>무인 병합에서 제외
    Human->>PR: 사람이 승인해야 병합
```

reviewer가 자기 채점을 못 하듯, harness-workflow-engineer도 자기 하네스 PR을 무인 병합할
수 없다. 기계 강제는 두 겹이다 — 편집 시점의 hook(`block-harness-edits.sh`)과 병합 시점의
`land.py` `pr_touches_harness` 게이트. 프롬프트 금지가 아니다.

## 결정과 근거

| 결정 | 근거 | 되돌리려면 |
|---|---|---|
| harness-workflow-engineer를 로스터에 추가 | 하네스 편집은 별도 도메인(전용 플러그인, 사람 병합 게이트)이라 기존 7종 중 어디에도 안 맞는다. 로스터 ADR '늘리는 순서' 3번(사람 판단이 필요한 결함)에 해당하고, 이 이슈 자체가 사람이 만든 승인 PR 근거다 | 호출 빈도 0이 지속되고 하네스 PR 품질에 기여가 없으면 사람 승인 PR로 퇴출(로스터 ADR) |
| diagnosing-bugs는 systematic-debugging을 **링크**, 덮어쓰지 않음 | 같은 이름 덮어쓰기는 도메인이 안 맞을 때만 한다(roadmap). 절차 자체는 겹치고, 이 레포 고유는 재현 팁뿐이다 | superpowers 절차가 이 레포와 크게 어긋나면 그때 같은 이름으로 덮어씀 |
| completion-gate는 land의 리뷰 게이트와 **별개** | land는 codex 리뷰 P1·P2 통과를 보고, completion-gate는 이슈 성공 기준을 본다. 둘은 다른 것을 판정한다 | 성공 기준 판정을 드라이버로 옮기게 되면 skill을 코드로 승격 |
| v002는 그대로 둠 | 마일스톤마다 버전을 자른다(archive 지식구조). 사본이 아니라 스냅샷 | — |

## 성공 기준과 판정 (completion-gate가 쓸 표)

| 성공 기준 | 판정 명령 | 기대 | 기계 가능? |
|---|---|---|---|
| 하네스 PR이 사람 승인 없이 병합 안 됨 | `uv run pytest tests/harness_loop/test_land.py -k harness` | pass | 예 |
| 이 직군이 붙었나 (PR 본문 기록) | PR 본문에 `harness-workflow-engineer` 문자열 확인 | 있음 | 아니오 — 사람 몫 (기록 확인) |
| 이슈 성공 기준이 기계 판정됨 | `test -f .claude/skills/completion-gate/SKILL.md` 및 판정 표 존재 | 존재 | 예 |
| 워커 편집을 hook이 막음 | `*/harness-loop/*` cwd에서 hook에 harness 경로 payload를 넣어 실행 → exit 2 | exit 2 | 예 |
| 심링크가 v003을 가리킴 | `readlink .claude/{rules,skills,agents}` · `.codex/skills` | 전부 `v003-2026-07-25` | 예 |
| 세션이 정상 로드됨 | `claude --debug` 로드 로그에 rule·skill·agent 오류 없음 | 오류 없음 | 부분 — 로그는 기계, "정상"은 사람 확인 |

기계로 못 가리는 두 기준("직군이 붙었나", "세션 정상")은 completion-gate가 '불가'로 명시하고
사람 몫으로 넘긴다. 이것이 이 skill의 핵심 규율이다 — 판정 못 하는 것을 판정한 척하지 않는다.

## 일부러 안 하는 것

- **hook 신규 작성** — 이미 v002에 있다. 복사만 한다
- **test_land.py 수정** — `pr_touches_harness`는 `harness/` prefix라 버전 무관. 예시 경로 하나가
  v002를 가리키지만 테스트 판정에 안 쓰인다. 대조로 확인했고 안 고친다
- **decomposing-issues에 이슈 생성 절차 복제** — 생성·연결은 `creating-issues` skill이 갖는다.
  분해는 무엇을 어떤 blocking 순서로 쪼갤지만 정하고 생성은 링크로 위임한다
- **completion-gate를 드라이버 코드로** — 지금은 skill(세션이 연다)로 둔다. 코드 승격은 성공
  기준 판정이 반복 패턴으로 굳은 뒤에

## 확신이 덜한 자리

- "세션 정상 로드"를 기계로 어디까지 확인할 수 있는지. `claude --debug` 로그가 rule/agent
  로드 실패를 어떤 형식으로 뱉는지는 실측이 필요하다. plan에서 검증 단계로 남긴다
- harness-workflow-engineer의 tools에 Write/Edit를 넣더라도 워커 worktree에서는 hook이 막는다.
  그래서 실제 편집은 Bash 경유가 된다 — 이 우회를 어떻게 정당하게 기록할지는 plan의 전역 제약에 둔다
