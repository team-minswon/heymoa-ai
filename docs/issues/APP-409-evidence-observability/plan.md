# 근거 드롭 지표와 근거 정확성 채점

APP-393이 붙인 근거가 죽었을 때 알 방법을 만든다. 드롭 수를 `TurnMetrics`로 올리고,
근거가 맞는지를 재는 eval 규칙을 더하고, 프롬프트가 말하는 전사 형식을 실제 렌더와 맞추고,
`evidence` 상한을 구조화 출력 스키마에 싣는다.

## 무엇이 어디에 사는가

```mermaid
flowchart TD
    subgraph 인프라
        섹션노드["섹션 노드 `section.py`"]
        되돌리기["줄 번호 → 세그먼트 id `_resolve`"]
        지표["실행 지표 `metrics.py`"]
        프롬프트["system 프롬프트 `prompts.yml`"]
        렌더["전사 렌더 `transcripts.py`"]
    end
    subgraph 도메인
        항목["회의 항목 `MeetingItem`"]
    end
    subgraph 평가
        규칙["채점 규칙 `rules.py`"]
    end
    섹션노드 --> 되돌리기 --> 항목
    되돌리기 -->|사유별 드롭 수| 지표
    프롬프트 -.형식이 같아야 한다.-> 렌더
    항목 --> 규칙
```

바꾸는 파일은 넷이고 전부 이미 있는 자리다. 새 폴더도 새 계층도 없다.

## 지금 무엇이 안 보이는가

```mermaid
sequenceDiagram
    participant 모델
    participant 노드 as 섹션 노드
    participant 표 as 세그먼트 표
    participant 지표 as TurnMetrics
    participant 로그
    모델->>노드: items[{content, evidence:[3,3,99]}]
    노드->>표: 되돌리기
    표-->>노드: 99 없음 · 3 중복
    노드->>로그: WARN unknown=1 duplicated=1
    노드->>지표: count_items(1, 1)
    Note over 지표,로그: 지표에는 "근거 1개"만 남는다.<br/>모델이 안 낸 것과 우리가 버린 것이 안 갈린다
```

## 순서

```mermaid
flowchart LR
    A["① 드롭 지표"] --> D["④ eval 실행"]
    B["② 근거 정확성 규칙"] --> D
    C["③ 프롬프트 형식 · evidence 상한"] --> D
```

①②③은 서로 독립이라 순서를 바꿔도 된다. ④만 셋 뒤다.

### ① 사유별 드롭 수를 지표에 싣는다

`TurnMetrics`에 `dropped_unknown` · `dropped_duplicated` · `dropped_overflowed` 세 필드와
`count_dropped(unknown, duplicated, overflowed)`를 둔다. `_resolve`가 WARN을 남기는 그 자리에서
같이 부른다. WARN 로그는 그대로 둔다 — 실행 한 건을 파고들 때 섹션까지 나오는 것은 로그뿐이다.

`_emit`의 한 줄에 `dropped_unknown=%d dropped_duplicated=%d dropped_overflowed=%d`를 붙이고,
`_scores`에 셋의 합이 0보다 클 때만 `evidence_dropped`를 더한다. 0을 늘 남기면 분포가
"드롭 없음"으로 눌린다.

`_resolve`가 `context`를 이미 받으므로 인자를 늘리지 않는다.

판정:

```bash
uv run pytest tests/unit/infrastructure/observability tests/unit/infrastructure/agent/analysis -m "not eval"
```

### ② eval에 근거 정확성 규칙을 더한다

`Fields`에 `segments: dict[str, str]`(세그먼트 id → 본문)을 더하고 `fields_of`가 채운다.
`segment_ids`는 그대로 둔다 — `rule_evidence_in_range`가 쓰고 있고, 순서(줄 번호)가 필요하다.

새 규칙 `rule_evidence_supports_item`: 근거가 있는 항목마다, 그 항목 본문에서 뽑은
2자 이상 토큰(`[가-힣A-Za-z0-9]{2,}`) 중 하나라도 인용한 세그먼트 본문에 있으면 통과로 본다.
어긋난 항목의 비율이 `MISMATCH_CEILING` 이하여야 한다.

- 한국어 조사 때문에 토큰이 그대로는 잘 안 맞는다. 그래서 **하나라도**로 관대하게 본다.
  근거를 통째로 섞은 응답은 여러 항목이 동시에 어긋나므로 비율에서 잡힌다.
- 근거가 빈 항목은 이 규칙이 안 본다. 그쪽은 `rule_evidence_coverage`의 몫이다.
- `MISMATCH_CEILING`도 미확인 값이다. `UNGROUNDED_CEILING`과 같은 이유로 실측 뒤에 조인다.
  빨개졌다고 올리지 않는다는 문구를 상수 docstring에 같이 적는다.
- `RULES`에 한 줄, `tests/evaluation/README.md`의 근거 채점 표에 한 줄을 더한다.

판정(돈 안 드는 쪽):

```bash
uv run pytest tests/unit/evaluation -m "not eval"
```

`rules.py`는 순수 함수라 단위 테스트로 판정한다. 근거를 엉뚱한 세그먼트로 바꾼 `Fields`가
`False`가 되는 것을 여기서 본다. 실제 모델로 도는 확인은 ④다.

### ③ 프롬프트 형식과 evidence 상한

- `prompts.yml`의 `analysis/*` 셋에서 `` `[n] 발화` `` → `` `[n] 화자: 발화` ``.
  **셋을 같은 편집으로 바꾼다.** `test_분석_system_prompt_셋이_바이트로_같다`가 이미 지킨다.
- `Item.evidence`에 상한을 싣는다. 방식은 `callback.py`의 `Evidence`와 같다 —
  발행하는 스키마는 엄격하고 파싱은 관대하다(아래 「고르지 않은 길」).

