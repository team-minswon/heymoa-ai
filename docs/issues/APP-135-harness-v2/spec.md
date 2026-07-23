# harness v2 설계 — commit 전 리뷰 · merge 전 아티팩트

이슈: APP-135

## 목적

v001 하네스에는 **리뷰·설명 단계가 비어 있습니다.** 두 skill을 v2로 얹습니다.

- `reviewing-before-commit` — commit 전 로컬 다차원 리뷰. codex(PR·원격)보다 **앞**에 섭니다
- `explaining-with-artifact` — 런타임이 바뀐 PR에서 merge 전 애니메이션 아티팩트

두 skill은 **선제적**이라 하네스 철학("밟은 지뢰만 적는다")·writing-skills Iron Law("실패
베이스라인 없이 skill 없음")와 충돌합니다. 그대로 넣으면 상상으로 쓴 규칙이 됩니다.
그래서 **관리되는 실험**으로 넣습니다 (§관리되는 실험). 값을 못 하면 쳐냅니다.

## 전체 구조

```mermaid
flowchart TB
    subgraph V2["harness/v002-2026-07-23/"]
        R["rules 5개<br/>(v001에서 복사)"]
        C["`committing`<br/>(복사)"]
        W["`working-an-issue`<br/>(복사 + 스텝 2개 삽입 + description 수정)"]
        S1["`reviewing-before-commit`<br/>**신규·시험**"]
        S2["`explaining-with-artifact`<br/>**신규·시험**"]
    end
    L1[".claude/skills"] --> V2
    L2[".claude/rules"] --> V2
    V1["harness/v001-2026-07-22/<br/>(손대지 않음)"]
```

## 흐름 — `working-an-issue` "5. 내립니다"에 삽입

```mermaid
flowchart LR
    A[구현 완료] --> B["① `reviewing-before-commit`<br/>Critical/High 수정"]
    B --> C[commit] --> D[PR]
    D --> E{런타임<br/>바뀌었나}
    E -->|예| F["② `explaining-with-artifact`<br/>아티팩트 → PR 링크"]
    E -->|아니오| G[codex review]
    F --> G
    G --> H[merge]
```

## skill ① reviewing-before-commit (시험)

- **트리거**: commit 직전
- **적응형 dispatch**: diff가 작거나 차원이 서로를 참조 → 직렬 1 agent가 5차원 순회.
  큰 diff에 독립 차원 → Agent 5개 병렬. 구조를 상황에 맞춥니다(강제 안 함)
- **5차원**: `clean-arch`(레이어 방향·`lint-imports`) · `clean-code` ·
  `security`(toolCredentials 유출·마스킹) · `repo-conventions`(AGENTS.md+CLAUDE.md —
  존댓말·명사형 제목·계약 원본) · `correctness`
- **출력**: 심각도별 리포트(Critical/High/Medium/Low). Critical/High는 커밋 전 수정 필수
  (못 고치면 사유 명시), Medium/Low는 기록
- **재사용**: Agent 툴. codex와 관심사 분리 — codex는 PR·원격, 이건 로컬·커밋 전

## skill ② explaining-with-artifact (시험)

- **트리거**: merge 전, **런타임 동작(시퀀스·LangGraph 상태 전이·장애 fallback)이 바뀐
  PR에서만.** 안 바뀌면 스킵하고 그렇게 말합니다 (문서·하네스 PR은 스킵)
- `artifact-design` skill을 열어 커스텀 애니메이션 SVG/JS를 만들고 Artifact로 publish(비공개)
  → 공유 URL을 PR 본문에 링크
- **재사용**: Artifact 툴 + `artifact-design` skill

## 평가 반영 — writing-skills 채점에서 나온 것

- **① description 수정**: `working-an-issue`의 description이 워크플로를 요약합니다
  ("picking… cutting… deciding… running… landing"). 이러면 에이전트가 본문을 안 읽고
  description만 따라갑니다. v2로 복사하면서 **트리거만** 남깁니다
- **④ 길이 상쇄**: 스텝 2개를 추가하면 `working-an-issue`(이미 1271어)가 더 길어집니다.
  "제목은 명사형"·"언제 그만 기다리나" 표를 보조 파일로 분리해 상쇄합니다
- **③ 매 세션 rule 다이어트**(issue-tracking 492·autonomous-run 380)는 **후속 이슈**.
  v001 rule 본문을 건드리는 건 관심사가 다르고 되돌리기가 섞입니다

## 관리되는 실험 — ②를 철학 위반이 아니라 실험으로

1. **dogfood**: 만들자마자 `reviewing-before-commit`로 **APP-135 자신의 diff**를 리뷰합니다.
   실지적을 내면 GREEN 근거 1건(더는 상상이 아님), codex 중복·잡음이면 배포 전에 조정
2. **ADR 되돌림 조건을 관측 신호로** ("값 못 하면" 같은 모호한 말 금지)
   - `reviewing-before-commit`: 3이슈 연속 Critical/High 0건 OR codex가 잡은 걸 사전에
     못 잡음 → 삭제
   - `explaining-with-artifact`: 5 PR 동안 아무도 아티팩트를 참조·언급 안 함 → 삭제
3. **마감일**: ADR 재검토 2026-08-23(+1개월). 그날 `active` 승격 또는 `reverted`
4. **얇게 유지**: 자체 코드 없음. 쳐낼 때 SKILL.md 2개 + 심링크 한 줄만 지우면 끝

## ADR

`docs/decisions/2026-07-23-experimental-review-artifact-skills.md` —
`scope: harness`, `status: active`, 되돌리는 조건 = 위 2·3.

## 승격

`.claude/skills`·`.claude/rules` 심링크를 v002로 다시 겁니다. v001은 손대지 않습니다.

```bash
ln -sfn ../harness/v002-2026-07-23/rules  .claude/rules
ln -sfn ../harness/v002-2026-07-23/skills .claude/skills
```

## 성공 기준

- [ ] 두 skill이 실제 동작 — 리뷰가 심각도별 리포트를, 아티팩트가 공유 URL을 냅니다
- [ ] dogfood 1건 기록 (리뷰가 APP-135 diff에서 무엇을 냈나)
- [ ] v001 그대로, 심링크만 v002로 승격
- [ ] ADR에 관측 가능한 되돌림 조건 + 마감일
- [ ] `working-an-issue` description이 트리거만 담습니다
