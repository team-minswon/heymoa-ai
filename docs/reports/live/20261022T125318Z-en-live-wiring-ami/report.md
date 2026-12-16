# en-live-wiring-ami 연구 보고서 (해석됨)

- 질문: 기록 없음
- 판정선: 기록 없음
- 유형·변수: probe · prompt
- 시각: 2026-10-22T12:53:18.531447+00:00 ~ 2026-10-22T12:55:19.953235+00:00
- 코드 커밋: 26c1e3e5d5b59839f6ec8ab41f9b81b8d9e83997
- 프롬프트 지문: {"ko-prompts": {"live/context": "1a7f65a57d99eda2c380e7a3dfcdf74f6e08e82a999aed08a512bbd755fa1669", "live/precision": "5f2b81fa214fdf958ac38721e2c454e87419607fee4fdcc76f19d0c1f9caf2ac"}}
- 프롬프트 원천: {"ko-prompts": {"live/context": "file:context-ko.md", "live/precision": "file:precision-ko.md"}}
- 정책 지문: {"ko-prompts": "b9378cd8797c3ecf0ac91e0a38cd9c82f785c13d2917f7cce3c3d4eea46db42a"}
- 판정자: google/gemini-2.5-flash · 검증 안 함

## 실험군과 데이터셋

| 조건 | 덮어쓰기 | 모델 설정 | 제품 대응 |
|---|---|---|---|
| ko-prompts | 배포 그대로 | [{"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/workspace", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/heymoa", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "web/search", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/context", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/precision", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/assignments", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/deletion-reconnection", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "agenda/settle", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "live/relate_inline", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "live/agenda_close", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "agenda/settle", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-prose", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "meeting/meeting-overview", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-candidate", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-verify", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-chain", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-pairs", "providers": []}] | 선언된 차이 |

- 데이터셋: `ami-en-live-gold-tune-28` · 28 meeting · silver · CC BY 4.0
- 출처: AMI Meeting Corpus AMI Manual Annotations 1.7 (2014-06-16). CC BY 4.0 이라 쓸 때 출처를 밝힙니다. 원천: http://corpus.amiproject.org/
- 재배포: 가능
- 표본 언어: en
- 표본 수: 기대 1 · 나옴 1 · 실패 0 · 못 돎 0
- 읽은 자리: store
- 데이터셋 지문: 79444a916b17f459165e83d5b25f7b284b2663002fe896b782cd9c5eff4e8ffe
- 표본 분할: tune · 케이스 목록 지문 61b24ac6c3eec5b90ab8999722fe9e10552d283ff63a6ee29c799f080d85f9a8

## 지표 정의

구간 파일 `bands-initial.yaml`. 층 0 은 구조, 1 은 규칙, 2 는 판정자입니다.

