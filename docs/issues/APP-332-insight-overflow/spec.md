# 인사이트 과잉이 채팅 컨텍스트로 번지는 되먹임

**종류**: 구현

노트를 모델 텍스트로 옮기는 `note()` 에 요약 쪽 상한이 없다. 분석이 내놓는 인사이트도
상한이 없어서(생성 지시문·스키마 둘 다 길이를 안 막는다) 요약 한 덩어리가 얼마든지 커질 수
있고, 그 노트를 놓고 도는 채팅 턴마다 같이 실린다. 실측 최대가 인사이트 18개 1,616자다.
도구 경로에서는 더 나쁘다 — 요약이 8,000자 예산의 앞을 차지하면 전사가 통째로 밀려난다.

## 지금 어떻게 생겼나 <!-- surveyor -->

- `src/heymoa/infrastructure/rendering/notes.py` — `note()` 가 `# 제목` → `_summary()` →
  `## 전사` 순서로 잇는다. 순서 규약은 "자라는 것이 맨 뒤"(프롬프트 캐시). `_summary()` 는
  `overview`·`action_items`·`insights` 를 **상한 없이** 이어 붙인다.
- `src/heymoa/application/dto/notes.py` — `NoteSummary` 의 세 필드가 전부 맨 `str` 이다.
  구조가 없어서 "몇 개 중 몇 개"를 셀 수 없다. 진행 중 회의는 `summary` 가 `None` 이다.
- `src/heymoa/infrastructure/tools/notes.py` — 도구 `notes_read` 가 `notes.note()` 를
  그대로 돌려준다. `MAX_NOTE_CHARS = 8000`.
- `src/heymoa/infrastructure/tools/catalog.py` — `clamp()` 가 도구 결과를 행 단위로 자르되
  **앞에서부터 채우고 넘치면 버린다**. 따라서 잘리는 것은 항상 전사 꼬리이고 요약은 안 잘린다.
- `src/heymoa/infrastructure/agent/tool_output.py` — `clamp` 를 부르는 유일한 자리다.
- `src/heymoa/infrastructure/agent/context/retrievers/whole_note.py` — 리트리버가
  `notes.note()` 를 그대로 블록으로 쓴다. **이 경로에는 상한이 하나도 없다.**
- `src/heymoa/infrastructure/agent/orchestrator/model.py` — 그 블록을 매 턴 `SystemMessage`
  로 조립한다. state 에는 모델 응답만 들어가니 checkpoint 에는 안 남는다.
- `src/heymoa/infrastructure/config/profiles.yml` — `note`·`meeting` 둘 다
  `context: whole_note`. `note` 프로필에는 `tools:` 가 아예 없다. `meeting` 은
  `transcripts.search` 가 있지만 현재 노트는 검색에서 빠진다(`exclude_note_id`).
- `src/heymoa/infrastructure/config/sections.yml` — 인사이트 생성 지시문에 개수·길이 제한이
  없다. 18개는 상한이 아니라 오늘의 최대일 뿐이다.
- `tests/unit/infrastructure/rendering/test_notes.py` · `tests/factories/notes.py` —
  기존 테스트는 부분 문자열 포함과 순서만 본다. 전체 문자열 비교가 없어 이 변경이 기존
  단언을 깨지 않는다. 팩토리 `snapshot()` 에 요약 본문을 넣을 인자가 없다(추가 필요).

```mermaid
flowchart LR
    N["`NoteSummary`<br/>상한 없음"] --> R["`note()`<br/>제목·요약·전사"]
    R --> T["도구 `notes_read`"]
    R --> W["리트리버 `whole_note`"]
    T --> C["`clamp` 8000자<br/>앞부터 채움"]
    C --> M["모델"]
    W --> M
    Note1["요약이 커지면<br/>전사가 밀려난다"] -.-> C
    Note2["상한이 아예 없다"] -.-> W
```

## 확인 못 한 것 <!-- surveyor -->

- 요약 **세 필드 합계**의 실측 분포를 모른다. 측정된 것은 인사이트 하나의 최대(1,616자)뿐이다.
  Langfuse 에 프리필 토큰은 올라가지만 레포에 뽑아 둔 숫자가 없다(`docs/llmops/eval.md` 확인).
- heymoa-server 의 `/internal/v1/notes/{id}/context` 가 전사를 서버 쪽에서 자르는지 모른다.
  자르더라도 우리 쪽에 적힌 상한이 없다는 사실은 그대로다.
- 한국어 markdown 의 글자→토큰 비율은 대략 0.9~1.3(o200k_base) 이라는 llmops 추정만 있고
  이 레포에서 잰 값이 아니다.

## 하려는 것과 하지 않는 것 <!-- designer -->

**한다**

- `note()` 가 내놓는 텍스트에서 **요약 덩어리의 길이를 상수로 묶는다.** 인사이트가 얼마나
  길어져도 요약이 차지하는 자리는 상한 아래로 고정된다.
