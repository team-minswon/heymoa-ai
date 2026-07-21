# 16 일단 linear issue 확인해봐

> 하네스 v0.3.0 · 1f0f54d

## 요청

일단 linear issue 확인해봐

## 응답

Linear 붙었다. `heymoa-ai` 라벨 이슈 6개.

| 이슈 | 제목 | 상태 | 우선순위 | 스펙 대응 |
|---|---|---|---|---|
| APP-66 | 통신 계약 문서 작성 | **Done** | Urgent | C1 |
| **APP-69** | **heymoa-ai 프로젝트 스캐폴드 (FastAPI + heymoa_ai DB)** | **Todo** | High | **A1** |
| APP-75 | 분석 파이프라인 | Backlog | High | A2 |
| APP-76 | agent 채팅 루프 (SSE + checkpointer) | Backlog | Medium | A4 |
| APP-78 | 전사 임베딩 적재 (pgvector) | Backlog | Low | A3 |
| APP-79 | agent 도구 실행 (Linear/GitHub) | Backlog | Medium | A5 |

## 설계와 어긋난 것 하나 — 고쳐야 한다

내 설계 문서는 "**blocked-by 관계**가 전부 해소된 이슈만 착수"라고 썼는데, **실제로는 관계를 안 쓴다.** APP-69의 stateHistory를 보면:

```
APP-66 완료  07:04:31
APP-69 Backlog → Todo  07:04:41   ← 10초 뒤
```

사람이 **상태 전이로 블록 해제를 표현**하고 있다. 그래서 규칙은 이게 맞다:

> label `heymoa-ai` + status **Todo** = 착수 가능. Backlog = 아직 막힘. 

지금 Todo는 **APP-69 하나뿐**이고, 이건 내가 예측한 "첫 라운드는 무조건 1개"와 일치한다.

## 브랜치명도 어긋난다

Linear가 주는 이름: `feature/app-69-heymoa-ai-프로젝트-스캐폴드-fastapi-heymoa_ai-db` — **한글이 그대로 들어간다.** 우리가 채택한 서버 형식(`feat/33/developer-console-query-api-design`)과 다르다. 서버 형식으로 가면 `feat/69/fastapi-scaffold`.

## APP-69 성공 기준 (원문)

```
- [ ] 컨테이너 기동
- [ ] 마이그레이션 적용
- [ ] /health 200
```

내가 계속 "Postgres·LLM 없이 뜨는 것"으로 잡으려 했는데 **이슈는 컨테이너 + Alembic 마이그레이션까지 요구한다.** 범위가 내 예상보다 넓다. 스펙에 "어떻게"가 없으니 §4.3 판정 규칙상 `writing-plans` 직행 대상이다.

---

다음 셋 중 뭐부터?
1. 설계 문서의 이슈 선택 규칙을 `status=Todo`로 수정 (+ 브랜치명 예시)
2. 아까 중단한 push
3. APP-69 착수 — `feat/69/fastapi-scaffold` worktree + writing-plans