| 지표 | 층 | 단위 | 좋은 쪽 | 양호 | 불량 | 기준 | 출처 |
|---|---|---|---|---|---|---|---|
| 실패율 | 0 | 케이스 | 낮을수록 | 0.02 | 0.05 | 값 | ontology v090 사전등록의 무효 조건(호출 실패율 5% 초과) |
| 케이스당 비용 | 0 | 케이스 | 낮을수록 | 1.0 | 1.5 | 배수 | 초기값. 기준선의 1.5배 초과면 불량 |
| 케이스당 입력 토큰 | 0 | 케이스 | 낮을수록 | 1.2 | 1.5 | 배수 | 초기값. 기준선 +20% 까지 양호 |
| 캐시 읽기 비율 | 0 | 토큰 | 높을수록 | 0.6 | 0.2 | 값 | APP-517 실측 81.9% |
| 판정자 비용 | 0 | 실행 | — | — | — | — | 구간 없음 |
| 결측 건수 | 0 | 케이스 | — | — | — | — | 구간 없음 |
| 채택률 | 2 | 판정 단위 | 높을수록 | 0.7 | 0.5 | 값 | 초기값 |
| 등급 평균 | 2 | 판정 단위 | 높을수록 | 4.0 | 3.0 | 값 | 초기값 |
| 폐기율 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 헛것률 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값. 규칙 층 UNGROUNDED_CEILING 과 같은 자리를 등급으로 다시 잰 것 |
| 오귀속률 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 종류 오류율 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 안 이음률 | 2 | 배치 | — | — | — | — | 구간 없음 |
| 안 고침률 | 2 | 배치 | — | — | — | — | 구간 없음 |
| 놓침률 | 2 | 참조 명제 | — | — | — | — | 구간 없음 |
| 실시간 cycle 지연 p95 | 0 | ms | — | — | — | — | 구간 없음 |
| 원장 위반률 | 1 | 모델 출력 | 낮을수록 | 0.02 | 0.1 | 값 | 초기값 |
| 규칙 통과 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 위반 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 미적용 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 판정자 몫 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 분해 실패 수 | 2 | 산출 | — | — | — | — | 구간 없음 |
| 주장 헛것률 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 인용이 뒷받침함 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 근거 없음 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 전사와 모순 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 인용 정확도 | 2 | 인용이 있는 주장 | — | — | — | — | 구간 없음 |
| 핵심 회수율 | 2 | 회의 | — | — | — | — | 구간 없음 |
| 전체 회수율 | 2 | 회의 | — | — | — | — | 구간 없음 |
| 핵심 회수율(천장 대비) | 2 | 회의 | — | — | — | — | 구간 없음 |
| 핵심 일부 담김 | 2 | 회의 | — | — | — | — | 구간 없음 |
| 틀린 명제 비율 | 2 | 회의 | — | — | — | — | 구간 없음 |
| 종류 일치 | 2 | 회의 | — | — | — | — | 구간 없음 |

## 관측

| 지표 | 값 | 판정 | 분모 | 제외 | 결측 | 사유 |
|---|---|---|---|---|---|---|
| 실패율 | 0 | 표본 부족 | 1 | 0 | 0 | — |
| 케이스당 비용 | 0.008016 | 기준선 없음 | 1 | 0 | 0 | — |
| 케이스당 입력 토큰 | 9.59e+04 | 기준선 없음 | 1 | 0 | 0 | — |
| 캐시 읽기 비율 | 0.7826 | 표본 부족 | 95897 | 0 | 0 | — |
| 판정자 비용 | 0.02418 | 구간 없음 | 1 | 0 | 0 | — |
| 결측 건수 | 0 | 구간 없음 | 1 | 0 | 0 | — |
| 안 이음률 | — | 결측 | 0 | 0 | 0 | 명제가 배치 사이에 안 쌓이는 스모크 adapter 라 셀 수 없음 |
| 안 고침률 | — | 결측 | 0 | 0 | 0 | 명제가 배치 사이에 안 쌓이는 스모크 adapter 라 셀 수 없음 |
| 놓침률 | — | 결측 | 0 | 0 | 0 | 참조 명제 없음 |
| 실시간 cycle 지연 p95 | — | 결측 | 0 | 0 | 0 | 기록에 지연 표본이 없음(adapter 가 남기지 않음) |
| 원장 위반률 | 0 | 표본 부족 | 12 | 0 | 0 | — |
| 규칙 통과 수 | 0 | 구간 없음 | 1 | 0 | 0 | — |
| 규칙 위반 수 | 0 | 구간 없음 | 1 | 0 | 0 | — |
| 규칙 미적용 수 | 1 | 구간 없음 | 1 | 0 | 0 | — |
| 규칙 판정자 몫 수 | 0 | 구간 없음 | 1 | 0 | 0 | — |
| 분해 실패 수 | 0 | 구간 없음 | 9 | 0 | 0 | — |
| 주장 헛것률 | 0.04 | 구간 없음 | 25 | 0 | 0 | — |
| 주장 라벨 비율: 인용이 뒷받침함 | 0.96 | 구간 없음 | 25 | 0 | 0 | — |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 0 | 구간 없음 | 25 | 0 | 0 | — |
| 주장 라벨 비율: 근거 없음 | 0.04 | 구간 없음 | 25 | 0 | 0 | — |
| 주장 라벨 비율: 전사와 모순 | 0 | 구간 없음 | 25 | 0 | 0 | — |
| 인용 정확도 | 1 | 구간 없음 | 24 | 1 | 0 | — |
| 핵심 회수율 | 0.25 | 구간 없음 | 4 | 0 | 0 | — |
| 전체 회수율 | 0.6 | 구간 없음 | 15 | 0 | 0 | — |
| 핵심 회수율(천장 대비) | 0.3289 | 구간 없음 | 4 | 0 | 0 | — |
| 핵심 일부 담김 | 0.75 | 구간 없음 | 4 | 0 | 0 | — |
| 틀린 명제 비율 | 0 | 구간 없음 | 12 | 0 | 0 | — |
| 종류 일치 | 1 | 구간 없음 | 9 | 0 | 0 | — |