- 자르는 자리를 `note()` 한 곳에 둔다. 도구와 리트리버가 같은 모양을 본다.
- 요약이 커져도 도구 결과에서 전사가 통째로 사라지지 않는다는 것을 보장한다.

**안 한다**

- **전사 블록에 예산을 두지 않는다.** 크기를 실제로 지배하는 것은 전사가 맞지만(반박 1),
  전사를 자르면 `note` 프로필은 도구가 없어서, `meeting` 프로필은 현재 노트가 검색에서
  빠져서 잘린 뒤쪽을 되찾을 길이 없다. 되찾는 길을 같이 설계해야 하는 별개 이슈이고,
  이슈 본문 초안이 `docs/issues/APP-332-insight-overflow/followup-transcript-budget.md`
  에 있다 (무인 세션이라 Linear 에 못 팠다).
- 생성 쪽(`src/heymoa/infrastructure/config/sections.yml`)에 개수 상한을 넣지 않는다.
  eval 이 과금되고, 이미 저장된 노트는 그대로라 렌더 상한이 어차피 필요하다.
- 한 턴 예산을 한자리로 모으지 않는다(`limits.history`·`MAX_NOTE_CHARS`·`MAX_HISTORY_CHARS`
  에 넷째가 는다). 후속으로 남긴다.
- 이 이슈는 **토큰 절감이 아니다.** 리트리버 경로에서 줄어드는 양은 예산의 몇 %다.
  얻는 것은 상한이 없던 자리에 상한이 생기는 것이다.

## 설계 <!-- designer -->

`src/heymoa/infrastructure/rendering/notes.py` 안에서만 끝난다.

- `MAX_SUMMARY_CHARS = 4000` — 요약 덩어리(세 절을 합친 것) 하나의 상한. 도구 예산
  8,000자의 절반이라, 요약이 최악이어도 전사가 4,000자는 남긴다. 오늘 실측(인사이트 1,616자)
  에는 안 걸린다. **줄이는 값이 아니라 못 넘게 하는 값이다.**
- `_clip(text, limit)` — 행 단위로 자르고 고정 문자열 한 줄을 붙인다. 첫 행 하나가 상한보다
  길면 그 행만 글자로 자른다(`catalog.clamp` 와 같은 규칙). 잘린 개수·바이트를 문구에 넣지
  않는다. 매 턴 달라지면 프리필 접두사가 흔들린다.
- 자르는 것은 요약 덩어리의 **뒤**다. 절 순서가 요약 → 액션아이템 → 인사이트라, 넘칠 때
  먼저 없어지는 것이 이 이슈가 지목한 인사이트다.
- 표시 문구는 재시도를 유도하지 않는다. "앞부분만 실었습니다"가 아니라 "여기까지가 전부"
  계열이다. 두 프로필 다 다시 읽어도 같은 텍스트가 온다.
- 순서(제목 → 요약 → 전사)는 안 건드린다.

