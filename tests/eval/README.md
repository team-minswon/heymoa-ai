# tests/eval — 아직 비어 있다

LLM 출력의 품질을 재는 자리. 유닛·통합 테스트와 성격이 다르다.

| | 무엇을 재나 | 결과 |
|---|---|---|
| `tests/unit`·`integration`·`e2e` | 코드가 명세대로 도는가 | 통과 / 실패 |
| `tests/eval` | 출력이 충분히 좋은가 | 점수 + 하한선 |

여기 들어갈 테스트는 **돈이 들고 느리고 결정적이지 않다.** 그래서 `-m eval`로 격리했고
`pyproject.toml`의 `addopts`가 기본 실행에서 뺀다. 돌리려면 명시해야 한다.

```bash
uv run pytest -m eval
```

자리만 먼저 잡은 이유 — 평가는 나중에 붙이는 층이 아니라 처음부터 있어야 하는 층인데,
나중에 끼워넣으려면 pytest 설정과 CI 게이트를 다시 짜야 한다.

무엇을 언제 넣을지는 [`docs/roadmap.md`](../../docs/roadmap.md).
