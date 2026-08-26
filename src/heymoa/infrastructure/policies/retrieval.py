from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy

__all__ = ["TRANSCRIPT_SEARCH"]

TRANSCRIPT_SEARCH = TranscriptSearchPolicy(lanes=(RetrievalChannel.VECTOR,))
"""배포가 쓰는 전사 검색 축입니다.

**의미 축 하나입니다.** 회의 간 질의는 회의에서 쓴 말과 표면이 다른 쪽이 많아서
환언을 찾는 축이 먼저입니다. trigram 레인은 조립해 두었고 여기에 더하면 RRF로 합쳐지는데,
둘을 합친 쪽이 나은지 재지 않았습니다. 재기 전까지 기본으로 켜지 않습니다.
"""