- 케이스 실패 0 · 못 돈 케이스 0 · 카세트 없음 0
- 주장 라벨 분포: 주장 라벨 비율: 인용이 뒷받침함 0.96, 주장 라벨 비율: 전사 다른 곳이 뒷받침함 0, 주장 라벨 비율: 근거 없음 0.04, 주장 라벨 비율: 전사와 모순 0
- 규칙 층: 규칙 통과 수 0, 규칙 위반 수 0, 규칙 미적용 수 1, 규칙 판정자 몫 수 0

| 조건 | 5 | 4 | 3 | 2 | 1 | 결측 |
|---|---|---|---|---|---|---|
| ko-prompts | 17 | 0 | 0 | 1 | 2 | 0 |

| 조건 | 고칠 곳 | 건수 |
|---|---|---|
| ko-prompts | 근거 | 1 |
| ko-prompts | 대상 | 2 |
| ko-prompts | 없음 | 17 |

## 결과물

- 후보 결과 폴더 지문: `c26bce7118b031ec109068f4c291071a5c6c87ed0e156c386f0d75b245e1fa29`

### ko-prompts · ES2003a · batch-109-114 · 등급 5

````text
- CREATE DECISION: 제품은 손의 형태에 더 잘 맞도록 곡선형의 생체모방 형태로 디자인한다. (evidence: [{"role": "SUPPORTS", "utterance": {"segment_id": "2MNGD5X9H7AJH", "sequence": 109, "started_at_ms": 436000, "text": "A curve, mm-hmm. Something sort of sort of sl slightly sort of biomorphic in form, uh which it would need to be to sort of conform to the shape of the hand more efficiently anyway."}}, {"role": "SUPPORTS", "utterance": {"segment_id": "0SJR3PTCGQ425", "sequence": 110, "started_at_ms": 440000, "text": "Okay. That's definitely something that we should be able to do quite easily."}}, {"role": "REFERENCES", "utterance": {"segment_id": "22TY8W94XRSG1", "sequence": 104, "started_at_ms": 416000, "text": "Mm-hmm. The other key feature that uh that would be a good idea built into it is t is is to make something you know fairly sort of ergonomic, something that just fits fits as comfortably as possible into the hand. But of course, uh al al also allows for the possibility of a more sort of"}}])
- CREATE ACTION_ITEM: 회의에서 정리한 내용을 작성해 모두에게 보낸다. (evidence: [{"role": "SUPPORTS", "utterance": {"segment_id": "10JJ3DHZGKD1Y", "sequence": 112, "started_at_ms": 448000, "text": "I'd say we finish this one up, we get started, I'll get in, I'll write up what we've um kind of quickly done, and I'll get that out to everybody."}}])
Outputs dropped for breaking the contract: 0

판정 이유: All extractions are correct and complete.
````

### ko-prompts · ES2003a · batch-103-108 · 등급 2

````text
no changes
Outputs dropped for breaking the contract: 0

판정 이유: The classification is missing a proposed classification for an easy navigation used as a joystick as well.
````

### ko-prompts · ES2003a · batch-1-6 · 등급 1

````text
no changes
Outputs dropped for breaking the contract: 0

판정 이유: The output completely missed extracting the name "Adam Duguid" and "Ebenezer Ademesoye" mentioned in the conversation.
````

## 해석

주의 구간에 든 지표가 없습니다.

## 판정자 검증

판정자를 검증하지 않았습니다.

## 재현

