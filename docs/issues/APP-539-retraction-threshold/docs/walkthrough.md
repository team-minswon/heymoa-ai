# APP-539 펼쳐 보기 — 커밋 순서대로 중요 코드

사람이 diff 를 읽는 자리다. 커밋 하나가 plan 의 단계 하나이고, 커밋마다 `git show <sha>` 로 펼쳐진다.
아래는 그 중 **판단이 들어간 자리**만 뽑은 것이다. 전문은 커밋에 있다.

## 흐름

```mermaid
flowchart LR
    D["재구성 평가 셋<br/>heymoa-ontology<br/>meetings-retraction-cases-60"] -->|경로 env| E["`test_retraction.py`<br/>replay_session × 5회<br/>다수결"]
    E --> B["base<br/>미발생 1.00 · 버려진 CLOSE 68/71"]
    B --> R["rule<br/>RETRACT 에 REFERENCES 허용<br/>미발생 0.40 · 버려짐 0"]
    R --> P["prompt<br/>취소 표현 예시 · RETRACTS 명시<br/>미발생 0.05 · 음성 남발 0"]
    P --> S["pair<br/>가짜 모델 CLOSE → 서버 proposals<br/>CLOSED · RETRACTED"]
```

## 커밋

| # | sha | 무엇 | 검증 |
|---|---|---|---|
| 1 | heymoa-ontology `4e2f86a` | 데이터셋 `meetings-retraction-cases-60` — 브리프·L2 라벨 프롬프트·카드·curated·`raw/` 보호 | `kg validate --all` 380줄 전수 ✓ · hygiene 34 ✓ · 라벨 60(양성 20·음성 40) |
| 2 | `2b44503b` | 측정 도구 `retraction/{dataset,judge}.py`, `test_retraction.py`, 판정 단위 테스트 10건 | ruff·mypy·lint-imports ✓ · 10 passed |
| — | `2f14f99c` | 기준선 회차 기록 | 회차 1 (6분 36초, 호출 1,200) |
| 3 | `0da093cd` | `RETRACT` 인용 규칙에 `REFERENCES` 허용 · 골든 `retraction_with_reference` · 프롬프트 거짓 문장 삭제 | 옛 규칙에서 골든 1 failed 확인 → 560 passed |
| — | `48837a78` | 규칙 판 회차 기록 | 회차 1 |
| 4 | `6dc69bec` | CLOSE 조건에 취소 표현 예시·"보류는 철회 아님"·"RETRACTS 를 답니다" | `test_policies` 18 passed · 프롬프트 판 회차 1 |
| 5 | `d7155a4d` | pair 가짜 모델 CLOSE 분기 + 철회 pair 테스트 | `-m "pair and not eval"` 6 passed |
| 6 | `021e1c87` | `docs/eval.md` 세 판과 읽는 법, `live-lane.md` 한 줄 | — |
| t | `f7c80c78` | tester — 판정 갈래·다수결·분모·로더 실패 경로 15건 | 각 단언을 한 번 빨갛게 만들어 확인 (표는 tester 보고) |

## 1. 규칙 한 줄 — `domain/value_objects/change.py`

```diff
     Operation.RETRACT: (
-        frozenset({CitationRole.RETRACTS}),
+        frozenset({CitationRole.RETRACTS, CitationRole.REFERENCES}),
         frozenset({CitationRole.RETRACTS}),
         frozenset(),
     ),
```

(허용, 전부 있어야 하는 것, 하나는 있어야 하는 것). 다른 다섯 연산은 이미 `REFERENCES` 를 허용했고
`RETRACT` 만 빠져 있었다. `_Citing.cite` 는 모든 출력에 앞 맥락 참조를 `REFERENCES` 로 붙이므로,
APP-554 뒤로 앞 맥락을 참조한 CLOSE 는 전부 `INVALID_EVIDENCE_ROLE` 이었다. 기준선 회차가 그것을
71 중 68 로 확인했다. `SUPPORTS` 는 여전히 안 받는다 — 철회 근거가 아닌 줄로 닫는 문이 열린다.

표를 문장으로 고정한 테스트(`tests/unit/domain/test_operation_citations.py`):

```python
    # RETRACT 만 APP-539 가 풀었습니다 — 앞 맥락 참조를 다른 연산과 같이 받습니다.
    Operation.RETRACT: lambda p: R.RETRACTS in p and p <= {R.RETRACTS, R.REFERENCES},
```

## 2. 골든 — `retraction_with_reference`

`retraction` 케이스에 `references: [{line: 1}]` 만 접붙인 것. 앞 맥락 "목요일에 배포하는 걸로 하죠" 를
참조한 "아까 그 배포 건은 취소하자" 가 `RETRACT` 하나로 남고 drops 가 비어야 한다. 규칙을 고치기 전
코드에서 이 케이스만 빨갛다(1 failed, 58 passed)는 것을 먼저 보고 규칙을 고쳤다.

