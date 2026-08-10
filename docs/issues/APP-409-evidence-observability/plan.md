# 근거 프롬프트 개정과 섹션 예산·조정 손잡이 분리

이슈 본문의 할 일 넷(드롭 지표·근거 정확성 규칙·전사 형식·`evidence` 상한)은 커밋 다섯으로
이미 `dev`에 있다(`0b9d61e`~`2034feb`). 남은 것은 spec(`ed16c4d`)이 정한 셋이다 — **세 섹션
공통 system 프롬프트 개정**, **섹션 예산 12초 → 60초 분리**, **조정 손잡이
`max_items`·`max_evidence`**, 그리고 그 뒤 `pytest -m eval` 한 번이다.

## 무엇을 건드리나

```mermaid
flowchart TD
    subgraph 설정
        프롬프트["공통 system `prompts.yml`"]
        섹션["섹션 지시·예산·개수 `sections.yml`"]
    end
    subgraph 응용
        정책["`AnalysisLimits` · `limits_for`<br/>손잡이 둘을 더한다"]
    end
    subgraph 기반
        노드["`section.py`<br/>스키마를 섹션마다 짓는다"]
    end
    subgraph 검사
        정책검사["`test_policies.py`<br/>바이트 동일 · 예산 상한"]
        근거검사["`test_evidence.py`<br/>스키마 상한 · 절단"]
    end
    subgraph 문서
        설계문서["`docs/design/analysis-sequence.md`"]
        ADR["`docs/decisions/` 새 ADR + `docs/README.md` 한 줄"]
    end
    프롬프트 --> 정책검사
    섹션 --> 정책 --> 노드 --> 근거검사
    섹션 --> 정책검사
    섹션 --> 설계문서
    섹션 --> ADR
```

건드리지 않는 영역: `domain`(`MAX_EVIDENCE`와 `MeetingItem` 절단 폴백 그대로. 상수는 계약의
사본이고 설정의 **상한**이 된다) · `presentation`(callback 스키마 불변) · `infrastructure`의
드롭 계수(`metrics.py`의 `count_dropped`는 앞 커밋으로 끝났다).

## 두 가지 겸직

이 이슈가 푸는 것은 같은 모양의 문제 둘이다. **한 값이 두 가지를 정하고 있다.**

```mermaid
flowchart LR
    A["`limits.timeout_seconds` 12초"] --> B["성능 목표<br/>얼마나 빨라야 하나"]
    A --> C["실패 경계<br/>언제 죽은 것으로 보나"]
    C --> D["잘 도는 실행이<br/>느리다는 이유로 죽는다"]
    E["overview 지시의 '3~5개'"] --> F["모델에게 주는 지시"]
    E --> G["개수 상한<br/>아무도 안 막는다"]
    G --> H["넘게 내도 통과한다"]
    style D fill:#fdd
    style H fill:#fdd
```

지연은 지표와 eval이 보고 타임아웃은 "여기 넘으면 죽은 것"만 정한다. 개수는 스키마가 막고
프롬프트는 무엇을 담을지만 말한다.

## 순서

```mermaid
flowchart LR
    A["① 프롬프트 개정"] --> D["④ eval 1회"]
    B["② 예산 60초 + ADR"] --> D
    C["③ 손잡이 둘"] --> D
    D --> E["⑤ 값 기록 · 인용 병기 판정"]
```

①②③은 서로 독립이다. ①과 ③은 `sections.yml`의 같은 블록을 만지니 한 사람이 이어서 하는 편이
낫다.

### ① 공통 system 프롬프트 개정

`prompts.yml`의 `analysis/overview` · `analysis/action_items` · `analysis/decisions` 셋을
spec 「프롬프트 개정안」 본문으로 **같은 편집으로** 바꾼다. 담기는 것은 heymoa 맥락 2문단,
전사 형식(`[n] 화자: 발화`), 근거 다는 규칙, 항목 명사형·인라인 markdown 규칙, 빈 결과 처리다.
레거시 한 줄("인사말이나 설명을 붙이지 않습니다")은 지운다 — 자유 마크다운 시절의 말이고
지금은 구조화 출력이라 낄 자리가 없다.

