from dataclasses import dataclass

__all__ = ["ClassificationPolicy"]


@dataclass(frozen=True, slots=True)
class ClassificationPolicy:
    max_deltas: int = 7
    max_window_tokens: int = 300
    max_shortlist_items: int = 12
    max_shortlist_tokens: int = 1_500
    max_candidate_codepoints: int = 500
    max_candidate_tokens: int = 512
    prompt: str = "live/context-classifier"
    shortlist_version: str = "v1"
