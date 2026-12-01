from __future__ import annotations

import difflib
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
import requests

from .ecdict_setup import strip_word


_EXCHANGE_LABELS = {
    "p": "过去式",
    "d": "过去分词",
    "i": "现在分词",
    "3": "三单",
    "r": "比较级",
    "t": "最高级",
    "s": "复数",
}

_STOP_WORDS = {"a", "an", "the", "of", "to", "in", "on", "at", "for", "with", "by", "from", "as", "into", "up", "out"}


@dataclass
class DictEntry:
    query: str                       # Original cleaned query word/phrase
    matched_word: str                # Matched dictionary headword
    phonetic: str = ""
    translation: str = ""            # Chinese translation
    definition: str = ""             # English definition
    exchange_text: str = ""          # Readable inflection info
    example: str = ""                # Optional example sentence
    match_type: str = "exact"        # exact | normalized | lemma | phrase_split | fuzzy | online | not_found
    source: str = "ecdict"           # ecdict | online | none
    base_lemma: str = ""             # Base lemma if exact hit is an inflected form (exchange 0:<lemma>)
    base_phonetic: str = ""          # Phonetic of base lemma
    base_translation: str = ""       # Chinese translation of base lemma
    sub_entries: list["DictEntry"] = field(default_factory=list)


def extract_base_lemma(exchange: str) -> str | None:
    """Extract base lemma from ECDICT exchange string, e.g. '0:study/1:dp' -> 'study'."""
    if not exchange:
        return None
    for item in exchange.split("/"):
        if ":" not in item:
            continue
        code, val = item.split(":", 1)
        if code.strip() == "0" and val.strip():
            return val.strip()
    return None


def format_exchange(exchange: str) -> str:
    if not exchange:
        return ""
    parts: list[str] = []
    for item in exchange.split("/"):
        if ":" not in item:
            continue
        code, val = item.split(":", 1)
        label = _EXCHANGE_LABELS.get(code.strip())
        if label and val.strip():
            parts.append(f"{label}: {val.strip()}")
    return "；".join(parts)


def _rule_based_lemma_candidates(word: str) -> list[str]:
    """Lightweight heuristic lemmatization candidates as backup to ECDICT's lemma_map."""
    w = word.lower()
    cands: list[str] = []
    if len(w) <= 3:
        return cands

    if w.endswith("ies") and len(w) > 4:
        cands.append(w[:-3] + "y")
    if w.endswith("es") and len(w) > 4:
        cands.append(w[:-2])
    if w.endswith("s") and not w.endswith("ss"):
        cands.append(w[:-1])
    if w.endswith("ied") and len(w) > 4:
        cands.append(w[:-3] + "y")
    if w.endswith("ed") and len(w) > 4:
        cands.append(w[:-2])
        cands.append(w[:-1])  # e.g. loved -> love
        if len(w) > 5 and w[-3] == w[-4]:
            cands.append(w[:-3])  # e.g. stopped -> stop
    if w.endswith("ing") and len(w) > 5:
        cands.append(w[:-3])
        cands.append(w[:-3] + "e")  # e.g. making -> make
        if len(w) > 6 and w[-4] == w[-5]:
            cands.append(w[:-4])  # e.g. running -> run
    if w.endswith("er") and len(w) > 4:
        cands.append(w[:-2])
        cands.append(w[:-1])
    if w.endswith("est") and len(w) > 5:
        cands.append(w[:-3])
        cands.append(w[:-2])

    # Deduplicate preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for c in cands:
        if c != w and c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


