# harness v2 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development
> 또는 superpowers:executing-plans로 태스크 단위로 구현합니다. 스텝은 `- [ ]`로 추적합니다.

**Goal:** commit 전 다차원 리뷰 skill과 merge 전 애니메이션 아티팩트 skill을 harness v002로 얹고, 심링크로 승격합니다.

**Architecture:** v001을 v002 폴더로 복사한 뒤 skill 2개를 추가하고 `working-an-issue`에 두 스텝을 끼웁니다. 두 skill은 선제적이라 시험으로 표시하고, dogfood 1건 + 관측 가능한 되돌림 조건을 ADR에 못박습니다. 자체 코드 없이 기존 툴(Agent·Artifact·artifact-design)을 재사용합니다.

**Tech Stack:** 마크다운 skill/rule 파일, 심링크, Agent 툴, Artifact 툴, `artifact-design` skill.

## Global Constraints

- 식별자(파일명·브랜치명)는 영어, 문서 본문은 한국어. **skill/rule 본문은 존댓말, spec/ADR은 평어** (레포 관례)
- 제목(커밋·PR)은 명사형으로 끝냅니다. 커밋 메시지에 Linear 키 안 넣습니다
- v001(`harness/v001-2026-07-22/`)은 **손대지 않습니다**. 전부 v002에서 합니다
- 새 skill 둘은 **자체 코드 없음** — 쳐낼 때 SKILL.md + 심링크만 지우면 끝입니다
- 커밋은 `committing` skill을 따릅니다 — 되돌릴 수 있는 단위 하나가 커밋 하나
- **저작 계획이라 프로즈 전문을 여기 복붙하지 않습니다.** 각 태스크는 frontmatter(verbatim)·필수 섹션·핵심 내용·검증을 줍니다. 프로즈는 구현이 spec을 근거로 씁니다

---

## 파일 구조

```
harness/v002-2026-07-23/
  README.md                                  # 신규 버전 헤더 + skill 표(상태·폐기조건 열)
  rules/*.md                                 # v001에서 복사 (5개, 무변경)
  skills/committing/SKILL.md                 # v001에서 복사 (무변경)
  skills/working-an-issue/SKILL.md           # 복사 + description 수정 + 스텝 2개 삽입
  skills/working-an-issue/codex-review-protocol.md   # "언제 그만 기다리나" 분리 (길이 상쇄)
  skills/reviewing-before-commit/SKILL.md    # 신규·시험
  skills/explaining-with-artifact/SKILL.md   # 신규·시험
docs/decisions/2026-07-23-experimental-review-artifact-skills.md   # 신규 ADR
.claude/skills → ../harness/v002-2026-07-23/skills                 # relink (마지막)
.claude/rules  → ../harness/v002-2026-07-23/rules                  # relink (마지막)
```

## 태스크 순서

```mermaid
flowchart LR
    T1[T1 v002 복사<br/>+README] --> T2[T2 리뷰 skill]
    T1 --> T3[T3 아티팩트 skill]
    T2 --> T4[T4 working-an-issue<br/>수정]
    T3 --> T4
    T4 --> T5[T5 ADR]
    T5 --> T6[T6 dogfood<br/>리뷰 실행·기록]
    T6 --> T7[T7 심링크 승격<br/>+검증]
```

심링크 승격(T7)이 **마지막**입니다 — 빌드 중엔 v001이 활성으로 남아 안전합니다.

---

### Task 1: v002 폴더 복사 + README 갱신

**Files:**
- Create: `harness/v002-2026-07-23/` (v001 전체 복사)
- Modify: `harness/v002-2026-07-23/README.md`

- [ ] **Step 1: v001을 v002로 복사**

```bash
cp -R harness/v001-2026-07-22 harness/v002-2026-07-23
```

- [ ] **Step 2: README 헤더를 v002로, skill 표에 `상태`·`폐기 조건` 열 추가**

`# harness v002 — 2026-07-23`로 바꾸고, 스캐폴드 문구를 실제 상태로 갱신합니다.
skill 표를 이 모양으로:

