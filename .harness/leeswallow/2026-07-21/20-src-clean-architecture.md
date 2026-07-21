# 20 그전에 src 부터 clean architecture에 맞는 기반 구조를 잡아봐

> 하네스 v0.4.0 · ad477f8

## 요청

그전에 src 부터 clean architecture에 맞는 기반 구조를 잡아봐

## 응답

`src` 골격 완성. PR #1에 푸시됨.

```
src/heymoa_ai/
├── domain/          entities/  ports/
├── application/     use_cases/
├── infrastructure/
└── presentation/    schemas/chat_events.py   ← 계약의 SSE 이벤트 6종
tests/               unit/ (8 테스트) integration/ e2e/
```

## 빈 패키지만 만들지 않은 이유

`__init__.py` 9개만 만들면 `lint-imports`가 **아무것도 없으니 자동으로 통과한다.** 검증할 수 없는 설정은 죽은 설정이다. 그래서 계약이 이미 완전히 규정한 것 하나 — SSE 이벤트 6종 — 을 실체로 넣었다. `extra="forbid"`라 계약에 없는 필드가 새어나가면 터진다.

## 레이어 규칙이 진짜 깨지는지 확인 (RED → GREEN)

```
domain/entities/__init__.py 에 `import langgraph` 삽입
→ heymoa_ai.domain is not allowed to import langgraph:
     heymoa_ai.domain.entities -> langgraph (l.2)   ✅ 실패
제거 → Contracts: 2 kept, 0 broken                   ✅ 복구
```

## 검증 (전부 실행함)

```
ruff        ok
format      ok
mypy        Success: no issues found in 11 source files   (strict)
lint-imports Contracts: 2 kept, 0 broken
pytest      8 passed
```

## 설계 문서가 남긴 미확인 항목 1개 해소

> import-linter 설정 키 이름 (공식 문서 fetch 실패)

확인됨 — `forbidden` 계약이 외부 패키지를 가리키면 **`include_external_packages = true`가 필수**다. 없으면 통과가 아니라 에러로 죽는다.

## 이름 정정

패키지 `heymoa_agent` → **`heymoa_ai`**. 리포·계약 파일(`heymoa-ai.openapi.yml`)·데이터베이스(`heymoa_ai`)가 전부 heymoa-ai인데 로컬 폴더명만 heymoa-agent였다. 문서 표기도 일괄 맞췄다.

---

남은 APP-69 항목: FastAPI 앱 + `/health`, Alembic, Dockerfile, CI 워크플로. PR 본문에 던진 질문 두 개(Dockerfile 범위 / 빈 패키지 정당성)는 아직 답 없이 가정으로 진행 중이다.
