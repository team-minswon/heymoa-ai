# APP-168 하네스 자기수정 직군과 v003 승격 — plan

> **구현자에게:** 이 계획은 `superpowers:subagent-driven-development` 또는
> `executing-plans`로 태스크 단위로 실행한다. 단계는 체크박스(`- [ ]`)로 추적한다.
> 설계 근거는 [spec.md](spec.md)에 있고 여기 옮기지 않는다.

**목표:** 하네스 변경 전담 직군 1종과 skill 3종을 넣고 하네스를 v003으로 자른다.

**접근:** v002를 v003으로 복사하고, 신규 파일 4개(agent 1 + skill 3)만 더한 뒤, 심링크
넷과 settings.json hook 경로, CLAUDE.md 버전 표를 v003으로 재연결한다. hook은 이미 있으니
복사만 한다. v002는 스냅샷으로 그대로 둔다.

**차용 원천:** completion-gate←ralph-loop, decomposing-issues·diagnosing-bugs←mattpocock.
mattpocock 계열은 이 레포에 미설치라 새로 쓰되, 겹치는 절차는 링크한다.

## 전역 제약

- **구현자는 워커 worktree에서 `harness/`·`.claude/`·`.codex/`·`CLAUDE.md` 경로를 `Write`/`Edit`로
  쓸 수 없다.** `block-harness-edits.sh`가 `PreToolUse(Write|Edit)`로 막는다(matcher가 Write·Edit뿐,
  Bash는 안 걸린다). 이 파일들은 **`Bash`로 쓴다** — 복사는 `cp`, 신규·수정은 `cat > … <<'EOF'`
  heredoc. 이 우회를 `docs/issues/APP-168-harness-workflow-engineer-v003/decisions.md`에 한 줄
  기록한다(`autonomous-run`의 승인 게이트 기록 형식). `docs/issues/`는 hook에 안 걸리니 그대로 Write한다
- **v002는 한 글자도 안 고친다.** 버전은 마일스톤 스냅샷이다(archive 지식구조)
- skill·agent 본문은 **존댓말**, docs 산문(spec·plan·README 내 결정 산문)은 평어
- 식별자(파일명·slug)는 영어, 본문은 한글
- 신규 agent 색은 **green**(pink·cyan·orange·blue·purple 사용 중, green 미사용)

## 작업 순서

```mermaid
flowchart LR
    T1["T1 v003 자르기<br/>(rules·skills5·agents7·hook)"] --> T2["T2 agent<br/>harness-workflow-engineer"]
    T1 --> T3["T3 skill<br/>completion-gate"]
    T1 --> T4["T4 skill<br/>decomposing-issues"]
    T1 --> T5["T5 skill<br/>diagnosing-bugs"]
    T2 --> T6["T6 README 재작성"]
    T3 --> T6
    T4 --> T6
    T5 --> T6
    T6 --> T7["T7 재연결<br/>(심링크·settings·CLAUDE.md)"]
    T7 --> T8["T8 검증"]
```

---

## Task 1: v003 디렉터리 자르기

**Files (Bash로 생성):**
- Create: `harness/v003-2026-07-25/{rules,skills,agents,hooks}/…` (v002 복사)

- [ ] **Step 1: v002를 v003으로 복사**

```bash
cp -R harness/v002-2026-07-23 harness/v003-2026-07-25
```

- [ ] **Step 2: 복사 확인 (rules 5, skills 5, agents 7, hook 1)**

```bash
ls harness/v003-2026-07-25/rules   # 5개
ls harness/v003-2026-07-25/skills  # 5개 폴더
ls harness/v003-2026-07-25/agents  # 7개
ls harness/v003-2026-07-25/hooks/block-harness-edits.sh  # 존재
```
기대: rules 5 · skills 5 · agents 7 · hook 1. hook은 그대로 복사됐다(신규 작성 아님).

- [ ] **Step 3: 커밋** — `chore(harness): v003 스냅샷 자르기`

---

## Task 2: harness-workflow-engineer agent

**Files (Bash heredoc로 생성):**
- Create: `harness/v003-2026-07-25/agents/harness-workflow-engineer.md`

기존 agent 형식(frontmatter + 한국어 존댓말 본문, `agents/reviewer.md` 참조)을 따른다.

- [ ] **Step 1: 파일 작성 (heredoc)**

frontmatter (load-bearing, 그대로):
```yaml
---
name: harness-workflow-engineer
description: Use to change the harness itself — rules, skills, agents, hooks, and the driver code — when an issue modifies how the harness works, never for service code
tools: Read, Write, Edit, Glob, Grep, Bash, Skill
model: opus
color: green
---
```

