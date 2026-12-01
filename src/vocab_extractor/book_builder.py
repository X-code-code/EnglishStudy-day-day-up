from __future__ import annotations

import difflib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from openai import OpenAI

from .config import PLACEHOLDER_API_KEY, PROJECT_ROOT, load_config
from .dictionary import DictionaryService
from .study_db import StudyDB, utc_now_iso


RICH_CET4_CANDIDATES = [
    PROJECT_ROOT / "data" / "rich_cet4.json",
    PROJECT_ROOT / "TypeWords-master" / "TypeWords-master" / "public" / "dicts" / "en" / "word" / "CET4_T.json",
]

_POS_LINE_RE = re.compile(r"^([a-zA-Z]{1,8}\.)\s*(.+)$")
_SIMPLE_WORD_RE = re.compile(r"^[a-zA-Z]{3,22}$")
_EXCHANGE_LABELS = {
    "p": "过去式",
    "d": "过去分词",
    "i": "现在分词",
    "3": "第三人称单数",
    "r": "比较级",
    "t": "最高级",
    "s": "复数",
}

# Ultra-basic elementary words to keep out of 专升本 core priority (user can chop or study in 基础 3500)
_ELEMENTARY_SKIP = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but", "his",
    "from", "they", "say", "her", "she", "will", "one", "all", "would", "there", "their",
    "what", "out", "about", "who", "get", "which", "when", "make", "can", "like", "time",
    "just", "him", "know", "take", "people", "into", "year", "your", "good", "some",
    "could", "them", "see", "other", "than", "then", "now", "look", "only", "come",
    "its", "over", "think", "also", "back", "after", "use", "two", "how", "our", "work",
    "first", "well", "way", "even", "new", "want", "because", "any", "these", "give",
    "day", "most", "yes", "are", "was", "were", "been", "has", "had", "did", "does",
    "boy", "girl", "man", "woman", "cat", "dog", "red", "blue", "big", "small", "hot",
    "cold", "old", "young", "eat", "drink", "sleep", "run", "walk", "sit", "stand",
    "book", "pen", "desk", "chair", "door", "window", "home", "school", "teacher",
    "student", "father", "mother", "brother", "sister", "water", "milk", "bread",
    "apple", "banana", "car", "bus", "bike", "train", "one", "two", "three", "four",
    "five", "six", "seven", "eight", "nine", "ten", "monday", "tuesday", "wednesday",
    "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april",
    "june", "july", "august", "september", "october", "november", "december",
}

_COMMON_PREFIX_HINTS = [
    ("anti", "anti- (反对/抗)"),
    ("auto", "auto- (自动/自己)"),
    ("bi", "bi- (二/双)"),
    ("co", "co- (共同)"),
    ("com", "com- (共同/加强)"),
    ("con", "con- (共同/加强)"),
    ("contra", "contra- (相反)"),
    ("de", "de- (向下/去除/否定)"),
    ("dis", "dis- (否定/分离)"),
    ("en", "en- (使.../进入)"),
    ("ex", "ex- (出/前任)"),
    ("extra", "extra- (超过/外部)"),
    ("fore", "fore- (在前/预先)"),
    ("im", "im- (不/向内)"),
    ("in", "in- (不/向内)"),
    ("inter", "inter- (在...之间/相互)"),
    ("mis", "mis- (错误/坏)"),
    ("multi", "multi- (多)"),
    ("non", "non- (非/无)"),
    ("out", "out- (超过/向外)"),
    ("over", "over- (过度/在上方)"),
    ("post", "post- (在...之后)"),
    ("pre", "pre- (预先/在前)"),
    ("pro", "pro- (向前/赞成)"),
    ("re", "re- (再/回/向后)"),
    ("semi", "semi- (半)"),
    ("sub", "sub- (在下面/次级)"),
    ("super", "super- (超级/在上面)"),
    ("tele", "tele- (远距离)"),
    ("trans", "trans- (跨越/转移)"),
    ("un", "un- (否定/相反)"),
    ("under", "under- (在...下/不足)"),
]