| skill | 언제 | 상태 | 폐기 조건 |
|---|---|---|---|
| `working-an-issue` | 이슈 시작 | 안정 | — |
| `committing` | 커밋 자를 때 | 안정 | — |
| `reviewing-before-commit` | 커밋 직전 | **시험** | 3이슈 연속 Critical/High 0건 or codex 선점 실패 |
| `explaining-with-artifact` | merge 전(런타임 변경 시) | **시험** | 5 PR간 아무도 참조 안 함 |

"언제 v002가 되나" 문단은 이번이 그 사례이므로 다음 후보로 갱신. 심링크 예시 경로를 v002로.

- [ ] **Step 3: 검증** — `ls harness/v002-2026-07-23/{rules,skills}` 가 v001과 같은 목록. README에 `상태` 열 존재
- [ ] **Step 4: 커밋** — `docs(harness): v002 폴더 골격과 시험 skill 표시 README 추가`

---

### Task 2: reviewing-before-commit skill (시험)

**Files:**
- Create: `harness/v002-2026-07-23/skills/reviewing-before-commit/SKILL.md`

**Interfaces:**
- Produces: `working-an-issue`가 "① 리뷰" 스텝에서 이 skill을 이름으로 참조합니다

- [ ] **Step 1: SKILL.md 작성**

Frontmatter (verbatim, description은 트리거만 — 워크플로 요약 금지):
```yaml
---
name: reviewing-before-commit
description: Use when about to git commit in this repo, before staging — to catch layer, security, convention, and correctness problems locally before codex sees them at PR time
---
```

필수 섹션:
- **Overview** — 커밋 직전 로컬 다차원 리뷰. codex(PR·원격)보다 앞에 선다는 한 줄 원칙
- **적응형 dispatch** (비자명한 결정 → 작은 flowchart): diff 작거나 차원이 서로 참조 → 직렬 1 agent가 5차원 순회 / 큰 diff + 독립 차원 → Agent 5개 병렬. 판단 기준을 명시
- **5차원** (표): `clean-arch`(레이어 방향·`uv run lint-imports`) · `clean-code` · `security`(toolCredentials가 state/configurable/로그로 새는지·마스킹) · `repo-conventions`(AGENTS.md+CLAUDE.md — 존댓말·명사형 제목·계약 원본은 `../docs` origin/main) · `correctness`. 각 차원이 무엇을 보는지 한 줄
- **심각도와 게이트** — Critical/High/Medium/Low 정의. **Critical/High는 커밋 전 수정 필수**(못 고치면 사유 기록), Medium/Low는 기록. 게이트는 지시 수준(git을 막지 않음)
- **codex와 겹치지 않기** — 관심사 분리: 이건 로컬·커밋 전, codex는 원격·PR. 중복 지적을 내면 폐기 신호(ADR 링크)
- **시험 skill 배너** (상단): ⚠ 시험 skill. 폐기 조건 한 줄 + ADR 링크
- **Red Flags** 표

- [ ] **Step 2: 검증** — description에 워크플로 동사 나열 없음(트리거만). `wc -w` < 500. Agent 툴로 5차원 dispatch가 지시대로 읽히는지 자기 점검
- [ ] **Step 3: 커밋** — `feat(harness): 커밋 전 다차원 리뷰 reviewing-before-commit skill 추가`

---

### Task 3: explaining-with-artifact skill (시험)

**Files:**
- Create: `harness/v002-2026-07-23/skills/explaining-with-artifact/SKILL.md`

**Interfaces:**
- Produces: `working-an-issue`가 "② 아티팩트" 스텝에서 이 skill을 이름으로 참조합니다

- [ ] **Step 1: SKILL.md 작성**

Frontmatter (verbatim):
```yaml
---
name: explaining-with-artifact
description: Use when a PR changes runtime behavior (request sequence, LangGraph state transitions, failure fallback) and is about to merge, to give reviewers a shareable animated view
---
```

