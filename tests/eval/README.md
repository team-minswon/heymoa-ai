# tests/eval — 출력이 충분히 좋은가

| | 무엇을 재나 | 결과 |
|---|---|---|
| `tests/unit`·`integration`·`e2e` | 코드가 명세대로 도는가 | 통과 / 실패 |
| `tests/eval` | 출력이 충분히 좋은가 | 통과 / 실패 (하한선) |

돈이 들고 느리고 결정적이지 않다. `-m eval`로 격리했고 `pyproject.toml`의 `addopts`가
기본 실행에서 뺀다. `OPENAI_API_KEY`가 없으면 통째로 건너뛴다.

```bash
uv run pytest -m eval
```

Langfuse 환경은 실사용과 분리한다. 안 나누면 평가 실행이 실사용 trace에 섞여서
나중에 못 가른다.

```bash
LANGFUSE_ENVIRONMENT=eval uv run pytest -m eval
```

## 검색 품질은 실물 pgvector로 잰다

`test_retrieval_quality.py`만 **가짜 임베딩을 안 쓴다.** 나머지는 전부 대역이다 —
`integration/test_embeddings`는 차원만 맞는 벡터라 멱등성만 보고, `test_chat_quality`는
`_FakeStore`로 pgvector를 우회한다. 그래서 청킹·임베딩·코사인 검색이 깨져도 안 걸렸다.

`retrieval_data/*.json` 한 파일이 워크스페이스 하나다 — 노트 여러 개와 (질문 → 기대 노트).
**노트는 주제가 다르되 어휘가 겹친다**(예산·롤백·면접). 주제까지 뚜렷하면 무엇을 심어도 맞혀서
아무것도 재지 못한다. `outsideNotes`는 같은 DB에 심되 워크스페이스 밖이라, `note_ids` 필터가
빠지면 그 노트가 답을 뺏는 상황이 실제로 만들어진다.

`OPENAI_API_KEY` 외에 **docker가 필요하다** (`schema` fixture가 pgvector를 띄운다).

```bash
uv run pytest -m eval -k retrieval
```

지표는 top-1 정확도(hit@1) 하나이고 하한은 0.75다. 실물 검색이라 매번 같지 않다 —
100%로 못 박으면 모델이 조금만 흔들려도 빨개진다. 첫 실행은 8문항 중 7개(0.875)였고,
빗나간 하나는 "면접은 몇 라운드로 보나요?"가 배포 노트에 밀린 것이다. **질문을 쉽게 고치지
않는다** — 그게 실제 검색의 한계이고, 임계에 여유를 둔 이유다.

## 골든 데이터셋

`data/*.json` 한 파일이 회의 하나다. 전부 **합성**이다 — 실제 녹취를 넣지 마라.

```json
{
  "name": "...", "why": "이 케이스가 무엇을 노리는가",
  "language": "ko", "participants": ["민수"],
  "segments": [["민수", "..."], [null, "화자를 모르는 발화"]],
  "expect": { "action_items": "empty", "unknown_names": ["철수"] }
}
```

기대값은 정답 문장이 아니라 **검증 가능한 명제**로 적는다. LLM은 같은 입력에 매번 다른
문장을 주기 때문에 "이 문장이 나와야 한다"는 검사는 통과할 수가 없다.

| 키 | 검사 |
|---|---|
| `action_items` | `present`면 `min_action_lines` 이상, `empty`면 빈 문자열이어야 한다 |
| `must_mention` | 본론의 핵심어. 하나라도 빠지면 실패. `["rollback", "롤백"]`처럼 배열로 쓰면 그중 하나만 있으면 된다 |
| `must_not_mention` | 잡담 소재. 요약에 올라오면 실패 |
| `insights_must_mention` | 회의에서 내려진 결정. 인사이트에 없으면 실패 |
| `unknown_names` | 전사에 없는 이름. 등장하면 환각이다 |
| `must_not_own` | 이름만 언급되고 회의에는 없던 사람. 할 일의 담당자가 되면 실패 |

케이스를 추가할 땐 **이 규칙들이 실제로 실패할 수 있는** 전사를 쓴다. 짧고 깨끗한 전사는
무엇을 넣어도 통과해서 아무것도 재지 못한다.

전략과 한계는 [`docs/llmops/eval.md`](../../docs/llmops/eval.md).