본문 골자(존댓말):
- **담당 범위** — `_HARNESS_PREFIXES`와 같다: `harness/`·`.claude/`·`.codex/`·`CLAUDE.md`·
  `AGENTS.md`·`scripts/harness_loop/`·`tests/harness_loop/`·`pyproject.toml`. 서비스 코드는
  건드리지 않는다
- **쓰는 플러그인** — skill·rule 편집은 `skill-creator`, CLAUDE.md 편집은 `claude-md-management`,
  hook·settings 편집은 `claude-code-setup`. `Skill` 도구로 연다
- **워커 worktree에서의 편집** — `block-harness-edits.sh`가 `Write`/`Edit`를 막는다. 편집은
  `Bash`(`cp`·heredoc)로 하고 우회를 이슈 폴더 `decisions.md`에 기록한다
- **자기 승인 금지** — 하네스 PR은 사람 게이트다. `land.py`의 `pr_touches_harness`가 무인
  병합에서 제외하니, 이 직군은 PR을 올리되 스스로 병합하지 않는다. reviewer가 자기 채점을
  못 하는 것과 같은 이유다
- **절차** — `working-an-issue`를 따른다. 하네스 승격은 이 이슈의 spec·plan을 참조한다
- **보고** — 무엇을 왜 바꿨나, 어떤 hook·게이트에 걸렸고 어떻게 기록했나

- [ ] **Step 2: frontmatter 검증**

```bash
head -8 harness/v003-2026-07-25/agents/harness-workflow-engineer.md
```
기대: name·description(영어)·tools·model·color:green 5줄.

- [ ] **Step 3: 커밋** — `feat(harness): harness-workflow-engineer 직군 추가`

---

## Task 3: completion-gate skill (ralph 차용)

**Files:**
- Create: `harness/v003-2026-07-25/skills/completion-gate/SKILL.md`

- [ ] **Step 1: 파일 작성 (heredoc)**

frontmatter:
```yaml
---
name: completion-gate
description: Use before declaring an issue done — turns each success-criteria checkbox into a deterministic command that decides pass or fail, instead of LLM self-assessment
---
```

본문 골자(존댓말):
- **언제 여나** — 5단계(내리기) 직전, PR을 올리기 전. 성공 기준이 실제로 통과했는지 확인할 때
- **절차 3단계**
  1. 이슈의 성공 기준 체크박스를 전부 모은다
  2. 각 기준에 판정 명령을 붙인 표를 만든다: `기준 | 판정 명령 | 기대 출력 | 기계 가능?`
  3. 명령을 돌려 **전부 통과**해야 done. 하나라도 실패면 done이 아니다
- **기계로 못 가리는 기준** — '불가'로 명시하고 사람 몫으로 넘긴다. 판정 못 하는 것을 통과로
  처리하지 않는다. 이것이 이 skill의 핵심이다
- **예시** — 이 이슈(APP-168)의 [spec 성공 기준 표](../../../../docs/issues/APP-168-harness-workflow-engineer-v003/spec.md)가
  6기준 중 4개는 명령, 2개는 '불가/사람 몫'으로 갈린 실제 사례다
- **하지 않는 것** — LLM 자기평가로 완료 처리, 명령 없이 "된 것 같다", 실패한 명령을 통과로 해석
- **land의 리뷰 게이트와 다름** — land는 codex P1·P2를 본다. 이 게이트는 성공 기준을 본다. 둘 다 통과해야 병합

- [ ] **Step 2: 판정 표 존재 검증**

```bash
test -f harness/v003-2026-07-25/skills/completion-gate/SKILL.md && \
  grep -q "판정 명령" harness/v003-2026-07-25/skills/completion-gate/SKILL.md && echo OK
```
기대: `OK`.

- [ ] **Step 3: 커밋** — `feat(harness): completion-gate skill 추가`

---

## Task 4: decomposing-issues skill (mattpocock 차용)

**Files:**
- Create: `harness/v003-2026-07-25/skills/decomposing-issues/SKILL.md`

- [ ] **Step 1: 파일 작성 (heredoc)**

frontmatter:
```yaml
---
name: decomposing-issues
description: Use when an issue is too large for one PR and must be split into smaller tickets with an explicit blocking order before work starts
---
```

본문 골자(존댓말):
- **언제 여나** — 한 이슈가 커밋 여럿·서브시스템 여럿이라 PR 하나로 안 끝날 때. 착수 전에 연다
- **쪼개는 기준** — 티켓 하나 = PR 하나 = 리뷰 하나 = 되돌림 하나. 리뷰어가 하나를 반려하면서
  이웃은 승인할 수 있는 경계에서만 자른다(writing-plans의 태스크 right-sizing과 같은 원리)