_COMMON_SUFFIX_HINTS = [
    ("tion", "-tion (名词后缀：行为/状态)"),
    ("sion", "-sion (名词后缀：行为/状态)"),
    ("ment", "-ment (名词后缀：行为/结果)"),
    ("ness", "-ness (名词后缀：性质/状态)"),
    ("ity", "-ity (名词后缀：性质/程度)"),
    ("able", "-able (形容词后缀：可...的)"),
    ("ible", "-ible (形容词后缀：可...的)"),
    ("less", "-less (形容词后缀：无...的)"),
    ("ful", "-ful (形容词后缀：充满...的)"),
    ("ous", "-ous (形容词后缀：具有...特性的)"),
    ("ive", "-ive (形容词后缀：有...倾向的)"),
    ("ize", "-ize (动词后缀：使...化)"),
    ("ise", "-ise (动词后缀：使...化)"),
    ("ate", "-ate (动词/形容词后缀：使.../做...)"),
    ("ify", "-ify (动词后缀：使...化)"),
    ("ly", "-ly (副词/形容词后缀：...地)"),
]


def parse_ecdict_translation(raw: str) -> list[dict[str, str]]:
    if not raw:
        return []
    text = raw.replace("\\n", "\n")
    items: list[dict[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # Skip noise lines like "[计] 运行" or "xxx的过去式" if better lines exist
        if line.startswith("[") and len(items) > 0:
            continue
        m = _POS_LINE_RE.match(line)
        if m:
            pos = m.group(1).strip()
            cn = m.group(2).strip()
            # Normalize single-letter pos shorthand from ECDICT
            if pos == "a.":
                pos = "adj."
            elif pos == "ad.":
                pos = "adv."
            items.append({"pos": pos, "cn": cn})
        else:
            items.append({"pos": "", "cn": line})
    return items[:4]


def parse_ecdict_exchange(exchange: str) -> list[dict[str, str]]:
    if not exchange:
        return []
    out: list[dict[str, str]] = []
    for part in exchange.split("/"):
        if ":" not in part:
            continue
        code, val = part.split(":", 1)
        label = _EXCHANGE_LABELS.get(code.strip())
        if label and val.strip():
            out.append({"label": label, "value": val.strip()})
    return out


def build_morph_hint(word: str, trans: list[dict[str, str]]) -> str:
    """Create a concise fallback morphological hint when no rich etymology exists yet."""
    w = word.lower()
    hints: list[str] = []
    for pref, desc in _COMMON_PREFIX_HINTS:
        if len(w) >= len(pref) + 3 and w.startswith(pref):
            hints.append(desc)
            break
    for suf, desc in _COMMON_SUFFIX_HINTS:
        if len(w) >= len(suf) + 3 and w.endswith(suf):
            hints.append(desc)
            break
    if not hints:
        return ""
    meaning = trans[0]["cn"].split("，")[0].split(";")[0].split(",")[0] if trans else ""
    parts_str = " + ".join(hints)
    return f"构词拆解：{parts_str} → {word}" + (f"（{meaning}）" if meaning else "")


def load_rich_word_map() -> dict[str, dict[str, Any]]:
    """Load rich Baicizhan-compatible dictionary entries (etymology, sentences, phrases, synos, relWords)."""
    for cand in RICH_CET4_CANDIDATES:
        if cand.exists():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return {str(item.get("word", "")).strip().lower(): item for item in data if item.get("word")}
            except Exception:
                pass
    return {}


def build_profile_from_sources(
    word: str,
    ecdict_row: sqlite3.Row | None,
    rich_item: dict[str, Any] | None = None,
) -> dict[str, Any]:
    w_lower = word.strip().lower()
    display_word = (rich_item or {}).get("word") or (ecdict_row["word"] if ecdict_row else word.strip())

    phonetic_uk = ""
    phonetic_us = ""
    trans: list[dict[str, str]] = []
    english_def = ""
    root_mnemonic = ""
    sentences: list[dict[str, str]] = []
    phrases: list[dict[str, str]] = []
    derivatives: list[dict[str, Any]] = []
    inflections: list[dict[str, str]] = []
    synonyms: list[dict[str, Any]] = []

    if rich_item:
        phonetic_uk = str(rich_item.get("phonetic0") or "").strip()
        phonetic_us = str(rich_item.get("phonetic1") or "").strip()
        for t in rich_item.get("trans") or []:
            cn = str(t.get("cn") or "").strip()
            pos = str(t.get("pos") or "").strip()
            if cn:
                trans.append({"pos": pos, "cn": cn})
        for s in rich_item.get("sentences") or []:
            en = str(s.get("c") or "").strip()
            cn = str(s.get("cn") or "").strip()
            if en:
                sentences.append({"en": en, "cn": cn})
        for p in rich_item.get("phrases") or []:
            en = str(p.get("c") or "").strip()
            cn = str(p.get("cn") or "").strip()
            if en:
                phrases.append({"en": en, "cn": cn})
        rel = rich_item.get("relWords") or {}
        for rg in rel.get("rels") or []:
            r_words = [
                {"word": str(rw.get("c") or "").strip(), "cn": str(rw.get("cn") or "").strip()}
                for rw in (rg.get("words") or [])
                if rw.get("c")
            ]
            if r_words:
                derivatives.append({"pos": str(rg.get("pos") or "").strip(), "words": r_words})
        for sy in rich_item.get("synos") or []:
            ws = [str(x).strip() for x in (sy.get("ws") or []) if str(x).strip()]
            if ws or sy.get("cn"):
                synonyms.append({
                    "pos": str(sy.get("pos") or "").strip(),
                    "cn": str(sy.get("cn") or "").strip(),
                    "words": ws,
                })
        etyms = rich_item.get("etymology") or []
        if etyms:
            # Prefer concise root mnemonic entry (usually shortest clear breakdown or first non-empty)
            clean_etyms = [str(e.get("d") or "").strip() for e in etyms if str(e.get("d") or "").strip()]
            if clean_etyms:
                # Pick a medium-concise entry (between 12 and 160 chars) if available
                concise = [e for e in clean_etyms if 10 <= len(e) <= 180]
                root_mnemonic = concise[-1] if concise else clean_etyms[0][:220]

    if ecdict_row:
        ph = str(ecdict_row["phonetic"] or "").strip()
        if not phonetic_us:
            phonetic_us = ph
        if not phonetic_uk:
            phonetic_uk = ph
        if not trans:
            trans = parse_ecdict_translation(str(ecdict_row["translation"] or ""))
        english_def = str(ecdict_row["definition"] or "").replace("\\n", "\n").strip()
        inflections = parse_ecdict_exchange(str(ecdict_row["exchange"] or ""))

    if not root_mnemonic and trans:
        root_mnemonic = build_morph_hint(display_word, trans)

    return {
        "word": w_lower,
        "display_word": display_word,
        "phonetic_us": phonetic_us,
        "phonetic_uk": phonetic_uk,
        "trans": trans,
        "english_def": english_def,
        "root_mnemonic": root_mnemonic,
        "sentences": sentences,
        "phrases": phrases,
        "derivatives": derivatives,
        "inflections": inflections,
        "synonyms": synonyms,
        "confusables": [],
    }


def _populate_confusables(study_db: StudyDB, words_pool: list[tuple[str, str]]) -> None:
    """Quickly compute confusable words (形近词) by length bucket + first letter for words lacking them."""
    buckets: dict[tuple[str, int], list[tuple[str, str]]] = {}
    for w, meaning in words_pool:
        if len(w) < 4:
            continue
        buckets.setdefault((w[0], len(w)), []).append((w, meaning))

    updates: list[tuple[str, str]] = []
    for (first, length), group in buckets.items():
        if len(group) < 2:
            continue
        # Compare within neighboring lengths too
        extended = list(group)
        extended.extend(buckets.get((first, length - 1), [])[:40])
        extended.extend(buckets.get((first, length + 1), [])[:40])
        word_strs = [x[0] for x in extended]
        meaning_map = dict(extended)
        for w, _ in group:
            matches = difflib.get_close_matches(w, [x for x in word_strs if x != w], n=3, cutoff=0.68)
            if matches:
                confs = [{"word": m, "cn": meaning_map[m]} for m in matches if meaning_map.get(m)]
                if confs:
                    updates.append((json.dumps(confs, ensure_ascii=False), w))

    if updates:
        study_db.conn.executemany(
            "UPDATE word_profiles SET confusables_json = ? WHERE word = ? AND confusables_json = '[]'",
            updates,
        )
        study_db.conn.commit()


def ensure_builtin_books(study_db: StudyDB, ecdict_db_path: Path) -> None:
    """Populate built-in 专升本 / 四级 / 高考3500 / 六级 / 试卷生词本 on first run."""
    existing_books = study_db.conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    if existing_books > 0:
        return

    rich_map = load_rich_word_map()

    # Create book metadata
    study_db.create_book(
        "exam_notes",
        "我的试卷生词本",
        "拍照提取的试卷彩色标记生词，自动带原题例句融入记忆曲线",
        category="exam",
    )
    study_db.create_book(
        "zhuan_sheng_ben",
        "专升本核心词汇",
        "精选专升本高频大纲词（融合高中核心提高词与四级高频词，带全解助记）",
        category="built_in",
    )
    study_db.create_book(
        "cet4",
        "大学英语四级 (CET-4)",
        "四级核心词汇（含词根助记、双语例句、词组搭配、同义词与派生词）",
        category="built_in",
    )
    study_db.create_book(
        "gaokao_3500",
        "高中 / 专升本基础 3500",
        "夯实专升本语法与阅读基础的高频 3500 词汇",
        category="built_in",
    )
    study_db.create_book(
        "cet6",
        "大学英语六级进阶 (CET-6)",
        "拔高阅读与冲刺高分的六级高频词汇",
        category="built_in",
    )

    if not ecdict_db_path.exists():
        study_db.set_setting("active_book_id", "zhuan_sheng_ben")
        return

    ec_conn = sqlite3.connect(ecdict_db_path)
    ec_conn.row_factory = sqlite3.Row
    try:
        def fetch_by_tag(tag_token: str, limit: int) -> list[sqlite3.Row]:
            rows = ec_conn.execute(
                """
                SELECT * FROM stardict
                WHERE (' ' || tag || ' ') LIKE ?
                  AND translation IS NOT NULL AND translation != ''
                ORDER BY CASE WHEN frq > 0 THEN frq ELSE 999999 END ASC,
                         CASE WHEN bnc > 0 THEN bnc ELSE 999999 END ASC
                LIMIT ?
                """,
                (f"% {tag_token} %", limit * 2),
            ).fetchall()
            out: list[sqlite3.Row] = []
            seen: set[str] = set()
            for r in rows:
                w = str(r["word"]).strip()
                wl = w.lower()
                if not _SIMPLE_WORD_RE.match(w) or wl in seen:
                    continue
                # Skip stub inflection rows ("go的过去式")
                tr = str(r["translation"] or "").strip()
                if any(s in tr for s in ("的过去式", "的过去分词", "的现在分词", "的复数")):
                    continue
                seen.add(wl)
                out.append(r)
                if len(out) >= limit:
                    break
            return out

        gk_rows = fetch_by_tag("gk", 3500)
        cet4_rows = fetch_by_tag("cet4", 3200)
        cet6_rows = fetch_by_tag("cet6", 3500)

        # Build lookup of ecdict rows for rich_map words too
        ec_by_word: dict[str, sqlite3.Row] = {}
        for r in gk_rows + cet4_rows + cet6_rows:
            ec_by_word[str(r["word"]).strip().lower()] = r

        # Also pull any missing rich_map words from ECDICT in batches
        missing_rich = [w for w in rich_map.keys() if w not in ec_by_word]
        for i in range(0, len(missing_rich), 400):
            chunk = missing_rich[i : i + 400]
            placeholders = ",".join("?" for _ in chunk)
            for r in ec_conn.execute(
                f"SELECT * FROM stardict WHERE LOWER(word) IN ({placeholders})",
                chunk,
            ).fetchall():
                ec_by_word[str(r["word"]).strip().lower()] = r

        profiles_cache: dict[str, dict[str, Any]] = {}

        def ensure_profile(word_lower: str) -> dict[str, Any]:
            if word_lower not in profiles_cache:
                prof = build_profile_from_sources(
                    word_lower,
                    ec_by_word.get(word_lower),
                    rich_map.get(word_lower),
                )
                profiles_cache[word_lower] = prof
                study_db.upsert_word_profile(prof, commit=False)
            return profiles_cache[word_lower]

        # 1. CET-4: rich_map words first, then remaining cet4_rows
        cet4_order: list[str] = []
        cet4_seen: set[str] = set()
        for w in rich_map.keys():
            if _SIMPLE_WORD_RE.match(w) and w not in cet4_seen:
                cet4_seen.add(w)
                cet4_order.append(w)
        for r in cet4_rows:
            w = str(r["word"]).strip().lower()
            if w not in cet4_seen:
                cet4_seen.add(w)
                cet4_order.append(w)

        for idx, w in enumerate(cet4_order):
            ensure_profile(w)
            study_db.add_word_to_book("cet4", w, order_index=idx, commit=False)

        # 2. GaoKao 3500
        for idx, r in enumerate(gk_rows):
            w = str(r["word"]).strip().lower()
            ensure_profile(w)
            study_db.add_word_to_book("gaokao_3500", w, order_index=idx, commit=False)

        # 3. ZhuanShengBen Core (~3800 words): rich CET4 words + mid/high-freq gk (non-elementary) + remaining cet4
        zsb_order: list[str] = []
        zsb_seen: set[str] = set()
        # Start with high-value rich CET4 words (already have full sentences & etymology)
        for w in cet4_order:
            if w not in _ELEMENTARY_SKIP and w not in zsb_seen:
                zsb_seen.add(w)
                zsb_order.append(w)
                if len(zsb_order) >= 2400:
                    break
        # Add non-elementary High School core words
        for r in gk_rows:
            w = str(r["word"]).strip().lower()
            if w not in _ELEMENTARY_SKIP and w not in zsb_seen:
                zsb_seen.add(w)
                zsb_order.append(w)
                if len(zsb_order) >= 3800:
                    break
        for idx, w in enumerate(zsb_order):
            ensure_profile(w)
            study_db.add_word_to_book("zhuan_sheng_ben", w, order_index=idx, commit=False)

        # 4. CET-6
        for idx, r in enumerate(cet6_rows):
            w = str(r["word"]).strip().lower()
            ensure_profile(w)
            study_db.add_word_to_book("cet6", w, order_index=idx, commit=False)

        study_db.conn.commit()

        # Populate 形近词 (confusables) across all loaded words
        pool_for_conf = [
            (
                w,
                p["trans"][0]["cn"].split("，")[0].split(";")[0] if p["trans"] else "",
            )
            for w, p in profiles_cache.items()
        ]
        _populate_confusables(study_db, pool_for_conf)
        study_db.set_setting("active_book_id", "zhuan_sheng_ben")
    finally:
        ec_conn.close()


def ensure_word_in_study_db(study_db: StudyDB, ecdict_db_path: Path, word: str, online_fallback: bool = True) -> dict[str, Any]:
    """Ensure a word profile exists in study_db (from ECDICT or online fallback)."""
    w = word.strip().lower()
    existing = study_db.get_word_detail(w)
    if existing and existing.get("trans"):
        return existing

    ec_row = None
    if ecdict_db_path.exists():
        ec_conn = sqlite3.connect(ecdict_db_path)
        ec_conn.row_factory = sqlite3.Row
        try:
            ec_row = ec_conn.execute(
                "SELECT * FROM stardict WHERE LOWER(word) = ? LIMIT 1",
                (w,),
            ).fetchone()
        finally:
            ec_conn.close()

    prof = build_profile_from_sources(w, ec_row, None)
    if not prof["trans"] and online_fallback:
        svc = DictionaryService(ecdict_db_path, online_fallback=True)
        try:
            hit = svc.lookup(w)
            if hit.translation:
                prof["trans"] = parse_ecdict_translation(hit.translation)
            if hit.phonetic and not prof["phonetic_us"]:
                prof["phonetic_us"] = hit.phonetic
                prof["phonetic_uk"] = hit.phonetic
            if hit.example:
                prof["sentences"] = [{"en": hit.example, "cn": ""}]
        finally:
            svc.close()

    study_db.upsert_word_profile(prof)
    return study_db.get_word_detail(w) or prof


def enrich_word_profile_with_ai(study_db: StudyDB, ecdict_db_path: Path, word: str) -> dict[str, Any]:
    """Use configured Bailian/Ollama LLM to generate missing root mnemonic, sentence, phrases, etc. and cache offline."""
    detail = ensure_word_in_study_db(study_db, ecdict_db_path, word)
    cfg = load_config()
    if cfg.provider == "bailian" and (not cfg.api_key or cfg.api_key == PLACEHOLDER_API_KEY):
        raise ValueError("尚未配置阿里云百炼 API Key，请在“设置”或“试卷提词”页填写后保存。")

    client = OpenAI(api_key=cfg.api_key, base_url=cfg.base_url, timeout=45.0)
    prompt = (
        f"请为英语专升本备考单词 '{detail['display_word']}' 生成简洁准确的纯文字学习解析，"
        "严格返回合法 JSON，格式如下：\n"
        "{\n"
        '  "root_mnemonic": "词根词缀或联想记忆（一句话讲透，不要废话）",\n'
        '  "sentence": {"en": "地道实用例句（含目标词）", "cn": "中文翻译"},\n'
        '  "phrases": [{"en": "常用搭配1", "cn": "中文"}, {"en": "常用搭配2", "cn": "中文"}],\n'
        '  "synonyms": [{"pos": "词性", "cn": "近义词分组释义", "words": ["syn1", "syn2"]}],\n'
        '  "confusables": [{"word": "形近词1", "cn": "中文释义"}]\n'
        "}"
    )
    model_name = "qwen-plus" if cfg.provider == "bailian" else cfg.model
    try:
        resp = client.chat.completions.create(
            model=model_name,
            temperature=0.2,
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception:
        resp = client.chat.completions.create(
            model=cfg.model,
            temperature=0.2,
            messages=[{"role": "user", "content": prompt}],
        )

    raw = (resp.choices[0].message.content or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    data = json.loads(raw)

    sentences = list(detail.get("sentences") or [])
    new_sent = data.get("sentence") or {}
    if new_sent.get("en") and not any(s.get("en") == new_sent["en"] for s in sentences):
        sentences.append({"en": str(new_sent["en"]).strip(), "cn": str(new_sent.get("cn", "")).strip()})

    updated = {
        "word": detail["word"],
        "display_word": detail["display_word"],
        "phonetic_us": detail["phonetic_us"],
        "phonetic_uk": detail["phonetic_uk"],
        "trans": detail["trans"],
        "english_def": detail["english_def"],
        "root_mnemonic": str(data.get("root_mnemonic") or "").strip() or detail["root_mnemonic"],
        "sentences": sentences,
        "phrases": detail["phrases"] or data.get("phrases") or [],
        "derivatives": detail["derivatives"],
        "inflections": detail["inflections"],
        "synonyms": detail["synonyms"] or data.get("synonyms") or [],
        "confusables": detail["confusables"] or data.get("confusables") or [],
    }
    study_db.upsert_word_profile(updated)
    return study_db.get_word_detail(detail["word"]) or updated