같이 고치는 것이 `sections.yml`의 두 줄이다. `action_items`의 "할 일이 없으면 아무것도 내지
마라"와 `decisions`의 "정해진 것이 없으면 아무것도 내지 마라"가 공통 system의 "빈 응답을 내지
않습니다"와 정면으로 부딪힌다. 둘 다 "없으면 항목을 담지 않는다"로 바꾼다. `decisions`의
당위·의지 금지는 그대로 둔다 — 명사형 지시보다 좁아서 안 겹친다.

판정:

```bash
uv run pytest tests/unit/infrastructure/config -m "not eval"
```

`test_분석_system_prompt_셋이_바이트로_같다`가 갈라짐을,
`test_프롬프트가_말하는_전사_형식이_실제_렌더와_같다`가 형식 문자열을 지킨다. 셋 중 하나만
고치면 여기서 빨개진다.

### ② 예산 60초와 ADR

> **리뷰 뒤에 55초가 됐다.** 아래는 60초로 세운 계획이고, codex가 재시도 사이의 대기가
> 120초 밖으로 밀리는 것을 짚었다. 한 시도를 55초로 낮추고 예산 검사가 대기까지 세게
> 고쳤다. `docs/decisions/2026-08-08-section-timeout-is-a-failure-boundary.md`가 최종이다.

- `sections.yml`의 `limits.timeout_seconds: 12` → `60`. `retry: 1`은 그대로.
- 같은 파일 머리 주석의 "12초는 재시도까지 해도 25초 안에 끝나라는 뜻입니다. 분석 하나가
  30초를 넘으면 안 됩니다"를 지운다. 그 자리에 **왜 실패 경계만 재는 값인지**를 적는다.
  60초의 출처는 사용자다 — 요약 하나를 1분 넘게 기다리게 할 것인가에서 나왔다.
- `tests/unit/infrastructure/config/test_policies.py`의 `BUDGET_CEILING_SECONDS = 30` →
  **`120`**. 이 테스트가 재는 것은 섹션 사슬(`timeout × (retry + 1)` = 60 × 2 = 120)이고, 그
  사슬이 들어가야 하는 선은 **사용자 한계선 2분 그 자체**다. 워치독에서 역산한 값이 아니다.
  docstring을 그렇게 다시 쓴다 — "사용자가 기다릴 수 있는 한계가 2분이고, 한 시도 60초는 그
  절반이다".
- `docs/design/analysis-sequence.md`의 "지금은 셋 다 기본 예산(12초)을 쓴다"를 60초로.
- `docs/decisions/2026-08-08-section-timeout-is-a-failure-boundary.md`(`scope: service`,
  `status: active`)를 내고 `docs/README.md`의 결정 표에 한 줄 더한다.

ADR이 담는 것:

| 무엇 | 값 | 출처 |
|---|---|---|
| 한 시도 | 60초 | 사용자. 요약 하나를 1분 넘게 기다리게 하지 않는다 |
| 사슬 전체 | 120초 | 사용자 한계선 2분. `60 × (retry 1 + 1)`이 여기 맞춰 선다 |
| server 워치독 | 600초 | 그 위의 별개 천장. 색인 60초를 더해도 1/3 |

**되돌리는 조건은 사용자 한계선 2분이 바뀔 때다.** 화면이 더 못 기다리게 되거나 더 기다릴 수
있게 되면 세 값을 같이 다시 잡는다. p95 지연이 내려가는 것은 조건이 아니다 — 잘 돌고 있다는
뜻이지 60초가 틀렸다는 뜻이 아니고, 그것으로 되돌리면 성능 지표로 실패 경계를 정하는 지금
모양으로 돌아간다. 워치독이 120초 아래로 내려오면 그때는 선택이 아니라 강제다.

판정:

```bash
uv run pytest tests/unit/infrastructure/config tests/unit/rules -m "not eval"
uv run python -c "from heymoa.infrastructure.config.policies import load_analysis_policy as l; p=l(); print({s.key: p.limits_for(s).timeout_seconds for s in p.sections})"
```

