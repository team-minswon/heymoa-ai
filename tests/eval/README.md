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

LangSmith 프로젝트는 실사용과 분리한다. 안 나누면 평가 실행이 실사용 trace에 섞여서
나중에 못 가른다.

```bash
LANGSMITH_PROJECT=heymoa-ai-eval uv run pytest -m eval
```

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