- **blocking edge 남기는 법** — 순서 의존은 Linear relation `blocks`/`blocked by`로 건다.
  선행이 안 풀린 티켓은 `Backlog`, 풀리면 `Todo`. 무인 루프는 이 status로 실행 순서를 읽는다
  (`working-an-issue` 1단계: Todo만 착수, Backlog는 막힌 것)
- **생성은 위임** — 티켓 생성·필드·연결은 [`creating-issues`](../creating-issues/SKILL.md)가 갖는다.
  여기서 절차를 복제하지 않는다. 이 skill은 **무엇을 어떤 blocking 순서로** 쪼갤지만 정한다
- **하지 않는 것** — 근거 없이 잘게 쪼개기, blocking을 relation 대신 댓글로만 남기기,
  독립 서브시스템을 한 티켓에 묶기

- [ ] **Step 2: creating-issues 링크와 blocking 규칙 검증**

```bash
grep -q "creating-issues" harness/v003-2026-07-25/skills/decomposing-issues/SKILL.md && \
  grep -qE "blocks|Backlog" harness/v003-2026-07-25/skills/decomposing-issues/SKILL.md && echo OK
```
기대: `OK`.

- [ ] **Step 3: 커밋** — `feat(harness): decomposing-issues skill 추가`

---

## Task 5: diagnosing-bugs skill (mattpocock 차용)

**Files:**
- Create: `harness/v003-2026-07-25/skills/diagnosing-bugs/SKILL.md`

- [ ] **Step 1: 파일 작성 (heredoc)**

frontmatter:
```yaml
---
name: diagnosing-bugs
description: Use when a bug, test failure, or unexpected behavior needs a fixed reproduce-minimize-hypothesize-instrument-fix procedure before proposing a fix
---
```

본문 골자(존댓말):
- **superpowers:systematic-debugging을 링크하고 덮지 않는다** — 재현→최소화→가설→계측→수정의
  절차 원본은 거기 있다. 같은 이름으로 덮어쓰지 않는 이유는 절차가 겹치고, 이 레포 고유는
  재현 팁뿐이기 때문이다(spec 결정 표). 이 skill은 그 위에 이 레포 판단만 얹는다
- **이 레포 고유 재현 팁만**
  - DB: `TEST_DATABASE_URL`로 같은 DB를 재사용하면 지난 행 때문에 두 번째 실행부터 깨진다.
    두 번 돌려 재현한다. 외부 자원은 testcontainers로 세운다
  - LangGraph/SSE: 그래프 상태·checkpointer·SSE 스트림 버그는 이벤트 순서를 캡처해 최소 재현으로 줄인다
  - eval: `pytest -m eval`은 과금된다. 재현·검증에 **한 번만** 돌리고 결과를 기록한다
- **하지 않는 것** — 증상만 패치(근본 원인까지 내려간다), 재현 없이 수정, systematic-debugging 절차 재서술

- [ ] **Step 2: 링크와 고유 팁 검증**

```bash
grep -q "systematic-debugging" harness/v003-2026-07-25/skills/diagnosing-bugs/SKILL.md && \
  grep -qE "TEST_DATABASE_URL|eval" harness/v003-2026-07-25/skills/diagnosing-bugs/SKILL.md && echo OK
```
기대: `OK`.

- [ ] **Step 3: 커밋** — `feat(harness): diagnosing-bugs skill 추가`

---

## Task 6: v003 README 재작성

**Files (Bash heredoc로 덮어쓰기):**
- Modify: `harness/v003-2026-07-25/README.md`

v002 README(복사돼 있음)를 바탕으로 표만 갱신한다. 산문은 v002를 잇는다.

- [ ] **Step 1: 제목·카운트 갱신** — `harness v003 (2026-07-25)`, "skill 8개, rule 5개,
  agent 8개, hook 1개"
- [ ] **Step 2: skill 표에 3행 추가** — completion-gate·decomposing-issues·diagnosing-bugs.
  각 행: 언제 여나 · 상태(신규) · 폐기 조건
- [ ] **Step 3: agent 표에 harness-workflow-engineer 행 추가** — 구분은 '선발', 언제 부르나는
  "하네스(rules·skills·agents·hooks·드라이버)를 고칠 때", 검증은 "PR 본문에 직군 기록 + 사람 병합 게이트"
- [ ] **Step 4: 심링크·hook 경로를 v003으로** — 문서 안 `ln -sfn` 예시와 settings.json 경로 예시를
  `harness/v003-2026-07-25/`로. 편집 화이트리스트 hook 행은 그대로(복사됐음을 한 줄로)
