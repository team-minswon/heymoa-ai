# 11 e2e 테스트 통합 테스트, 유닛 테스트는 전부 가능한가? fastapi를 쓸거라 스펙 문서는 테스트에 붙일수 있는가? 등을 최대한 참고해서 작성해줘(heymoa-server)

> 하네스 v0.2.0 · 커밋 없음

## 요청

e2e 테스트 통합 테스트, 유닛 테스트는 전부 가능한가? fastapi를 쓸거라 스펙 문서는 테스트에 붙일수 있는가? 등을 최대한 참고해서 작성해줘(heymoa-server)

## 응답

## 질문 셋에 대한 답

**1. 유닛·통합·E2E 전부 가능한가 — 예, 전부.**
서버가 실제로 셋 다 CI에서 돌린다(IT 15 · E2E 8 · DocsTest 9). E2E는 브라우저 없이 `RANDOM_PORT` + 실제 Postgres + RestAssured다. 우리는 `httpx.AsyncClient` + 백그라운드 uvicorn으로 같은 층을 만든다.

**2. FastAPI에서 스펙 문서를 테스트에 붙일 수 있나 — 방향이 반대다.**

| | heymoa-server | heymoa-agent |
|---|---|---|
| 스펙 출처 | **테스트가 생성** (restdocs-api-spec) | **손으로 쓴 계약**이 먼저 |
| 강제 지점 | `responseFields` strict — 미문서화 필드 = 실패 (`relaxed*`를 한 번도 안 씀) | ? |

Python에 restdocs 대응물은 **없다.** 유일한 근사치 `pytest-api`는 2022-05 이후 죽었다. 그런데 **contract-first엔 필요도 없다** — 스펙 생성이 아니라 준수 강제가 필요하고, 그건 `schemathesis.validate_response()`가 정확히 해준다. 계약 파일을 로드해서 통합 테스트의 실제 응답을 계약에 대고 깨뜨린다.

**3. 서버에서 안 베낀 것 3개** — 서버의 실제 구멍이다:
- gradle `test` 하나가 유닛부터 컨테이너까지 전부 → "빠른 유닛만" 경로가 없다
- **`openapi3`·`asyncapi validate`가 CI에 없다** — 계약 검증이 사람의 로컬 실행에 의존한다
- 싱글톤 컨테이너 + TRUNCATE가 병렬 실행과 양립 불가

---

## ⚠️ 하나 막혔다 — 네가 결정해야 한다

REST Docs와 **동등한 엄격도**를 얻는 단일 조건은 이거다:

> 계약의 모든 응답 스키마에 `additionalProperties: false`

이게 있어야 "문서화 안 된 필드가 응답에 있으면 테스트 실패"가 성립한다. 없으면 schemathesis는 여분 필드를 그냥 통과시킨다 — restdocs의 핵심 보증이 빠진다.

지금 `heymoa-ai.openapi.yml`에 `additionalProperties`는 **1번 등장하고 그건 `toolCredentials`의 값 타입 선언**이다. 응답 스키마엔 하나도 없다.

**원본이 `../docs/contracts/`에 있어서 이 리포에서 못 고친다.** heymoa-server·heymoa-web도 같은 계약을 쓰니 그쪽에 영향이 간다. 별도 작업으로 빼두고 CHANGELOG v0.3.0에 남겼다 — 계약 리포에서 처리할까?

설계 문서는 214 → **273줄**. 늘어난 59줄이 전부 §3.5~3.7(테스트 3층 · 계약 4층 · SSE 함정)이고 표와 목록이다.
