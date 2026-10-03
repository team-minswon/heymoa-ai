# 일반 DB 풀을 5 + 10 으로

APP-845 의 4 + 12(최대 16)를 SQLAlchemy 기본값 5 + 10(최대 15)으로 바꾼다. 시험에서 연결은 최대 8, 풀 대기 0 이라 키울 근거가 없다.

| 단계 | 내용 | 판정 |
|---|---|---|
| 1 | `heymoa.yml`·`infra/policies/pair.yml` 의 `pool_size` 5·`max_overflow` 10, 시험·문서 숫자 | 정책 시험, 태스크당 예산 20 안(15 + checkpoint 2) |