필수 섹션:
- **Overview** — 런타임이 바뀐 PR에서 팀원이 볼 애니메이션 아티팩트를 만들어 PR에 링크. 한 줄 원칙
- **언제 발동/스킵** (비자명 → 작은 flowchart): 런타임 동작(시퀀스·LangGraph 상태 전이·장애 fallback)이 바뀌었나요? 아니면 **스킵하고 그렇게 말합니다**(문서·하네스 PR)
- **만드는 법** — `artifact-design` skill을 먼저 엽니다(REQUIRED SUB-SKILL, `@` 링크 금지·이름으로). 커스텀 애니메이션 SVG/JS로 런타임을 보입니다. Artifact 툴로 publish(기본 비공개). 공유 URL을 PR 본문에
- **무엇을 애니메이션하나** (표): 시퀀스→요청 흐름 / 상태 전이→노드별 state 변화 / fallback→장애 경로. 정적 mermaid로 충분하면 아티팩트 안 만듭니다(YAGNI)
- **시험 skill 배너** + 폐기 조건 + ADR 링크
- **Red Flags** 표 (예: 안 바뀐 PR에 아티팩트 강제 / 남의 조직 사칭 페이지 publish 금지)

- [ ] **Step 2: 검증** — `wc -w` < 500. `artifact-design`를 `@`로 강제로드하지 않고 이름으로 참조. 스킵 경로가 명시됨
- [ ] **Step 3: 커밋** — `feat(harness): 런타임 변경 설명용 explaining-with-artifact skill 추가`

---

### Task 4: working-an-issue 수정 — description·스텝·분리

**Files:**
- Modify: `harness/v002-2026-07-23/skills/working-an-issue/SKILL.md`
- Create: `harness/v002-2026-07-23/skills/working-an-issue/codex-review-protocol.md`

**Interfaces:**
- Consumes: `reviewing-before-commit`, `explaining-with-artifact` (이름으로 참조)

- [ ] **Step 1: description을 트리거만으로 재작성** (평가 발견 ①)

```yaml
description: Use when starting work on a Linear issue in this repo (label heymoa-ai, status Todo)
```
워크플로 요약("picking… cutting… deciding… running… landing") 제거.

- [ ] **Step 2: "5. 내립니다" 흐름에 스텝 2개 삽입**

`구현 → ① reviewing-before-commit(Critical/High 수정) → commit → PR → ② explaining-with-artifact(런타임 바뀌면) → codex → merge`.
두 skill을 이름으로 링크. spec의 흐름 mermaid를 재사용.

- [ ] **Step 3: "언제 그만 기다리나" 섹션을 `codex-review-protocol.md`로 분리** (평가 발견 ④, 길이 상쇄)

해당 섹션(codex 재리뷰 대기·👍 반응·15분 상한·mermaid)을 새 파일로 옮기고, 본문엔 한 줄 요약 + 이름 참조만 남깁니다. *분리가 오히려 복잡하면 본문 유지하고 이 스텝 스킵 — 그 판단을 커밋 메시지에 기록.*

- [ ] **Step 4: 검증** — `wc -w SKILL.md`가 수정 전(1271)보다 작거나 비슷. description에 워크플로 동사 없음. 두 skill 이름이 흐름에 등장. `grep -c '언제 그만 기다리나' SKILL.md` 로 중복 없음 확인
- [ ] **Step 5: 커밋** — `docs(harness): working-an-issue에 리뷰·아티팩트 스텝 삽입과 description 정정`

---

### Task 5: ADR — 선제 skill 도입과 되돌림 조건

**Files:**
- Create: `docs/decisions/2026-07-23-experimental-review-artifact-skills.md`

- [ ] **Step 1: ADR 작성** (평어)

Frontmatter: `scope: harness`, `status: active`. 본문:
- **결정**: reviewing-before-commit·explaining-with-artifact를 시험 skill로 도입
- **근거**: v001에 리뷰·설명 단계 공백. 단 선제적이라 하네스 철학·writing-skills Iron Law와 충돌
- **되돌리는 조건** (관측 신호, verbatim): reviewing-before-commit = 3이슈 연속 Critical/High 0건 OR codex가 잡은 걸 사전에 못 잡음 → 삭제. explaining-with-artifact = 5 PR간 아무도 참조·언급 안 함 → 삭제
- **재검토일**: 2026-08-23. 그날 `active` 승격 또는 `reverted`
- 되돌리면 SKILL.md 2개 + 심링크만 지웁니다(자체 코드 없음)