판정:

```bash
uv run pytest tests/unit/infrastructure/config tests/unit/infrastructure/agent/analysis -m "not eval"
uv run python -c "import json;from heymoa.infrastructure.agent.analysis.section import SectionItems;print(json.dumps(SectionItems.model_json_schema())[:400])"
```

두 번째 명령의 출력에 `maxItems: 3`이 보여야 한다. 가짜 모델을 쓰는 단위 테스트는
스키마를 provider에 안 보내므로 여기서 눈으로 한 번 본다.

### ④ 실제 호출로 확인한다

```bash
uv run pytest -m "eval and not integration" tests/evaluation/analysis
```

400이 안 나는 것(성공 기준 3)과 새 규칙이 실제 응답에서 어떤 값이 나오는지를 본다.
**한 번만 돈다.** 출력을 이슈 댓글에 붙이고, 새 규칙이 빨개지면 문턱을 올리지 말고
왜 어긋났는지를 먼저 적는다.

## 고르지 않은 길

| 무엇 | 왜 안 골랐나 |
|---|---|
| `Item.evidence`에 `Field(max_length=3)` | 파싱에서도 검증이 걸린다. 4개짜리 응답이 `ValidationError` → `OutputParserException` → 재시도 → 섹션 실패가 되고, 이슈가 남기라고 한 `MeetingItem.__post_init__` 절단과 `overflowed` 카운터가 도달 불가가 된다 |
| `WithJsonSchema`로 스키마에만 `maxItems` (**고른 것**) | provider가 strict 모드에서 막고, 넘어온 것은 여전히 잘린다. `callback.py`의 `Evidence`가 같은 이유로 이미 이 모양이다. 되돌리기는 한 줄 |
| 드롭 수를 사유 없이 한 값으로 | 없는 번호·중복·초과는 고칠 자리가 다 다르다. 합치면 지표를 보고 할 수 있는 일이 없다 |
| LLM 심판으로 근거 정확성 채점 | 채점에 또 모델을 부르면 값이 흔들리고 회차마다 돈이 든다. 문자열 대조로 먼저 재고, 부족하면 그때 올린다 |
| 근거 0개 항목을 버리기 | 설계 D2가 이미 뒤집은 방향이다. 좋은 항목이 매칭 실패로 사라진다 |
| WARN 로그를 지표로 대체 | 로그에만 섹션 키가 있다. 지표는 실행 하나가 한 줄이라 어느 섹션인지 못 담는다 |

## 테스트

| 무엇이 | 어떻게 실패해야 하나 |
|---|---|
| 없는 번호를 댄 응답 | `dropped_unknown`이 그 개수만큼 오른다. `evidence`는 0이고 둘이 갈린다 |
| 같은 줄을 두 번 댄 응답 | `dropped_duplicated`가 1. 항목의 근거는 중복 없이 하나 |
| 근거를 넷 이상 댄 응답 | `MeetingItem`이 3개로 자르고 `dropped_overflowed`가 오른다 (스키마가 막기 전에 넘어온 경우) |
| 드롭이 하나도 없는 실행 | 로그 필드는 0으로 나오고 `evidence_dropped` 점수는 **안 남는다** |
| 근거가 항목과 맞는 `Fields` | `rule_evidence_supports_item`이 `True` |
| 근거를 다른 세그먼트로 통째로 바꾼 `Fields` | `False`. 이것이 성공 기준 2다 |
| 근거가 전부 빈 `Fields` | `None`(해당 없음). `evidence_coverage`가 볼 몫이다 |
| 세그먼트 본문이 항목 토큰을 하나만 공유 | `True`. 조사 때문에 나머지가 안 맞는 것을 위반으로 세면 규칙이 늘 빨개진다 |
| 구조화 출력 스키마 | `evidence`에 `maxItems: 3`이 있다 |
| `analysis/*` 세 프롬프트 | 바이트로 같다 (기존 테스트) |

## 확인 못 한 것

- **`evidence` 상한을 어느 방식으로 걸지 사람에게 물으려 했으나 이 세션에서 `flow-ask`가
  실행 권한에 막혔다.** 이슈 본문은 `max_length=MAX_EVIDENCE`라고 적었고, 그것은 절단 폴백을
  도달 불가로 만든다 — 같은 본문이 그 폴백을 걷지 말라고 한다. 되돌리기가 싼 쪽(`WithJsonSchema`,
  한 줄)을 골랐다. 게이트에서 A안을 원하면 그 자리에서 바꾸면 된다.
- `gpt-5.6-luna`가 strict 모드에서 array `maxItems`를 실제로 받는지는 ④의 실행으로만 확인된다.
  400이 나면 스키마에서 `maxItems`를 빼고 절단만으로 간다 — 계약 준수는 절단이 이미 지킨다.
- **`MAX_EVIDENCE` docstring이 계약의 `maxItems: 3`을 근거로 대는데, `../docs`의 `origin/main`
  `openapi3-ai.yml`에는 `evidence` 필드 자체가 없다.** 그 계약의 성공 callback은 아직
  `overview`·`actionItems`·`insights` 세 markdown 문자열이다. 우리 구현이 계약보다 앞서 있다.
  이 이슈에서 고치지 않고 보고만 한다.
- `MISMATCH_CEILING`의 초기값은 실측 없이 정한다. `UNGROUNDED_CEILING`과 같은 처지다.
- 자기 설계에서 못 찾은 자리: 문자 토큰 대조가 어떤 종류의 오답을 통과시키는지 모른다.
  같은 낱말이 회의 내내 나오는 전사라면 아무 줄이나 대도 통과할 수 있다. 골든셋 여섯 케이스에서
  이 규칙이 실제로 갈라내는지는 ④의 값을 보고 판단해야 한다.