```yaml
  rawOutput:
    updates:
    - target: 1
      mode: CLOSE
      evidence: [{role: RETRACTS, line: 1}]
      references: [{line: 1}]
  expected:
    deltas:
    - operation: RETRACT
      evidence:
      - {role: RETRACTS, line: 2, segmentId: 0K9GVJT2C4Q0A}
      - {role: REFERENCES, line: 1, segmentId: 0HZX2K7M9Q4AH}
    drops: []
```

## 3. 프롬프트 — `infrastructure/policies/prompts.yml` `live/context`

```diff
   - CLOSE는 후보를 닫습니다. 명시적으로 철회·취소된 경우에만 씁니다. content를 비웁니다.
+    "취소하자·엎자·접자·없던 걸로·안 하기로·번복" 처럼 그 결정을 하지 않기로 말한 것이 철회입니다.
     ISSUE가 해결됐거나 ACTION_ITEM이 완료된 것은 철회가 아닙니다. 해결·완료된 상태를 담아 REPLACE합니다.
+    보류·연기는 철회가 아닙니다. CLOSE의 evidence에는 RETRACTS를 답니다.
 ...
-  애매하면 SUPPORTS를 씁니다. 역할이 틀렸다고 항목이 버려지지는 않습니다.
+  애매하면 SUPPORTS를 씁니다.
```

세 줄 더하고 한 문장 지웠다. "반대 의견만으로 CLOSE 안 함", "해결·완료는 REPLACE", 세 모드의 우선순위는
그대로다. 표현 목록은 실제 회의 두 데이터셋에서 결정 취소로 읽힌 발화에서 뽑았고 지어내지 않았다.
지운 문장은 `RETRACT` 에 거짓이었다. 프롬프트 해시 `91ed71282c25` → (거짓 문장 삭제) `c3d7ef06f5fe` → `4b0ac3a4aa70`.

## 4. 판정 — `tests/evaluation/live_context/retraction/judge.py`

```python
def observe(case, result, shown) -> Observation:
    if result is None:
        return Observation(Verdict.NO_VOTE, 0, 0)
    retracts = [c for c in result.changes if c.operation is Operation.RETRACT]
    dropped = [d for d in result.drops if _is_close(d)]           # raw["mode"] == "CLOSE"
    invalid = sum(1 for d in dropped if d.reason is DropReason.INVALID_EVIDENCE_ROLE)
    if not case.positive:
        return Observation(Verdict.OVERUSE if retracts else Verdict.CLEAN, ...)
    targeted = any(c.target is not None and c.target.created_sequence == case.links_to for c in retracts)
    if targeted:                 verdict = HIT
    elif retracts:               verdict = WRONG_TARGET
    elif any(p.created_sequence == case.links_to for p in shown):  verdict = MISS
    else:                        verdict = NO_TARGET
```

여섯 갈래를 가르는 이유는 원인을 나누기 위해서다. `dropped_close` 가 규칙의 몫, `MISS` 가 프롬프트의 몫,
`NO_TARGET` 은 앞 주기가 결정을 안 만든 것이라 이 이슈 밖, `WRONG_TARGET` 은 대상 선택의 몫이다.
다수결은 동점이면 나쁜 쪽(`_SEVERITY` 순)을 고른다 — 좋게 보는 쪽으로 기울지 않게.

측정 도구가 실제 분류기를 부르는 자리는 `test_public_smoke.py` 의 조립 20줄을 그대로 쓰고,
`tests/replay/session.py::replay_session` 에 classifier 클로저를 넘긴다. 발화 간격을 16초로 합성해
발화 하나가 주기 하나가 된다.

## 5. 가짜 모델 — `infra/fake-model/app.py`

```python
CANCEL_WORD = "취소"

def _live_output(payload):
    ...
    if _cancels(batch) and rendered.get("candidates"):
        return _retraction(batch, window)   # target 1, mode CLOSE, RETRACTS + references(window 1)
```

pair 는 모델의 판단이 아니라 배관을 본다. 앞 맥락을 참조한 CLOSE 가 인용 규칙에 안 버려지고 서버
`proposals` 에서 `CLOSED`·`RETRACTED` 로 남는가(`test_취소_발화가_서버에서_철회로_닫힙니다`).

## 6. 데이터셋 — heymoa-ontology `datasets/meetings-retraction-cases-60`

- 씨앗: 실제 `MEETING_TEAM` 세션 8개의 30발화 창 (미커밋 `work/annotation/`)
- 대본: codex 가 브리프(`docs/briefs/app-539-retraction-cases.md`)로 재구성. 우리 분류 프롬프트를 못 봄. 씨앗 문장 복사 0
- 라벨: codex 가 `prompts/label/L2-retraction.md`(우리 어휘를 안 쓰는 표현: 무른다·고친다·반대한다…)로 80건 → 작성자 의도와 59/60 일치, 1건 `ambiguous`
- 카드 `tier: silver` · `evidence: cross_model`. **사람 판정 대기** — 사람이 `p=2` 60건을 훑으면 `human_single`