둘째 명령이 셋 다 `60.0`을 내야 한다. `tests/unit/rules`는 `docs/README.md` 색인과 ADR
frontmatter 대조가 사는 자리다.

### ③ 조정 손잡이 `max_items` · `max_evidence`

**모델이 얼마나 내놓게 할지는 결정이 아니라 조정이다.** `retry`·`timeout_seconds`와 같은
모양으로 뺀다.

| 값 | 어디 | 섹션별 덮기 | 상한 |
|---|---|---|---|
| `max_items` | `AnalysisLimits` + `SectionPolicy` | **있다.** `retry`와 같은 모양 | 우리가 정한다. 계약에 없다 |
| `max_evidence` | `AnalysisLimits`만 | 없다 | **`MAX_EVIDENCE = 3` 이하** |

`max_evidence`에 섹션별 덮기를 안 두는 이유는 계약이 3으로 못박아서 섹션마다 다를 이유가
없어서다. 필요해지면 그때 `SectionPolicy`에 한 줄이다.

**application** (`policies/sections.py`)

- `AnalysisLimits`에 `max_items: int = Field(gt=0)`, `max_evidence: int = Field(gt=0, le=MAX_EVIDENCE)`.
  `le`가 도메인 상수를 검증 상한으로 삼는 자리다 — 설정이 4를 적으면 **기동이 죽는다**.
  계약을 올리는 것은 `../docs` PR이 먼저고, 그다음이 `MAX_EVIDENCE`다.
  application이 domain을 import하는 것은 안쪽 방향이라 `lint-imports`가 통과시킨다.
- `SectionPolicy`에 `max_items: int | None = Field(default=None, gt=0)`.
- `limits_for`가 셋을 합친다(`max_evidence`는 기본 그대로 통과).

**infrastructure** (`agent/analysis/section.py`)

지금 `SectionItems`·`Item`·`Evidence`가 모듈 수준이라 설정값을 못 받는다. 스키마를 짓는
함수 하나로 옮기고 `build_section_node`가 부른다. 노드는 이미 섹션마다 짓고 있어서 새로 생기는
것이 없다.

```mermaid
flowchart LR
    A["`limits_for(section)`"] --> B["`section_schema(limits)`<br/>Item · SectionItems 를 짓는다"]
    B --> C["`with_structured_output`<br/>maxItems 둘이 실린다"]
    C --> D["모델 응답"]
    D --> E["`_parsed`<br/>isinstance 를 지은 타입으로"]
    E --> F["`_resolve`<br/>초과분을 자른다"]
```

- `section_schema(limits) -> type[BaseModel]`가 `Item`(`evidence`에 `maxItems: max_evidence`)과
  `SectionItems`(`items`에 `maxItems: max_items`)를 짓는다. `STRICT`(`extra="forbid"`)는 둘 다
  그대로 붙는다 — 빠지면 strict 모드가 400이다(`775c703`).
- **검증으로 걸지 않는 것은 그대로다.** `WithJsonSchema`로 발행 스키마만 막고, 넘어온 것은
  자른다. `Field(max_length)`를 쓰면 넷을 댄 응답이 섹션 실패가 되고 절단 폴백이 도달
  불가가 된다.
- `_parsed`의 `isinstance(parsed, SectionItems)`가 모듈 상수를 보고 있다. 지은 타입을 인자로
  받게 바꾼다. 안 바꾸면 **모든 응답이 파싱 실패로 떨어진다.**
- `_resolve`가 `parsed.items[:limits.max_items]`로 자르고, 잘랐으면 기존 WARN 로그에 한 필드를
  더한다. 새 계수기는 안 만든다 — 근거 드롭 계수와 섞이고, 실측 없이 지표를 늘리지 않는다.
- `__all__`에서 `SectionItems`가 빠지고 `section_schema`가 들어간다. 부르는 자리는
  `test_evidence.py` 둘뿐이다.

**설정** (`sections.yml`)

- `limits`에 `max_items: 7`, `max_evidence: 3`. 기본 7은 지금 아무 상한이 없던 자리에 처음
  거는 값이고, 섹션이 자기 값으로 덮는다.
