# Live Context 평가

개발 중에는 공개 합성 fixture의 핵심 5개 case만 실제 OpenAI로 확인합니다.

- CREATE: 이견과 별개로 새 ISSUE를 만듭니다.
- CORRECT: 생략된 주어를 이전 문맥에서 복원해 기존 DECISION을 고칩니다.
- RETRACT: 명시적으로 철회한 DECISION을 닫습니다.
- RESOLVE: 답이 나온 QUESTION을 결과와 함께 해결합니다.
- ignore: 단순 맞장구에서 durable 출력을 만들지 않습니다.

이 평가는 실제 OpenAI 호출을 case당 한 번 수행합니다. 로컬 gateway를 실수로 평가하지 않도록 `LLM_BASE_URL`이 설정돼 있으면 실패합니다.

```bash
LLM_API_KEY=<secret> \
uv run pytest tests/evaluation/live_context/test_public_smoke.py \
  -m eval -s --log-cli-level=INFO
```

기본 `uv run pytest`에서는 `eval` marker가 제외되어 비용이 발생하지 않습니다. 이 smoke는 빠른 회귀 확인이며, 비공개 TRAIN/DEV/TEST 품질 gate를 대체하지 않습니다.

대상 classifier는 5회 호출하고 judge는 다섯 결과와 calibration 두 개를 한 요청으로
채점합니다. `LIVE_CONTEXT_PUBLIC_JUDGE`에는 judge 시간과 입력·cache·추론·출력 token을
대상 모델과 분리해 출력합니다. 대상 모델의 호출별 시간·token은
`실시간 classifier 호출` INFO log에서 `run_key`로 확인합니다.