## 회차

| 판 | 코드 | 프롬프트 | 미발생률 | 남발률 | 적중/미발생/오표적/대상 없음 | 낸 CLOSE | 버려진 CLOSE | 뒤집힘 |
|---|---|---|---|---|---|---|---|---|
| base | `2b44503b` | `91ed71282c25` | 1.00 | 0.00 | 0 / 19 / 0 / 1 | 71 | 68 | 5 |
| rule | `0da093cd` | `c3d7ef06f5fe` | 0.40 | 0.05 | 9 / 8 / 3 / 0 | 78 | 0 | 17 |
| prompt | `6dc69bec` | `4b0ac3a4aa70` | 0.05 | 0.07 | 15 / 1 / 4 / 0 | 89 | 0 | 16 |

읽는 법은 `eval.md`. 원본 JSON 은 `rounds.jsonl`.

## 자기 검정 — 커밋마다 ai-slop 목록으로

| 항목 | 2 도구 | 3 규칙 | 4 프롬프트 | 5 pair | 데이터셋 |
|---|---|---|---|---|---|
| 코드가 이미 말하는 것을 주석으로 반복 | 없음. docstring 은 판정 갈래의 뜻만 | 없음 | — | `CANCEL_WORD` docstring 한 줄(왜) | — |
| 리뷰어에게 말 거는 주석 | 없음 | 표 주석 "APP-539 가 풀었습니다" 는 되돌리는 조건 표시 | — | 없음 | — |
| 타입 체커·린터 사정 | `noqa: S603` 한 줄(subprocess 인자 상수) — 기존 `test_migrations.py` 와 같은 관례 | 없음 | — | 없음 | — |
| 방어 코드 (호출자 세기) | `observe` 의 `result is None` 은 `Cycle.error` 경로가 실제로 만듦. `_is_close` 의 `isinstance(dict)` 는 `Dropped.raw: JsonValue` 라 필요 | `SUPPORTS` 불허는 결정 | — | `rendered.get("candidates")` 는 후보 없는 첫 주기가 실제 경로 | — |
| 구현 하나뿐인 추상화 | 없음. dataclass 셋과 함수 넷 | 없음 | — | 없음 | — |
| 죽은 코드·"나중을 위한" 파라미터 | `Case.ambiguous` 는 읽는 곳이 없다 — 데이터 필드 그대로 옮긴 것. 리뷰에서 지우라면 지운다 | 없음 | — | 없음 | — |
| 광역 재작성 | 없음 | 없음 | 세 줄 + 한 문장 | 없음 | — |
| 파일 하나에 클래스 하나 | `judge.py` 에 `Verdict`·`Observation`·`CaseSummary`·`Summary` 넷 — 한 판정의 부분들이라 같이 둠(파일 머리에 이유) | — | — | — | — |
| 박힌 상수 | `DEFAULT_ROUNDS=5`·`DEFAULT_CONCURRENCY=8` 은 env 인자, `CLOSE_MODE` 는 문법 상수 | — | — | `CANCEL_WORD` 는 가짜 모델의 대본 | 16초 간격은 카드에 이유 |
| docstring 이 시그니처 반복 | `Verdict` 값마다 한 줄 — 갈래의 뜻은 이름만으로 안 읽힘 | — | — | — | — |
| 존댓말 (코드 표면) | ✓ | ✓ | ✓ | ✓ | 브리프·프롬프트는 문서 산문 |
| 단계 범위를 넘은 것 | 없음 | 거짓 문장 삭제를 규칙과 같이 (spec 대로) | 없음 | 없음 | `.gitignore`·hygiene 한 줄씩 |

step.md 의 넷(만든 파일·상수·검증 출력·범위 밖)은 위 커밋 표와 이 표가 답한다.

## 남은 것

- 양성 케이스에서 대상을 맞춘 RETRACT 와 엉뚱한 RETRACT 가 같은 주기에 나면 적중으로만 센다(tester). 측정 정의의 한계로 적어 둔다
- `rounds`·`emitted_close`·`dropped_close` 는 회차 합계다. 표를 읽을 때 주기 수로 착각하지 않게 `eval.md` 머리에 적었다
- 오표적 4. 대본 하나에 결정이 여럿일 때 "그건" 이 어느 것인지. 선별·렌더의 문제라 후속
- 회차 편차. 양성 20 중 16~17 이 뒤집힌다. 다회차 판정의 하네스 공용화(APP-554 후속)와 같은 자리
- 사람 판정. 데이터셋 `p=2` 60건을 사람이 훑으면 `human_single`
- Langfuse `live/context` 재등록. `--check` 가 "갈림" 이고 production 라벨은 병합 뒤에 올린다
- private set re-pin. 프롬프트 해시가 바뀌었다
- 실제 회의 검증. 취소 표본이 2~3건이라 참고로만