- `overview` 블록에 `max_items: 5`. **그리고 지시의 "핵심을 3~5개 뽑아라"에서 개수를 지운다** —
  "위 회의에서 무엇을 다뤘고 무엇이 정해졌는지 핵심을 뽑아라"로. 개수가 두 자리에 있으면
  갈라지고, 실제로 모델을 막는 것은 스키마뿐이다. **하한 3은 되살리지 않는다.** 최소 개수를
  요구하면 없는 항목을 지어내게 된다. `sections.yml` 머리 주석의 "모양 지시를 적지 마세요"가
  이미 같은 말을 하고 있다.

판정:

```bash
uv run pytest tests/unit/application/policies tests/unit/infrastructure -m "not eval"
uv run lint-imports --cache-dir .cache/import-linter
uv run python -c "from heymoa.infrastructure.config.policies import load_analysis_policy as l; p=l(); print({s.key: (p.limits_for(s).max_items, p.limits_for(s).max_evidence) for s in p.sections})"
```

셋째가 `overview`만 5이고 나머지가 7, `max_evidence`는 셋 다 3을 내야 한다.

### ④ eval을 한 번 돌린다

```bash
uv run pytest -m "eval and not integration" tests/evaluation/analysis
```

**한 번만 돈다.** 보는 것은 넷이다 — `evidence`·`items` 스키마의 `maxItems`로 400이 나지
않는가(성공 기준 3), `evidence_supports_item`·`evidence_coverage`가 실제 응답에서 어떤 값을
내는가, 개정한 프롬프트가 기존 규칙(`no_list_markers`·`decisions_are_not_todos`)을 깨지
않는가, Langfuse의 `cache_read`가 세 호출에서 붙는가.

빨개지면 **문턱을 올리지 않는다.** 왜 어긋났는지를 먼저 이슈 댓글에 적는다.
`items`의 `maxItems`로 400이 나면 그 한 줄만 스키마에서 빼고 절단으로 간다 — `evidence`
쪽은 계약이 요구하는 값이라 같이 빼지 않는다.

### ⑤ 값을 기록하고 다음을 판정한다

출력을 이슈 댓글(⑤ 완료)에 붙인다. 인용 병기(`{line, quote}`)와 근거 재질의는 이 값이 나온
뒤에만 연다 — spec 「확인 못 한 것」의 표가 무엇으로 정해지는지를 적어 두었다.

## 고르지 않은 길

| 무엇 | 왜 안 골랐나 |
|---|---|
| 예산을 그대로 12초 (또는 25초로만) | 성능 목표가 실패 경계에 실린 상태가 그대로 남는다. 잘 도는 실행이 느리다는 이유로 죽는다 |
| `BUDGET_CEILING_SECONDS`를 180으로 | 이 테스트가 재는 것은 섹션 사슬(60 × 2 = 120)뿐이다. 181은 색인 60초를 포함한 총계라 이 자리의 산술이 아니다 |
| `BUDGET_CEILING_SECONDS` 삭제 | 사슬이 사용자 한계선을 넘는 회귀를 자동으로 잡을 것이 없어진다 |
| `decisions` 섹션에만 60초 예외 | APP-328이 같은 모양으로 걸었다가 걷은 자리다. 겸직 문제는 섹션 하나가 아니라 값 자체에 있다 |
| `retry: 1` → `0`으로 줄여 최악을 60초로 | 재시도는 파싱 실패와 429를 구제하는 유일한 장치다. [분석 동시 실행 상한 없음](../../decisions/2026-07-31-no-analysis-concurrency-cap.md) ADR이 상한을 안 두는 근거로 이것을 든다 |
| `max_items`를 `Field(max_length)` 검증으로 | `evidence`에서 뒤집은 것과 같은 이유다. 지시를 조금 어긴 답 하나에 섹션이 통째로 재시도된다 |
| `max_items` 개수를 프롬프트에만 두기 | 지금 상태다. 아무도 안 막고, 모델이 무시해도 빨개지지 않는다 |
| `max_items`를 프롬프트와 설정 양쪽에 | 두 자리가 같은 것을 정한다. 갈라지면 스키마가 이기고 프롬프트는 거짓말이 된다 |
| `MAX_EVIDENCE` 상수를 지우고 설정만 남기기 | 계약의 사본이라 코드가 갖는 값이다. 설정은 그 **아래**에서만 움직여야 한다 |
| `max_evidence`도 섹션별로 덮게 | 계약이 3 고정이라 섹션마다 다를 이유가 없다. 필요해지면 한 줄 |
| 항목 초과에 새 계수기 추가 | 실측 없이 지표를 늘린다. 근거 드롭 계수와 섞여 무엇을 고칠지 흐려진다 |
| 섹션마다 프롬프트를 갈라 맥락을 다르게 | `[system][전사]` 공유 프리픽스가 끊겨 전사가 3번 풀가격으로 나간다. 오류는 안 나고 비용만 는다 |
| 프롬프트 개정 전에 eval을 한 번 더 | 개정 전 값은 어차피 안 쓴다. 과금만 두 배다 |

