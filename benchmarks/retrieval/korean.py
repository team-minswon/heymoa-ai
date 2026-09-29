"""HeyMoa 검색 실험용 Kiwi lexical analyzer입니다."""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from kiwipiepy import Kiwi, Token, __version__

__all__ = ["KoreanLexicalAnalyzer", "LexicalAnalysis"]

INDEXABLE_TAGS = frozenset(
    {
        "NNG",
        "NNP",
        "NR",
        "VV",
        "VA",
        "XR",
        "SL",
        "SH",
        "SN",
        "W_SERIAL",
        "W_HASHTAG",
        "W_MENTION",
    }
)
POLICY_VERSION = "heymoa-lexical-pilot-v1"


@dataclass(frozen=True, slots=True)
class LexicalAnalysis:
    terms: tuple[str, ...]
    lexical_text: str
    analyzer_version: str


class KoreanLexicalAnalyzer:
    """색인과 query가 공유할 Kiwi·사전·품사 정책을 한 객체에 묶습니다."""

    def __init__(self, dictionary_path: Path, *, num_workers: int = 2) -> None:
        self._kiwi = Kiwi(num_workers=num_workers)
        loaded = self._kiwi.load_user_dictionary(str(dictionary_path))
        if loaded < 1:
            raise ValueError("HeyMoa 사용자 사전이 비었습니다")
        dictionary_sha = hashlib.sha256(dictionary_path.read_bytes()).hexdigest()[:16]
        self._version = f"kiwi-{__version__}+{POLICY_VERSION}+dict-{dictionary_sha}"

    def analyze(self, text: str) -> LexicalAnalysis:
        terms = tuple(
            token.form.casefold()
            for token in self._kiwi.tokenize(text)
            if token.tag.split("-", 1)[0] in INDEXABLE_TAGS
        )
        return LexicalAnalysis(terms, " ".join(terms), self._version)

    def analyze_batch(self, texts: tuple[str, ...]) -> tuple[LexicalAnalysis, ...]:
        rows = self._kiwi.tokenize(texts)
        return tuple(self._from_tokens(tokens) for tokens in rows)

    def _from_tokens(self, tokens: Sequence[Token]) -> LexicalAnalysis:
        selected: list[str] = []
        for token in tokens:
            form = token.form
            base_tag = token.tag.split("-", 1)[0]
            if base_tag in INDEXABLE_TAGS:
                selected.append(form.casefold())
        terms = tuple(selected)
        return LexicalAnalysis(terms, " ".join(terms), self._version)