- 보고서 다시 만들기: `uv run python -m benchmarks publish e001-en-live-wiring-ami-2026-10-22-live`
- 산출 재생: `uv run python -m benchmarks run e001-en-live-wiring-ami-2026-10-22-live/definition.yaml --mode replay`
- 제품 비용: 실비 0.008015800 · 추정 0.01603160
- 판정자 비용: 실비 0.02418063 · 추정 0.043525134
- 제품 응답 모델: openai/gpt-6-luna ()
- 판정자 응답 모델: google/gemini-2.5-flash (Google AI Studio)
- 원격 보관: `heymoa-prod-benchmarks-110080810555` · 올린 시각 2026-10-22T12:59:07.812499+00:00 · 못 올린 키 0건

| 키 | 객체 버전 |
|---|---|
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/claims.jsonl | FBpYQ6VqjYBDGNslNwJuwkQpNp9pQkPl |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/definition.yaml | J0NIoWwC.jtUG1951ZIszL5sY72sAOwJ |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/grades.jsonl | gztybkFwmGvdDcwwFdFQfGLHbgZW7WZk |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/grading.json | UMTfwKTWpi8WEIiwDjgoMif4Rc4Is.Sv |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/01566b700f143116446567b54a14d9a72223ffcb3ddaa11d29a55b7703da631e.json | 8ZjNq7KGHKxNIxubr.KUXNYT2mlXjvzq |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/01e9de017f4853a2a49f5049109fd24074a4f2067d468fc9f899d6b12a408121.json | 8tbSIvNrBRUzKpPqalWoOfiPSjkLH.nG |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/02883ad46d81bde59904145395a18a6d147f9d9ab5e01fe779d80d4136601034.json | 6f8yhod76dDs5Jd_0xA6SoXpOgEEfndz |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/07ef4c48b0026c45791c53ed28391912b5ba24a9f35cedc6792f8640e447d48e.json | LjWaRaS_CvHjslQ95dlDSulG3BrMT0Y7 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/0c8150f9bfe24ccd40e7f50fbae40bd7896b986152209e74e7f3220ecaccaff4.json | 3WrsJwN0NZ9pFikDEmFHfYfsFGsTYNSS |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/12638a499fb2802f49890aa44c49a6ff602e562fcc44bbdfe977c555ba7a03d9.json | ZniG4lvv1LKwHaDTU8ZcjCL06r_va5A9 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/13397f49f03c040f76455951f8e8a769436c292eec8cb2f358c0ce457dd26d3c.json | RGB2PBzdYUPOlxAeI.EJ2xblowmNzQhV |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/165d6ecb54c56190c1a7d4346b75e92f16b6f21272993a521b3e77859e7b5250.json | 0x3.6gA111mA.7sELkcSXtZUbmIhupcF |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/189cbbacb263759f0d01ef866667b46a41f8522c0726ab69827a8b5ebf426628.json | NLLdAt8Dd7m_J4P8Uu4.y_CE_GA1vGRf |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/1979ed360996f3aaf3f823d8ccfdd5bb269e99f57466c4ea65183ae1922a7d54.json | CsydNazrxGLH2aLKTCJ3bZ1yVdG.poSj |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/1d83159e68c70b380db8ac43a4c8ba8fc07fa1c831173485b27213fdda1ed009.json | jFXUHfnTgRDspum4s5IBxNa7FsiLEh2s |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/25d1c2f54d6796054a32a8d785778a962b29e7e88e60a6e4f5312cf523b35808.json | jj_e2xjOsKwuPOYh_reiV1dxvUb9yfnM |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/28fccdb5e1fb668019ef7fdaa281bf0ed576efeeaaeb389012e3174362e640de.json | e_rrpFvwXFLARaYCJy7kZq0hPG0LgEWI |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/3239c0556f6bca00d1c6d61d80d5f83b828d9f48358fd758af7193d8a69789b0.json | shj7ReoWu2cqTTLCHfivDsH2XqttiqPJ |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/32786ad5053a324f51cf54cbc45604c822c1108ae0de68ee983b7eb40f51fc81.json | 6Bfen.yGOfpJYbZBokz_BLTwcUjKKMSs |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/35cdc9bb7fc68edd416f520b2819b5666909bd9f380c97c9374ea0a4c9bcdca0.json | xF_44LsuxD54sUWV6LBtwM2omVFfVBiC |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/360baaa2447ac331a44d67057bc640257d6f30d62a6233f1849c63f3bf33059c.json | 4l7WBv835QPzshDTJ3_5pCyt_ydmKHJt |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/3ac0e32bb5881b98ff8e9ac3ddfb2aad954fa80724e09f309cc31eff4f48c0c3.json | EbsFtYqKkCmU87ZXxNmpyoIhEOxSrm18 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/438887c99dd3404104ef7aafd7fca1a0eaa6aab399784b21bded545cca681e29.json | ybMr4I5tcQTWfFuZXSu7NVdBXk01R9PO |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/441a5f2c2642973884a167f371756128a62b20a3fb6f3129159a4bbda24dbd7c.json | y4I5fbnFCUT.SYt8kNsQ8HaDZo0R4zfG |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/49cdb3a11c744555fbedee640c258bd6569b7fad107a45fc656a1d243a3de770.json | yqai0ecbemh0BmFFYMbvjDZ2jyjXCBHo |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/4a2c978101c04029421b662ab24775bb37b347f16017fe0f8bd5fd6d9aba73bb.json | BUBGoTSgKUp4yGQaVVXLvqr1ZDOQyYpn |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/4fc03d323058fe2a4e4135f6efcd59b411810b94cd8e94415572687edb7a7c61.json | PwZy_SPkZ9.gCyK3QPGrh.v01O8ehCwN |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/5599985f5082e88d1196d3a100b446b9d0042a0eef56ceb5c3742dbf8f5581ad.json | .NhAtZVZYvJMRgrrWejyr0WmCiSxgVIy |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/5cc277a27d0d37becd25925c7d80b4db1a49262193e88a7556bfe82f6c44a3c0.json | r0lTylPL1y3NjZTbb_yn_QH.LN.caPIS |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/5f70c42fc5f8b9c639e26367f02bbe52084bae2bbc36e9803b1bbba88d4cdeb7.json | 7E3Hn.BlzKAEgif_EhywX5cSUCOKgrsU |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/6539cd43be262288c2dd9adea37a62c8551fc83f5dc85700a731583131d18792.json | HvUDnzlfQT4DIwydCE9kBdPkHD13mv_c |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/65a47b25bee366fa74253ac2fdf5102e6db3101ca8051707b315af863e4c4f2e.json | tVecI2U8YOnWmwPd6Z_EqR3lt2qf9WIN |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/69b1f4696736c570ab7efc7be091e189d7a6065c26f579a262e3ed5cef4a7457.json | 0alyqO4EliXPWg5QcW9HgLp7EWeAUIZz |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/6b45dadfdac892f20503d303cd83eeebf947b727b6b7d841a3bb7195f28e18c8.json | UiGYQqb.tbFObLZ1cM3dgZcTyyqhlh.0 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/7405e7f6d9a79ba18d9352d4cd606fd90f1dfbb5f6eae9c4b3728ae183ea15ff.json | vJZXxCR.8uwl6.62037dvdlU3EpSpRZg |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/7963908217c238d219e92a6f597c5aeae82d16d873bbf067f15e26f04f9ab1b8.json | c37jMy_f3HDiSFXXgMaUhbtoTdY_cCay |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/79f02b777016b8d727d90826309cd73fe2ed7db39dff13254148ead16759b32b.json | JzOAFoXu6BARnFLBSfcRITpzZ4XkeAGB |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/7a370da59f09adec1c79792d2ae02d3a658386f3c88c2edfa26338469aba3fd7.json | 7CmB32Kzh_GVdyA8MiVfw3VPQspOBTWL |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/7a45a286219192227f8d343ec0993137bde69c805018db5226f3b9cffb0a10a3.json | .bf7HqIZ09sbQfKZvwg9NWQ5qH8_wV6W |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/7e72ee9fc2165e2801bb8a245ad22b4637841f36ceaca696a0e38c1b34bd3b61.json | KwyoZ5S1xWhP0.QPGOidpfkHyXFlsqS9 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/7ff7d4974d305cac412371a4a64660e1a885595cec98f2bc3dc4700760a279d8.json | 94XMusm0fOFQ_o0tykm4O7Z9Nt8DDgZm |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/815b2c08241724a25dc7b1bf4b79fa75dd614cc871c70d26a5b1869d762a1d8c.json | _QFRC.HkVSxYclUiz4pIhEKTw8tdQgaF |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/855a9776eaab14e7e5471d3e039148eee7bc237ae2d670861267c04880d9945f.json | VRZo3SJmIMEeTU2knGXqmD5odpBWJVJ1 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/8605dae5a1bc26c0db1499c7d98a561cb283af2355d9c74290c31015d5517448.json | l0.zRAl.ALDCWJy1SssCpBrsXUxlJXJi |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/87399faba2accc08505b69ef69505ab6b33c819a242c0eea089a3ef5b4829fea.json | txhs2KM5nGPwkkH58Zc5b_tEw5CoVsSg |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/888af128771fd1969cf2afc758ed1d860b16dea9331d724adceedc2de0b9b5e2.json | npAJ8CdkFkwuz5AFRhwSOqo8u27J7q_S |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/88cf2f8f0413f9438c9411c193e6361897672e8620b3432ac41cc6ac36a947a9.json | 6U.on.5hHWZjdZxfr7cM4a34at6U7iz0 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/8c8b650dc6bf46e24e69fccd872f65f8750d0ab2fe1e48a93a30fc86dd89827a.json | iGi6OGnpa_etwiHr.hKfaS8jl7Hi5P_s |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/910d3ec67459778998691dcfc516bcc8dc2888f6385c84704fd45ca8df32b882.json | JiN0V26HEI4zVIEW4DmQSUHtHVL3KbF4 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/9766c274a399f6c0e70c88ea43049b9fc8005f96c5fe207745cff6d62414be1a.json | yUj.CwtMl3VW8nKd2NoSSblAwleDNovx |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/9b3220ad7bc6f00d6e55fd27c7701437b94e2682237e6be2ad81b98bbb63f247.json | uEnl7KdtRtEh0STKyN8nyH6nQ4JWfm7_ |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/9cb869238bcbe83f06b49c27d30cac0628a1690f451f962d9529550d41ca9087.json | NwroLmw9gF59x19.rzIkfvNxnfhfZ92x |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/a024435d3077efddf05e9e309457038b1c02dcbd595ac4061339524b5765bb7b.json | 1kbRWHllmZoY3KozyGuoo_JjO_q946g3 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/a83cdc80f8d0135d08a15c58d53df7fae8d99a47bfcc5bf69b8ea5c49bf0fa09.json | ZBomBOWoduj1rqpSigmr6FjMmimFsNaQ |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/ac95f321b71e1a42fcd2e3e1bd6d76b2ce94c8ee9c8ec3677e13eaadf8c32cfe.json | F7Jqu2PPaQ_5AvsqAZtw_vumcCg0Tw25 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/b75446a4ce16aca70ba4f778a44b4824d9c215d7aec8dc16adefe642adf348ef.json | 80Z7k8CKU4nQwNNps8o0UPrqzUGcmzuP |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/bbcb3ba878eab9cc69ef333e533bcfbbfb701995573ae4dc69fe9ea273a3218b.json | DziFDIp59fX8A79v6gFN5kPmkC5ZuJ6i |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/c043ab9565371cafc233d4153654ab274f9b85a150b467439c57ad246a248529.json | HSpD65aSmo4OQeMclShu0GLVVwkvoH7b |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/c2c3f85dfbd5c08fb7fe47120de2eec2a6f8d209bf66de8a700b13fd6f5efaf9.json | Xv1Ujhw1_KnyqTem7qyNdjPd9WXKL1yS |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/c666ba0ad081426c676e8f033303a0fa22eb0d2be214ddd513e65ed859965083.json | k.2EqtUacGPTSkFIs3wSg2zfb8Qwy0Af |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/d3c60153b19f23df7e73865018543a72ec0ff3d07281baa650d1ce1ad5a25bb8.json | lSWX7YzG.lw4HMiU47IfHE4Alfv3Y3IW |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/e8953842cd63484e16f295b7705979e9180487cafc44d2dde0503f7052880e78.json | bEZpURZ2.kPr1MgY6rjJ11a6gA7Rpd9B |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/e9cc6ed16e85770c7bfb7da7f08c733661ffbd5592d49ca94fa5daebd044511c.json | dNa4DqWfm2rg4oexBnluS7fsqscQLa8y |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/ed1b43349b935ed0758dbb41305803ca8fa1c826ef649b77236a0d380a40b33b.json | ZXPM7NIBPETFczhcRSLPKIzo9uBVuzll |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/edff71e897a767b0720653afe25ee78ed4a0f44bbd379e5fa5ed9027cd470520.json | .9YAdQWrKV...Xzyr1i18V9XbBPWxMX5 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/f0787ea3de2a1d0e72fa28ee67284939134013ab694fa896225de127c5f5dfd0.json | quqnLzPrYT_6ogUXbvWr2bEC9huNEgaf |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/f638d2b4727e86910098233a9be93de0d8f6e85aede1761d44f2b2a8e3074ff7.json | xjypBSD7iavClFKhdB.RAq42GqxVlOeO |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/f8c5ba7dd3d64b84c83018ae3653203a0e94b7769433414cccaedb8f292d75fb.json | e5RKmz3loLXl0ZpoIpxml6ap4W1DaD60 |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/judge-cassettes/fb464894e9c5112ae770e414cfb43737746e19540ea78e15f640f492d3939e45.json | XE8UXYJBEl5B3CJJKa9jZ18VHOiZSAVi |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/manifest.json | Lw.EsqJ05vq0pVzMUrmI7jubnZonOF7u |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/records.jsonl | qi_3UbzVaOhomVaML0xzuj1.0xBP7YMI |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/rule-checks.jsonl | XIlwPp5yVwiC0sNJBU8znNHiyltEpzRT |
| lanes/live/runs/e001-en-live-wiring-ami-2026-10-22-live/units.jsonl | VoPSJTD1c7V8ZMXJZScL5IyLvUEmv_gm |
| cassettes/010c92590788f1e4738ae22710fe04fa8078083c01ae8f7fce6120aa0d646e4e.json | zL9LMwRIQ8TMyJBOsAGl6zkYEA3cWP_z |
| cassettes/068c70d3d5a465b6aa616f76292605f3bb578c18db21463c5d34bd1e5c5f57a4.json | 7hRsbU6OuZkIlrTE9KJIQp_sx0BFa7Zk |
| cassettes/0d021a6c0db2fa82c4e236879b9af4f64dbeb0a25abe2f208fcf3a9c05f0c18e.json | A0Jdl.JyXvOfO3a5y1ZWTFOVx6kPchPR |
| cassettes/0d585020b8201e1f740bb4cf30fdb03949daae9f2af3e20a730d4395cba1b52d.json | QYA.e_wGU4qfPez5.zPUx0ldLiCG9OBo |
| cassettes/0d91e5b183f1b9da5e94a1e5b9c598a9c572e018d51332e17e9aae8406535e0e.json | JHtQmqdejCFn3rGn1y8KbkgXn_lAzKkp |
| cassettes/1a59a06b14d403c9227107c8e48f08e758cdd3ab0156f87abab7e7c4322f6aad.json | KBvw4zPO2EyoWDIIRvdL7tLUKQ0CKgAl |
| cassettes/2810303f466bc8105087543dedbbdc61342b8c0963bad4c0cd4fc845844ef6ce.json | _TXyNqSuviMYSXgXJVQqWLrZJy4W_dhy |
| cassettes/3a0bb077b8e2fdb4d8c5dde4e4fde41c8e7b9fd033f8efa6dc67aa91074c4bb7.json | W3dTU4Gh2htzC8zAB.eq8PyOm1Clo43x |
| cassettes/3d7df26c8e89edd9f8dd1cbf8d0fa6e1a5a12e84490677a940516a0f486b775d.json | T_zxhsT_HEyl4n_LArd3ER9hOJGwkDlT |
| cassettes/4747ce6d8adabbf0abae970908eb0aa13a99dc4057ae726da44cbf3d906bd1d4.json | uK_phUE3jfZajRYxO4glNMhJJsDFTFhO |
| cassettes/5cfad0ba0ca5f8ae155699d637d3e8491f8caaa92f090c412eacffef7434acd5.json | TfLTJd6oTYz3VNDkrXttJK7v2jmuhDW9 |
| cassettes/62f2eee97b3d013f38e660383094b45bbd11b49ae277d24f6c503b2d5325df01.json | NaPi.CYqN3YhCqaxuvCpNFZJL6EY0U6e |
| cassettes/6fd7acc9deb8674839c547525bab336c996c1b859fc25d22d491af54ae7ee4c4.json | XNIesda8.bj66Nt0Z34N4d0e.y7cYsM2 |
| cassettes/868503227608145487de595ec03be39bf650706fbc0d151aab45775569d2bbc2.json | 8oong6W8a6V0lNnnU3qS.TZuKROxTozu |
| cassettes/a266625a70394077396ff1738741292a47c68ceb4fea60babeb00b9884ef7e38.json | AUyHoyLhuJTSMyrsIsz3X11XqqcJ3EXa |
| cassettes/a9885e0875bac0bc397dc0858d52f20e5ecc583df2f0e971b5cd666d8283c74a.json | b_Px0s0tfwUVMraWM89XH6aHu5om7bez |
| cassettes/c7497ed08bf16e5f110ba2b94f534897dbc1ba827ae3a03e502e463e3c775253.json | VdC._EShdg8y6ekQ6QH17VbNVoXjZ4oG |
| cassettes/d73af736bd06db825c43aa72cc1f3f78ad0f96300696e86bb0c1801a494179f6.json | SERlSznCdfpxTeIJ1GYZwH1f.w.iUb.g |
| cassettes/ef704cc77d040a7cfe4383ac8038838b4d2a4e37a176118849fad6e70bd45edb.json | O7NqaMDRXVXoKcRgQDyvbcem5olrmu9y |
| cassettes/f2503a6dc7e35ae4ae2a7cd096015bab06d3ed9af02a1c07f4ff4bf22ea7888b.json | 7ZR5wifuOeNa6gkGbbPnSehar3w2Pzgb |
| cassettes/f6caa1e1128f57e065ce0e7ab66579ed25344ea3e559e99dc91c7d34b3294ba0.json | OsZsorYDI.4ohVDknjOOK2JhSkGMTs.g |
| lanes/live/index/20261022T125318Z-e001-en-live-wiring-ami-2026-10-22-live.json | yu_Aln_tWwkW.xLOngq87gfPvQgoBeir |