## 테스트

정상 경로가 아니라 **무엇이 어떻게 실패해야 하는가**다.

| 무엇이 | 어떻게 실패해야 하나 |
|---|---|
| 세 프롬프트 중 하나만 고친 편집 | `test_분석_system_prompt_셋이_바이트로_같다`가 빨개진다 |
| 개정안에서 `[n] 화자: 발화` 줄을 빠뜨림 | `test_프롬프트가_말하는_전사_형식이_실제_렌더와_같다`가 빨개진다 |
| 예산만 올리고 상한 상수를 안 고침 | `test_재시도까지_해도_예산_안에_끝난다`가 빨개진다. **이것이 이 변경의 경계 신호다** |
| 한 섹션에만 예산 예외를 다시 붙임 | `test_섹션이_모두_같은_예산을_쓴다`가 빨개진다 |
| ADR만 내고 `docs/README.md` 표를 안 고침 | `tests/unit/rules/test_docs_index.py`가 빨개진다 |
| `sections.yml`에 `max_evidence: 4` | `AnalysisLimits`의 `le=MAX_EVIDENCE`가 기동에서 `ValidationError`. **새 테스트 하나** |
| `max_items: 0` 또는 음수 | `gt=0`이 기동에서 거절. 위와 같은 테스트에 한 줄 |
| 섹션이 `max_items`를 덮지 않음 | `limits_for`가 `limits.max_items`를 낸다. **새 테스트 하나** (`retry` 것과 같은 모양) |
| 지은 스키마가 `maxItems` 둘을 안 실음 | 기존 `test_구조화_출력_스키마가_근거_개수를_막는다`를 `section_schema` 기준으로 고치고, `items` 쪽 단언을 하나 더한다 |
| `_parsed`가 모듈 상수를 계속 봄 | 지은 타입으로 응답을 주면 `OutputParserException`. **이것이 ③의 가장 조용한 실패다** |
| `max_items`를 넘게 낸 응답 | `_resolve`가 자르고 WARN에 남긴다. 파싱은 실패하지 않는다. **새 테스트 하나** |
| `evidence`를 넷 이상 낸 응답 (provider가 안 막은 경우) | `MeetingItem`이 3개로 자르고 `dropped_overflowed`가 오른다. 파싱은 실패하지 않는다 |
| 근거를 엉뚱한 줄로 바꾼 응답 | `evidence_supports_item`이 `MISMATCH_CEILING`을 넘어 골든셋이 빨개진다 (성공 기준 2, ④에서 확인) |
| 모델이 빈 문자열을 낸 응답 | 파싱 실패 → 재시도 1회 → 섹션 실패. 프롬프트가 `{"items": []}`를 내라고 말해야 하는 이유다 |

## spec을 다섯 관점으로 본 결과