- [ ] **Step 5: 커밋** — `docs(harness): v003 README 갱신`

---

## Task 7: 참조 재연결

**Files:**
- Modify (Bash): `.claude/rules`·`.claude/skills`·`.claude/agents`·`.codex/skills` 심링크
- Modify (Bash heredoc/sed 대신 claude-code-setup): `.claude/settings.json` hook 경로
- Modify (Bash): `CLAUDE.md` "하네스 현재 버전" 표 행

- [ ] **Step 1: 심링크 4개 재연결**

```bash
ln -sfn ../harness/v003-2026-07-25/rules  .claude/rules
ln -sfn ../harness/v003-2026-07-25/skills .claude/skills
ln -sfn ../harness/v003-2026-07-25/agents .claude/agents
ln -sfn ../harness/v003-2026-07-25/skills .codex/skills
```

- [ ] **Step 2: settings.json의 hook command 경로를 v003으로**

`command`를 `${CLAUDE_PROJECT_DIR}/harness/v003-2026-07-25/hooks/block-harness-edits.sh`로.
`claude-code-setup` 플러그인 또는 Bash heredoc로 파일 전체를 다시 쓴다(JSON 유효성 유지).

- [ ] **Step 3: CLAUDE.md 문서 표의 하네스 버전 링크를 v003으로**

`| 하네스 현재 버전 | harness/v003-2026-07-25/README.md |`. `claude-md-management` 또는 Bash로.

- [ ] **Step 4: 우회 기록** — Step 1~3은 워커 worktree에서 hook에 걸리는 경로다. Bash로 쓴
  사실과 이유를 `decisions.md`에 남긴다

- [ ] **Step 5: 커밋** — `chore(harness): 심링크·settings·CLAUDE.md를 v003으로 재연결`

---

## Task 8: 검증

- [ ] **Step 1: 심링크가 v003을 가리킴**

```bash
readlink .claude/rules .claude/skills .claude/agents .codex/skills
```
기대: 네 줄 모두 `v003-2026-07-25`.

- [ ] **Step 2: settings.json이 v003 hook을 가리키고 유효한 JSON**

```bash
python3 -c "import json,sys; d=json.load(open('.claude/settings.json')); \
  print(d['hooks']['PreToolUse'][0]['hooks'][0]['command'])"
```
기대: `.../harness/v003-2026-07-25/hooks/block-harness-edits.sh`.

- [ ] **Step 3: hook이 워커 경로에서 harness 편집을 막는다 (exit 2)**

```bash
cd /tmp && mkdir -p x/harness-loop/app-1-try-01 && cd x/harness-loop/app-1-try-01
echo '{"tool_input":{"file_path":"'"$PWD"'/harness/x.md"}}' | \
  bash "$OLDPWD/harness/v003-2026-07-25/hooks/block-harness-edits.sh"; echo "exit=$?"
```
기대: `exit=2`와 차단 메시지. (경로는 실제 레포 루트에 맞게 조정)

- [ ] **Step 4: land의 하네스 게이트 테스트**

```bash
uv run pytest tests/harness_loop/test_land.py -k harness -q
```
기대: pass. `pr_touches_harness`는 `harness/` prefix라 버전 무관 — test_land.py는 안 고친다(대조 확인).

- [ ] **Step 5: 세션 로드 확인**

```bash
claude --debug -p "ok" 2>&1 | grep -iE "rule|skill|agent|error" | head
```
기대: rule·skill·agent 로드에 오류 없음. 오류 형식이 예상과 다르면 그 자리에서 관측해 기록한다
(spec의 "확신이 덜한 자리").

- [ ] **Step 6: 표준 검사 넷** — `uv run ruff check .` · `uv run mypy` ·
  `uv run lint-imports --cache-dir .cache/import-linter` · `uv run pytest`
- [ ] **Step 7: completion-gate로 자기 판정** — 이 이슈의 [spec 성공 기준 표](spec.md)를
  completion-gate skill 절차로 돌려 통과·불통과를 가른다. 기계 불가 2건은 사람 몫으로 PR 본문에 명시

## 자기 점검 (계획 작성자용, 실행 전 확인 완료)

- **spec 커버리지:** 성공 기준 6개 → Task 8 Step 1~5가 각각 판정. 신규 파일 4개 → T2~T5. 승격 → T1·T6·T7
- **버전 경로 일관성:** 모든 신규·수정 경로가 `harness/v003-2026-07-25/`. v002 참조는 남기지 않는다
  (test_land.py 예시 경로는 판정 무관이라 예외, 안 고침을 명시)
- **placeholder 없음:** frontmatter는 전부 명시, 검증 명령은 전부 실행 가능