```mermaid
flowchart LR
    N["`NoteSummary`<br/>상한 없음"] --> S["`_clip` 4000자"]
    S --> R["`note()`<br/>제목·요약(≤4000)·전사"]
    R --> T["도구 `notes_read`"]
    R --> W["리트리버 `whole_note`"]
    T --> C["`clamp` 8000자"]
    C --> M["모델"]
    W --> M
    Note1["전사가 최소 4000자는 남는다"] -.-> C
    Note2["전사 예산은 여전히 없다<br/>후속 이슈"] -.-> W
```

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| 아무것도 안 한다 | 코드가 안 는다. 오늘 데이터에는 안 걸리는 상수를 안 만든다 | 생성 쪽에 개수·길이 제한이 없다(`src/heymoa/infrastructure/config/sections.yml`). 18개는 상한이 아니라 오늘 최대다. 요약이 8,000자를 넘으면 도구 결과에 전사가 0자로 들어간다 |
| 블록 총량 상한(전사 포함) | 성공 기준을 글자 그대로 만든다. `len(note(...)) <= N` 을 단언할 수 있다 | 잘린 전사 뒤쪽을 되찾을 길이 없다 — `note` 프로필은 도구가 없고 `meeting` 은 현재 노트를 검색에서 뺀다. 되찾는 길과 같이 설계할 별개 이슈다 |
| 필드별 상한 셋 | 절 하나가 다른 절을 밀어내지 않는다 | 덩어리 총량은 여전히 3배로 열려 있다. 상수가 셋이 되고 예산 주인만 는다 |
| 상한을 정책 yml 로 | 배포 없이 바꾼다. `limits` 옆에 모인다 | 도구 경로(`src/heymoa/infrastructure/tools/notes.py`)에는 profile 이 안 닿는다. 넘기려면 렌더 함수 시그니처가 호출자마다 갈리는데, 그 갈림이 이 이슈가 막으려는 것이다 |
| 생성 쪽 지시문에 개수 상한 | 원천에서 막는다 | eval 실행이 과금된다. 이미 저장된 노트는 안 바뀐다. 나중에 넣더라도 **렌더 상한 ≥ 생성 상한** 이어야 해서 이쪽이 먼저다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| infrastructure (`src/heymoa/infrastructure/rendering/notes.py`) | 단위 | 전부 대역. 순수 함수라 팩토리 `snapshot()` 만 있으면 된다 |
| infrastructure (`src/heymoa/infrastructure/tools/catalog.py` 와의 합) | 단위 | 대역. 실제 `ToolCatalog.clamp` 에 렌더 결과를 넣어, 요약이 최악일 때 전사가 남는지 본다. 모델도 HTTP 도 안 부른다 |
| application·domain | 없음 | 렌더는 인프라 안에서 끝난다. DTO 도 정책도 안 바뀐다 |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | 오늘 크기의 요약(세 필드 합 2,000자 미만) | 세 절이 그대로 실리고 잘렸다는 표시가 없다 | 정상 |
| 2 | 요약 덩어리가 상한과 정확히 같은 길이 | 안 자른다. 표시가 없다 | 경계 |
| 3 | 요약 덩어리가 상한을 1자 넘음 | 요약 부분이 상한 + 표시 길이 이하이고, 마지막에 남은 행이 온전하다 | 경계 |
| 4 | 개행 없는 인사이트 한 행 20,000자 | 요약이 빈 문자열이 되지 않는다. 그 행을 글자로 잘라서라도 상한 안에 넣는다 | 실패 |
| 5 | 인사이트 20,000자 + 전사 | `note()` 에 전사가 그대로 있고, `ToolCatalog.clamp("notes_read", …)` 를 통과한 뒤에도 전사 첫 행이 남는다 | 실패 |
| 6 | 진행 중 회의(`summary is None`) | `NO_SUMMARY` 한 줄만 나오고 자르기가 관여하지 않는다 | 실패 |
| 7 | 요약이 잘린 노트 | 표시 문구가 다시 읽기를 유도하지 않는다. `catalog.TRUNCATED` 와 다른 문자열이다 | 정상 |
| 8 | 아무 요약 | 제목 → 요약 → 전사 순서가 그대로다 (기존 테스트) | 정상 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. 렌더는 우리 안쪽 텍스트이고 SSE 사건도 스키마도 그대로다 |
| 관측 (Langfuse · 로그) | 새 필드를 안 만든다. 프리필 토큰이 요약이 잘린 노트에서만 조금 준다 |
| 비용 (토큰 · 과금되는 실행) | 리트리버 경로에서만 줄고 양은 작다. 도구 경로는 `clamp` 가 어차피 8,000자를 채우므로 **토큰이 안 준다** — 바뀌는 것은 그 8,000자의 구성이다. eval 은 안 돌린다 |
| 시크릿 (`toolCredentials` 경로) | 해당 없다. 이 경로에 credential 이 없다 |
| 한 턴 예산의 주인 | 넷이 된다 (`limits.history` yml, `MAX_NOTE_CHARS`, `MAX_HISTORY_CHARS`, 새 `MAX_SUMMARY_CHARS`). 넘칠 때 누구를 깎는지는 아무 데도 안 적혀 있다. 후속 이슈로 남긴다 |
| 프롬프트 캐시 | 안 깨진다. 절 순서가 그대로이고 표시 문구가 고정이라 같은 노트는 매 턴 같은 접두사를 낸다 |

## 되돌리는 조건 <!-- designer -->

- 요약이 잘린 턴에서 답 품질이 나빠지는 것이 보이면(앱에서 보는 인사이트 개수와 챗봇이 근거로
  쓴 개수가 다르다는 신고) 상한을 올리거나 `NoteSummary.insights` 를 리스트로 바꿔
  "몇 개 중 몇 개"를 표시하는 쪽으로 간다.
- 생성 쪽(`src/heymoa/infrastructure/config/sections.yml`)에 개수·길이 상한이 들어가고 그
  값이 4,000자보다 확실히 작아지면 이 상한은 죽은 손잡이가 된다. 그때 지운다.
- 전사 블록 예산이 생겨 블록 총량이 한자리에서 정해지면 요약 상한은 그 예산 배분에 흡수된다.

## 성공 기준 <!-- designer -->

- [ ] 인사이트가 20,000자여도 `note()` 의 요약 부분이 상한 안에 있다 — `uv run pytest tests/unit/infrastructure/rendering/test_notes.py`
- [ ] 요약이 최악일 때도 도구 결과에 전사가 남는다 (케이스 5) — `uv run pytest tests/unit/infrastructure/rendering/test_notes.py`
- [ ] 도구 경로와 리트리버 경로가 같은 텍스트를 본다 — `rg -n "notes\.note\(" src` 가 `src/heymoa/infrastructure/tools/notes.py` 와 `src/heymoa/infrastructure/agent/context/retrievers/whole_note.py` 두 자리만 낸다
- [ ] 검사 넷이 통과한다 — `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
