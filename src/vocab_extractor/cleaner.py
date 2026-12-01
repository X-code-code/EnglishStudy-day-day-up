from __future__ import annotations

import re
from dataclasses import dataclass
from .extractor import ExtractedMark


# Keep English letters, spaces, hyphens, and internal apostrophes
_EDGE_JUNK_RE = re.compile(r"^[^A-Za-z]+|[^A-Za-z]+$")
_MULTI_SPACE_RE = re.compile(r"\s+")
_VALID_ENGLISH_RE = re.compile(r"^[A-Za-z]+(?:[-' ][A-Za-z]+)*$")


@dataclass
class CleanedCandidate:
    original: str          # Raw text from VLM
    cleaned: str           # Cleaned display form (normalized spacing & punctuation)
    lookup_key: str        # Lowercase key for dictionary lookup / dedup
    mark_type: str
    uncertain: bool
    note: str
    source_image: str
    sentence: str = ""
    sentence_cn: str = ""


def clean_word_text(raw: str) -> str:
    """Strip surrounding punctuation/digits/noise and normalize whitespace."""
    text = raw.strip()
    # Replace curly apostrophes / dashes with ASCII equivalents
    text = text.replace("’", "'").replace("‘", "'").replace("—", "-").replace("–", "-")
    text = _EDGE_JUNK_RE.sub("", text)
    text = _MULTI_SPACE_RE.sub(" ", text)
    # Remove spaces around hyphens like "well - known" -> "well-known"
    text = re.sub(r"\s*-\s*", "-", text)
    # Remove trailing possessive 's if present on a single noun (keep contractions/phrases reasonable)
    text = re.sub(r"'s$", "", text, flags=re.IGNORECASE)
    return text.strip()


def clean_and_deduplicate(
    marks: list[ExtractedMark],
    deduplicate: bool = True,
) -> tuple[list[CleanedCandidate], list[ExtractedMark]]:
    """
    Clean extracted marks and preserve first-appearance order.
    Returns `(valid_candidates, rejected_for_review)`.
    """
    candidates: list[CleanedCandidate] = []
    rejected: list[ExtractedMark] = []
    seen: set[str] = set()

    for mark in marks:
        cleaned = clean_word_text(mark.text)
        # Filter out empty, single-letter noise (except 'a'/'I' which are rarely vocab anyway), or non-English
        if len(cleaned) < 2 or not _VALID_ENGLISH_RE.match(cleaned):
            rejected.append(
                ExtractedMark(
                    text=mark.text,
                    mark_type=mark.mark_type,
                    uncertain=True,
                    note=mark.note or "清洗后不符合英文单词/短语格式",
                    source_image=mark.source_image,
                )
            )
            continue

        # Normalize ALL-CAPS words like "UBIQUITOUS" -> "ubiquitous", keep proper capitalization if mixed
        display = cleaned.lower() if cleaned.isupper() else cleaned
        key = cleaned.lower()

        if deduplicate and key in seen:
            continue
        seen.add(key)

        candidates.append(
            CleanedCandidate(
                original=mark.text,
                cleaned=display,
                lookup_key=key,
                mark_type=mark.mark_type,
                uncertain=mark.uncertain,
                note=mark.note,
                source_image=mark.source_image,
                sentence=mark.sentence,
                sentence_cn=mark.sentence_cn,
            )
        )

    return candidates, rejected
