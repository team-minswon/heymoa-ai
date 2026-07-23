# creating-issues skill 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development 또는 superpowers:executing-plans로 task 단위로 구현합니다. 스텝은 체크박스(`- [ ]`)로 추적합니다.

**Goal:** 작업 중 후속·블로커 발견 시 이슈를 일관되게 만드는 `creating-issues` skill과 그 트리거를 추가합니다.

**Architecture:** 절차는 `harness/.../skills/creating-issues/SKILL.md`(부를 때 로드), 트리거는 `issue-tracking.md` rule ④·⑤ 옆 한 줄(항상 로드). `.claude/skills`가 harness skills 디렉터리 전체를 가리키는 심링크라 skill 폴더만 만들면 자동으로 노출됩니다 — per-skill 심링크는 없습니다.

**Tech Stack:** Markdown 문서 · SKILL.md frontmatter(`name`·`description`) · 심링크(기존).

## Global Constraints

- 한국어는 전부 **존댓말**입니다 (CLAUDE.md 규칙 5). 문서·주석·본문 전부.
- skill은 **30~40줄**을 넘기지 않습니다. 기존 규칙·Linear 필드를 재설명하지 않고 **링크**합니다 (spec "크기").
- 식별자(파일명)는 영어만. 본문은 한글.
- 내용 형식은 `writing-issues`가, 착수·spec은 `working-an-issue`가 소유합니다 — 여기서 다시 적지 않습니다.
- 제목은 명사형(커밋·PR). 서술어는 본문에.

---

### Task 1: creating-issues skill 파일

**Files:**
- Create: `harness/v002-2026-07-23/skills/creating-issues/SKILL.md`

**Interfaces:**
- Produces: `.claude/skills/creating-issues/SKILL.md`가 심링크로 해석되는 skill. `issue-tracking` 트리거(Task 2)와 harness README(Task 2)가 이 경로를 링크합니다.

- [ ] **Step 1: SKILL.md 작성**

`harness/v002-2026-07-23/skills/creating-issues/SKILL.md`에 아래를 그대로 씁니다.

```markdown
---
name: creating-issues
description: Use when you discover follow-up work or a blocker mid-task in this repo and need to file a Linear issue (label heymoa-ai)
---

# 이슈를 만드는 절차

작업 중 **후속·블로커를 발견했을 때** 이슈를 일관되게 만듭니다. 내용 형식은 [`writing-issues`](../../rules/writing-issues.md)가,
받아 끝내는 흐름은 [`working-an-issue`](../working-an-issue/SKILL.md)가 갖습니다. 이 skill은 **만들고 연결하는 절차**만 갖습니다.

## 만드나, 마나 — when 테스트

| 발견한 것 | 어떻게 |
|---|---|
| 되돌리기 어렵거나 지금 흐름을 끊는 후속 | 이슈로 만듭니다 |
| 지금 흐름을 막는 블로커 | 이슈로 만들고, 선행이 안 풀렸으면 `Backlog` |
| 그 자리서 고치면 끝나는 사소한 것 | **이슈 아닙니다.** 인라인으로 고칩니다 |

## 필드 — 비우지 않습니다

- team=`App` · label=`heymoa-ai`
- assignee: 비우지 않습니다. 기본은 자기 자신입니다 — 빈 assignee는 아무도 안 하는 것으로 읽힙니다([`issue-tracking`](../../rules/issue-tracking.md))
- 제목: 명사형입니다. 서술어는 본문에 씁니다([working-an-issue "제목은 명사형"](../working-an-issue/SKILL.md))
- 본문: [`writing-issues`](../../rules/writing-issues.md)의 네 덩어리를 따릅니다. **여기서 다시 적지 않습니다**

## status · 연결

- 지금 착수할 수 있으면 **Todo**, 선행 조건이 안 풀렸으면 **Backlog**입니다
- 큰 작업의 하위면 `parent`, 단순 참조면 `related`입니다. **발견의 출처 이슈를 반드시 링크합니다**

## 하지 않는 것

- **spec 폴더·파일을 만들지 않습니다.** 본문 `설계:` 링크도 생략할 수 있습니다
  ([`writing-issues`](../../rules/writing-issues.md)) — spec은 `working-an-issue` 3단계가 관례 경로에 만듭니다
- **브랜치를 파지 않습니다.** 만드는 것과 착수는 별개입니다. 착수는 `working-an-issue`입니다
```

- [ ] **Step 2: 심링크로 노출되는지 확인**

Run: `cat .claude/skills/creating-issues/SKILL.md | head -4`
Expected: frontmatter(`name: creating-issues`)가 보입니다 — harness에 만든 파일이 심링크로 잡힙니다.

- [ ] **Step 3: 크로스링크가 실제 파일을 가리키는지 확인**

Run:
```bash
cd harness/v002-2026-07-23/skills/creating-issues
ls ../../rules/writing-issues.md ../../rules/issue-tracking.md ../working-an-issue/SKILL.md
cd - >/dev/null
```
Expected: 세 경로 모두 존재(에러 없음). 링크가 깨지지 않았습니다.