class DictionaryService:
    def __init__(self, db_path: Path | None, online_fallback: bool = True, fuzzy_threshold: float = 0.84) -> None:
        self.db_path = db_path
        self.online_fallback = online_fallback
        self.fuzzy_threshold = fuzzy_threshold
        self.conn: sqlite3.Connection | None = None
        self._has_lemma_table = False

        if db_path and db_path.exists():
            self.conn = sqlite3.connect(db_path)
            self.conn.row_factory = sqlite3.Row
            cur = self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='lemma_map'"
            )
            self._has_lemma_table = cur.fetchone() is not None

    def close(self) -> None:
        if self.conn:
            self.conn.close()
            self.conn = None

    def _row_to_entry(self, query: str, row: sqlite3.Row, match_type: str, enrich_lemma: bool = True) -> DictEntry:
        translation = (row["translation"] or "").replace("\\n", "\n").strip()
        definition = (row["definition"] or "").replace("\\n", "\n").strip()
        phonetic = (row["phonetic"] or "").strip()
        exchange = (row["exchange"] or "").strip()
        exchange_text = format_exchange(exchange)

        base_lemma = ""
        base_phonetic = ""
        base_translation = ""

        if enrich_lemma and match_type in ("exact", "normalized"):
            lemma_word = extract_base_lemma(exchange)
            if lemma_word and lemma_word.lower() != row["word"].lower():
                lemma_row = self._query_lower_or_sw(lemma_word)
                if lemma_row:
                    base_lemma = lemma_row["word"]
                    base_phonetic = (lemma_row["phonetic"] or "").strip()
                    base_translation = (lemma_row["translation"] or "").replace("\\n", "\n").strip()
                    if not exchange_text:
                        exchange_text = format_exchange((lemma_row["exchange"] or "").strip())

        return DictEntry(
            query=query,
            matched_word=row["word"],
            phonetic=phonetic,
            translation=translation,
            definition=definition,
            exchange_text=exchange_text,
            match_type=match_type,
            source="ecdict",
            base_lemma=base_lemma,
            base_phonetic=base_phonetic,
            base_translation=base_translation,
        )

    def _query_exact(self, word: str) -> sqlite3.Row | None:
        if not self.conn:
            return None
        return self.conn.execute(
            "SELECT * FROM stardict WHERE word = ? LIMIT 1", (word,)
        ).fetchone()

    def _query_lower_or_sw(self, word: str) -> sqlite3.Row | None:
        if not self.conn:
            return None
        row = self.conn.execute(
            "SELECT * FROM stardict WHERE LOWER(word) = ? LIMIT 1", (word.lower(),)
        ).fetchone()
        if row:
            return row
        sw = strip_word(word)
        if sw:
            return self.conn.execute(
                "SELECT * FROM stardict WHERE sw = ? ORDER BY frq DESC LIMIT 1", (sw,)
            ).fetchone()
        return None

    def _query_lemma(self, word: str) -> sqlite3.Row | None:
        if not self.conn:
            return None
        w_lower = word.lower()
        if self._has_lemma_table:
            rows = self.conn.execute(
                "SELECT lemma FROM lemma_map WHERE form = ?", (w_lower,)
            ).fetchall()
            for r in rows:
                hit = self._query_lower_or_sw(r["lemma"])
                if hit:
                    return hit

        for cand in _rule_based_lemma_candidates(w_lower):
            hit = self._query_lower_or_sw(cand)
            if hit:
                return hit
        return None

    def _query_fuzzy(self, word: str) -> sqlite3.Row | None:
        if not self.conn:
            return None
        w = word.lower().strip()
        if len(w) < 4 or " " in w:
            return None
        # Use B-tree index range scan on LOWER(word) instead of LIKE full-table scan
        prefix = w[:2]
        upper = prefix[:-1] + chr(ord(prefix[-1]) + 1)
        min_len, max_len = max(2, len(w) - 2), len(w) + 2
        rows = self.conn.execute(
            """
            SELECT word FROM stardict
            WHERE LOWER(word) >= ? AND LOWER(word) < ?
              AND LENGTH(word) BETWEEN ? AND ?
            LIMIT 3000
            """,
            (prefix, upper, min_len, max_len),
        ).fetchall()
        pool = [r["word"] for r in rows]
        if not pool:
            return None

        matches = difflib.get_close_matches(w, [p.lower() for p in pool], n=1, cutoff=self.fuzzy_threshold)
        if not matches:
            return None
        return self._query_lower_or_sw(matches[0])

    def _query_online(self, word: str) -> DictEntry | None:
        """Online fallback: Youdao suggest (Chinese) + Free Dictionary API (phonetic/English/example)."""
        translation = ""
        phonetic = ""
        definition = ""
        example = ""

        # 1. Youdao suggest API (fast Chinese meaning, no key needed)
        try:
            resp = requests.get(
                "https://dict.youdao.com/suggest",
                params={"num": 1, "doctype": "json", "q": word},
                timeout=6,
            )
            if resp.ok:
                data = resp.json()
                entries = data.get("data", {}).get("entries", [])
                if entries:
                    top = entries[0]
                    if top.get("entry", "").lower() == word.lower():
                        translation = top.get("explain", "").strip()
        except Exception:
            pass

        # 2. Free Dictionary API (phonetic + English meaning + example)
        try:
            resp = requests.get(
                f"https://api.dictionaryapi.dev/api/v2/entries/en/{requests.utils.quote(word)}",
                timeout=6,
            )
            if resp.ok:
                arr = resp.json()
                if isinstance(arr, list) and arr:
                    first = arr[0]
                    phonetic = (first.get("phonetic") or "").strip("/")
                    if not phonetic:
                        for ph in first.get("phonetics", []):
                            if ph.get("text"):
                                phonetic = ph["text"].strip("/")
                                break
                    meanings = first.get("meanings", [])
                    defs: list[str] = []
                    for m in meanings[:2]:
                        pos = m.get("partOfSpeech", "")
                        for d in m.get("definitions", [])[:1]:
                            if d.get("definition"):
                                defs.append(f"[{pos}] {d['definition']}" if pos else d["definition"])
                            if not example and d.get("example"):
                                example = d["example"]
                    definition = "\n".join(defs)
        except Exception:
            pass

        if translation or definition:
            return DictEntry(
                query=word,
                matched_word=word,
                phonetic=phonetic,
                translation=translation,
                definition=definition,
                example=example,
                match_type="online",
                source="online",
            )
        return None

    def lookup(self, word: str) -> DictEntry:
        """
        Lookup order:
        1. Exact match
        2. Lowercase / stripped match
        3. Lemmatized match (ECDICT exchange map + heuristic rules)
        4. Phrase split match (for multi-word phrases)
        5. Fuzzy match (threshold >= 0.84)
        6. Online fallback (if enabled)
        """
        query = word.strip()

        # 1. Exact
        row = self._query_exact(query)
        if row:
            return self._row_to_entry(query, row, "exact")

        # 2. Normalized (lowercase / stripped punctuation)
        row = self._query_lower_or_sw(query)
        if row:
            return self._row_to_entry(query, row, "normalized")

        # 3. Lemmatized
        row = self._query_lemma(query)
        if row:
            return self._row_to_entry(query, row, "lemma")

        # 4. Online check for whole phrase BEFORE splitting (phrases often exist online)
        if " " in query and self.online_fallback:
            online_hit = self._query_online(query)
            if online_hit:
                return online_hit

        # 4b. Phrase split fallback
        if " " in query:
            tokens = [t for t in re.split(r"[\s]+", query) if t]
            content_tokens = [t for t in tokens if t.lower() not in _STOP_WORDS] or tokens
            sub_entries: list[DictEntry] = []
            for tok in content_tokens:
                sub = self.lookup(tok)
                if sub.match_type != "not_found":
                    sub_entries.append(sub)
            if sub_entries:
                combined_trans = "；".join(
                    f"{s.matched_word}: {s.translation.splitlines()[0] if s.translation else s.definition.splitlines()[0]}"
                    for s in sub_entries
                    if s.translation or s.definition
                )
                return DictEntry(
                    query=query,
                    matched_word=query,
                    translation=combined_trans,
                    match_type="phrase_split",
                    source="ecdict",
                    sub_entries=sub_entries,
                )

        # 5. Fuzzy match (single word)
        row = self._query_fuzzy(query)
        if row:
            return self._row_to_entry(query, row, "fuzzy")

        # 6. Online fallback (single word)
        if self.online_fallback:
            online_hit = self._query_online(query)
            if online_hit:
                return online_hit

        return DictEntry(
            query=query,
            matched_word=query,
            match_type="not_found",
            source="none",
        )