| 관점 | 결과 |
|---|---|
| 계약 | spec이 맞다. `origin/main`의 MVP2 `openapi3-ai.yml`이 `evidence: maxItems 3`, `content: "인라인 markdown만 쓴다"`를 적어 뒀고 개정안이 그것을 그대로 옮긴다. 워치독 1분/10분도 `interfaces/server-ai.md` §1-5에 있다. **항목 개수는 계약에 없다** — `max_items`는 우리가 정하는 값이다 |
| 실측 | 60초는 실측이 아니라 사용자 한계선에서 나온 값이고 spec이 그렇게 밝힌다. `max_items: 7`도 실측이 아니다 — 지금 상한이 없는 자리에 처음 거는 값이라 첫 eval 뒤에 조인다 |
| 경계 | **spec이 세 자리를 빠뜨렸다.** ① `test_policies.py`의 `BUDGET_CEILING_SECONDS`가 60초를 막는다. ② `sections.yml`의 "아무것도 내지 마라" 두 줄이 개정안과 부딪힌다. ③ `_parsed`의 `isinstance(parsed, SectionItems)`가 모듈 상수를 보고 있어서, 스키마를 섹션마다 지으면 여기가 같이 안 바뀌면 전부 파싱 실패가 된다 |
| 되돌리기 | ①② 는 한 줄이다. ③은 코드 한 파일이고, 되돌리면 `sections.yml`의 두 키가 무시될 뿐 동작은 지금과 같다 |
| 실패 | 예산 겸직은 **조용히 실패한다** — 정상 실행이 타임아웃으로 보고되고 아무도 빨개지지 않는다. 프롬프트 갈라짐도 같은 종류다(비용만 는다). `_parsed` 쪽은 반대로 시끄럽게 전부 실패한다. 그래서 셋 다 검사가 지키는 자리를 남겼다 |

## 확인 못 한 것

- **`flow-ask`가 이 세션에서도 실행 권한에 막혔다.** 물으려던 셋과 고른 답이다.
  전부 되돌리기가 한 줄이라 게이트에서 다른 답을 원하면 그 자리에서 바꾸면 된다.

  | 물음 | 고른 것 | 왜 |
  |---|---|---|
  | 항목 초과에 새 계수기를 둘까 | WARN 로그만 | 근거 드롭 계수와 섞인다. 실측 뒤에 |
  | `max_evidence`를 섹션별로 덮게 할까 | 아니오 | 계약이 3 고정이다 |
  | `overview`의 하한 3을 프롬프트에 남길까 | 지운다 | 하한은 없는 항목을 지어내게 한다 |

- `max_items` 기본 7의 근거가 없다. 지금 상한이 없는 자리에 처음 거는 값이고, 실제 응답이 몇
  개를 내는지는 ④의 출력으로만 보인다. 너무 낮으면 긴 회의의 항목이 잘리는데 **그것은 WARN
  로그에만 남는다.**
- `gpt-5.6-luna`가 strict 모드에서 array `maxItems`를 실제로 받는지는 ④의 실행으로만 확인된다.
  400이 나면 `items` 쪽을 빼고 절단만으로 간다 — `evidence` 쪽은 계약이 요구하는 값이다.
- 개정 프롬프트가 길어져서 세 호출의 공유 프리픽스가 커지는데, 캐시가 실제로 먹는지는
  Langfuse의 `cache_read`로만 보인다. ④에서 같이 보고 값을 댓글에 적는다.
- `MISMATCH_CEILING = 0.3`은 실측 없이 정한 값이다. `UNGROUNDED_CEILING`과 같은 처지이고
  이 이슈에서 조이지 않는다.
- 자기 설계에서 못 찾은 자리: 명사형·markdown 지시가 기존 eval 규칙과 어떻게 부딪히는지 모른다.
  `no_list_markers`는 오히려 도울 것 같고 `decisions_are_not_todos`도 겹치지 않아 보이지만,
  골든셋 여섯 케이스에서 실제로 무엇이 흔들리는지는 ④의 결과로만 알 수 있다.
- **`../docs`의 `interfaces/server-ai.md`가 "요약 3종은 파싱하지 않는 markdown 문자열로
  넘어온다"고 적어 두었는데, 같은 리포의 MVP2 계약은 이미 `sections[].items[]` 구조다.**
  남의 리포 문서라 여기서 고치지 않고 보고만 한다.