- [ ] **Step 2: 검증** — `ls docs/decisions/`에 파일 존재. frontmatter에 `scope`·`status`. "되돌리는 조건"에 관측 신호 + 날짜
- [ ] **Step 3: 커밋** — `docs(adr): 선제 리뷰·아티팩트 skill 도입과 되돌림 조건 기록`

---

### Task 6: dogfood — 리뷰 skill을 APP-135 자신에게 실행

**Files:**
- Create: `docs/issues/APP-135-harness-v2/dogfood.md` (결과 기록)

- [ ] **Step 1: `reviewing-before-commit` skill의 지시대로 지금까지의 diff를 리뷰**

```bash
git diff dev...HEAD --stat
```
skill을 열고, 이 diff(주로 마크다운)에 5차원을 적용. 적응형 판단상 diff가 문서 위주라 직렬 순회가 맞을 것입니다.

- [ ] **Step 2: 결과를 `dogfood.md`에 심각도별로 기록**

- 리뷰가 낸 것(심각도별). Critical/High 있으면 이 PR에서 수정
- **판정**: 실지적을 냈나요(GREEN 근거) vs codex 중복·잡음(RED, 조정 필요). skill 자체를 고쳤으면 무엇을 왜
- 이게 ADR 되돌림 조건의 첫 데이터포인트

- [ ] **Step 3: 검증** — `dogfood.md`에 심각도별 결과 + GREEN/RED 판정 존재. Critical/High가 있었다면 해결됐거나 사유 기록
- [ ] **Step 4: 커밋** — `docs(app-135): reviewing-before-commit dogfood 결과 기록` (리뷰가 코드 수정을 유발했으면 별도 커밋으로 분리)

---

### Task 7: 심링크 승격 + 검증

**Files:**
- Modify: `.claude/skills`, `.claude/rules` (심링크 재연결)

- [ ] **Step 1: 심링크를 v002로 재연결**

```bash
ln -sfn ../harness/v002-2026-07-23/rules  .claude/rules
ln -sfn ../harness/v002-2026-07-23/skills .claude/skills
```

- [ ] **Step 2: 심링크가 v002를 가리키고 새 skill이 보이는지 검증**

```bash
ls -l .claude/skills .claude/rules                       # → v002 가리킴
ls -L .claude/skills                                     # → 새 skill 2개 포함, 목록 4개
readlink .claude/rules | grep v002 && readlink .claude/skills | grep v002
```
새 skill이 실제 로드되는지 `claude --debug`로 skill 목록에 뜨는지 확인(가능하면).

- [ ] **Step 3: v001 무변경 확인** — `git status`에 `harness/v001-2026-07-22/` 변경 없음

- [ ] **Step 4: 커밋** — `chore(harness): 심링크를 v002로 승격`

---

## Self-Review

**Spec coverage:**
- v002 폴더+README 시험표시 → T1 ✅
- reviewing-before-commit(적응형·5차원·심각도) → T2 ✅
- explaining-with-artifact(런타임 조건·artifact-design·publish) → T3 ✅
- working-an-issue 스텝 삽입 → T4 ✅
- 평가 ① description 수정 → T4 ✅ / ④ 분리 → T4 ✅ / ③ 후속 이슈 → 범위 밖(spec 명시)
- 관리되는 실험 1 dogfood → T6 ✅ / 2·3 ADR 조건·마감일 → T5 ✅ / 4 얇게 → Global Constraints ✅
- ADR → T5 ✅
- 심링크 승격 → T7 ✅
- 성공 기준 5개 → T1·T2·T3·T5·T6·T7에 분산 ✅

**Placeholder scan:** 프로즈 전문은 의도적으로 spec 근거로 위임(계획 헤더에 명시). frontmatter·검증·커밋은 구체값. TBD 없음.

**Type consistency:** skill 이름(`reviewing-before-commit`·`explaining-with-artifact`)이 T2·T3 생성과 T4 참조에서 일치. 심링크 경로 v002 일치.

**갭:** ③(rule 다이어트)은 spec이 후속 이슈로 뺐으므로 이 계획에 태스크 없음 — 의도된 것.
