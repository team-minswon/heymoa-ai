# APP-149 — 실물 임베딩 검색 품질 eval

**목표**: 실물 pgvector + 진짜 `OpenAIEmbeddings`로 "질문이 올바른 노트를 찾는가"를 재는 eval 한 층.

이슈에 "어떻게"가 있어 brainstorming은 건너뛰었다. spec 대신 이 plan 하나만 둔다 —
바꾸는 것이 테스트 2개와 데이터 1개라 설계 문서를 둘로 나눌 것이 없다.

## 무엇이 바뀌나

```mermaid
flowchart LR
    subgraph 지금["지금 — 검색 품질이 안 걸린다"]
        i1[integration/test_embeddings] --> f1["_FakeEmbeddings<br/>차원만 맞는 벡터"]
        i2[eval/test_chat_quality] --> f2["_FakeStore<br/>미리 심은 hit"]
        f1 -.의미 검색 미검증.-> x[깨져도 초록]
        f2 -.pgvector 우회.-> x
    end
    subgraph 바뀜["더함 — eval/test_retrieval_quality"]
        d[골든 노트셋 `retrieval_data/`] --> e["실물 `build_embeddings` + pgvector"]
        e ==hit@1 임계==> ok[검색 회귀가 걸린다]
        e ==note_ids 경계==> ok
    end
```

## 정한 것

| 무엇 | 어떻게 | 왜 |
|---|---|---|
| 데이터 자리 | `tests/eval/retrieval_data/*.json` | `chat_data`와 섞으면 `CHAT_CASES` glob에 빨려 들어간다 |
| 한 파일의 단위 | 워크스페이스 하나 (노트 여러 개 + 질문들) | 검색은 "여러 노트 중 어느 것"을 재는 것이라 노트 하나로는 못 잰다 |
| 지표 | hit@1 비율 ≥ 0.75 하나 | 비결정적이라 100%는 못 박지 않는다. MRR은 안 넣는다 — 지표 둘이면 어느 쪽으로 떨어졌는지만 늘고 판단은 안 는다 |
| 노트 본문 | 주제는 다르되 **어휘는 일부러 겹친다** (예산·롤백·면접) | 주제가 뚜렷하면 무엇을 심어도 통과한다. spike가 4/4였던 건 노트가 너무 달라서다 |
| 경계 | 워크스페이스 **밖** 노트를 같은 DB에 심는다 | `note_ids` 필터가 빠지면 밖 노트가 top-1을 뺏는 상황이 실제로 만들어져야 잡힌다 |
| DB | `tests/conftest.py`의 `schema` fixture 재사용 | eval 전용 컨테이너를 또 띄울 이유가 없다 |

## 파일

- 만들기: `tests/eval/retrieval_data/mixed-workspace.json` — 노트 6 + 밖 노트 1 + 질문 8
- 만들기: `tests/eval/test_retrieval_quality.py` — 적재 fixture(session) + 테스트 2개
- 고치기: `tests/eval/README.md` — 검색 eval 실행 조건(docker 필요) 한 단락

## 순서

1. 데이터 JSON → 2. 적재 fixture + hit@1 테스트 → 3. 경계 테스트 → 4. README

각 단계 뒤 `uv run ruff check . && uv run mypy`, 마지막에 `uv run pytest -m eval -k retrieval`
(과금 — 한 번만) 과 `uv run pytest`(회귀 없음 확인, 두 번).

## 되돌리는 조건

- 임계값이 자꾸 흔들려 hit@1 0.75도 못 넘으면 → 임계를 낮추지 말고 청킹·임베딩 모델을 본다
- 생성 품질(faithfulness)까지 재고 싶어지면 → APP-150(ragas)이 그 자리다. 여기 얹지 않는다