- [ ] **Step 4: 줄 수 상한 확인**

Run: `wc -l harness/v002-2026-07-23/skills/creating-issues/SKILL.md`
Expected: 40 이하 (spec "크기"·Global Constraint와 동일). 넘으면 링크로 접을 것을 찾아 줄입니다.

- [ ] **Step 5: 커밋**

```bash
git add harness/v002-2026-07-23/skills/creating-issues/SKILL.md
git commit -m "feat(harness): creating-issues skill 추가"
```

---

### Task 2: 트리거와 README 등재

**Files:**
- Modify: `harness/v002-2026-07-23/rules/issue-tracking.md:45`
- Modify: `harness/v002-2026-07-23/rules/writing-issues.md:4` (`설계:` 링크가 forward 포인터임을 명시)
- Modify: `harness/v002-2026-07-23/README.md` (skill 표)

**Interfaces:**
- Consumes: Task 1이 만든 `skills/creating-issues/SKILL.md`.

- [ ] **Step 0: writing-issues에 설계 링크 생략 규칙 명시**

`writing-issues.md`의 여는 두 문단(제목 아래 `**이슈는 설계 문서가 아닙니다.** …`)을 아래로 **교체**합니다. creating-issues의 "spec 안 만듦·링크 생략"이 원본 규칙과 모순되지 않게, 링크가 착수 후에 채워지는 선택 항목임을 원본에 못박습니다.

```markdown
**이슈는 설계 문서가 아닙니다.** 설계는 `docs/issues/APP-<번호>-<slug>/spec.md`에 두고,
이슈는 **"받아서 무엇을 하면 되는지"**만 말합니다. 설계 근거를 이슈 본문에 옮겨 적지 않습니다.

spec은 착수 후(working-an-issue 3단계)에 그 자리에 쓰입니다. 그래서 이슈를 처음 만들 땐 번호도
spec도 없어, 본문 끝 `설계:` 링크를 **생략해도 됩니다** — 경로(`docs/issues/APP-<번호>-<slug>/`)는
관례로 정해져 있어 spec이 생긴 뒤 가리키면 됩니다.
```

- [ ] **Step 1: issue-tracking에 트리거 추가**

`issue-tracking.md`의 45번째 줄(`③과 ④는 **발견한 그 자리에서** 답니다. …`) **바로 다음**에 빈 줄과 함께 아래를 삽입합니다.

```markdown
**발견한 후속·블로커는 댓글로 끝내지 말고 이슈로 만듭니다.** ④·⑤에서 나온 후속 작업은
그 자리에서 [`creating-issues`](../skills/creating-issues/SKILL.md) skill로 이슈를 팝니다 —
되돌리기 어렵거나 흐름을 끊는 것만입니다. 사소한 건 인라인으로 고칩니다.
```

- [ ] **Step 2: 링크가 해석되는지 확인**

Run: `ls harness/v002-2026-07-23/rules/../skills/creating-issues/SKILL.md`
Expected: 파일 존재(에러 없음).

- [ ] **Step 3: harness README skill 표에 등재**

`harness/v002-2026-07-23/README.md`의 "## skill — 부를 때 읽힌다" 표에서 `committing` 행 **다음**에 아래 행을 추가합니다.

```markdown
| [`creating-issues`](skills/creating-issues/SKILL.md) | 후속·블로커를 발견해 이슈를 만들 때 | 안정 | — |
```

- [ ] **Step 4: README 링크 확인**

Run: `ls harness/v002-2026-07-23/skills/creating-issues/SKILL.md`
Expected: 파일 존재.

- [ ] **Step 5: 커밋**

```bash
git add harness/v002-2026-07-23/rules/issue-tracking.md harness/v002-2026-07-23/rules/writing-issues.md harness/v002-2026-07-23/README.md
git commit -m "feat(harness): 후속 발견 시 이슈 생성 트리거 · README 등재"
```

---

## 검증 (전체)

- [ ] `cat .claude/skills/creating-issues/SKILL.md`가 내용을 보여줍니다 (심링크 해석)
- [ ] `issue-tracking.md`·`README.md`·SKILL.md의 상대 경로 링크가 전부 실제 파일을 가리킵니다
- [ ] SKILL.md가 40줄 이하입니다
- [ ] 커밋 전 `reviewing-before-commit` skill로 존댓말·중복 위반이 0건입니다 (working-an-issue 5단계에서)

## Self-Review 결과

- **Spec 커버리지**: 산출물 둘(트리거·skill) = Task 2·Task 1. 필드·status·연결·"안 하는 것" = Task 1 Step 1 본문. README 등재 = Task 2 Step 3. usecase는 spec 문서에만 남고 skill 본문엔 when-테스트 표로 압축 — 의도된 것.
- **Placeholder**: 없음. SKILL.md 전문·삽입 문구·표 행을 그대로 실었습니다.
- **경로 일관성**: `skills/creating-issues/SKILL.md`를 세 곳(심링크·issue-tracking·README)에서 같은 이름으로 참조합니다.