| 수준 | 근거 |
|---|---|
| 보고서 재생성 | 결과 폴더 지문 `c26bce7118b031ec109068f4c291071a5c6c87ed0e156c386f0d75b245e1fa29` |
| 재채점 | 판정자 응답을 폴더 녹음(`judge-cassettes/`)에 남김 |
| 산출 재생 | 코드 커밋 26c1e3e5d5b59839f6ec8ab41f9b81b8d9e83997 · 카세트 지문 1aee2290ca3025ec576954c7c995ed02a43406e11e69afe4e78f76cb14f046ef · 데이터셋 지문 79444a916b17f459165e83d5b25f7b284b2663002fe896b782cd9c5eff4e8ffe |
| 재측정 | 반복 회차 기록 없음. 재측정 안 함 |

## 한계

- 표본 언어: en
- 값이 없는 지표: 안 이음률, 안 고침률, 놓침률, 실시간 cycle 지연 p95 (사유는 관측 표)
- 탐색 실험이라 판정에 쓰지 않습니다
- 실시간 원장은 heymoa-server 의 적용 규칙을 흉내 낸 근사입니다. 앞 명제를 다음 스냅숏에 실었습니다

| 실행 안 한 자리 | 사유 |
|---|---|
| analysis | 3섹션 분석기가 지워져 이 트리에서 돌지 않습니다. 기준 기록은 병합 전 커밋에서 뜨고 여기서는 채점만 합니다 |
| retrieval | 벡터 저장과 실물 인덱스가 없음. 검색 품질은 pytest 게이트가 맡음 |
