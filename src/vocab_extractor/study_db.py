from __future__ import annotations

import json
import math
import random
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


_POS_CN_PREFIX_RE = re.compile(r"^([a-z]{1,6}\.)\s*", re.IGNORECASE)


def format_primary_meaning(trans_list: list[dict[str, Any]]) -> str:
    """Build concise single-line meaning for 4-choice option cards (e.g. 'v. 羞辱')."""
    if not trans_list:
        return ""
    parts: list[str] = []
    for item in trans_list[:2]:
        pos = str(item.get("pos", "")).strip()
        cn = str(item.get("cn", "")).strip()
        if not cn:
            continue
        cn_short = cn.split("\n")[0].strip()
        segs = [s.strip() for s in re.split(r"[；;]", cn_short) if s.strip()]
        if segs:
            cn_short = "；".join(segs[:2])
        if len(cn_short) > 24:
            cn_short = segs[0] if segs else cn_short[:24]
        if len(cn_short) > 28:
            sub_segs = [s.strip() for s in re.split(r"[，,]", cn_short) if s.strip()]
            cn_short = "，".join(sub_segs[:2])[:28]
        if pos and not _POS_CN_PREFIX_RE.match(cn_short):
            parts.append(f"{pos}{cn_short}")
        else:
            parts.append(cn_short)
    return "；".join(parts) if parts else ""


def _pick_distractors(
    target: dict[str, Any],
    pool: list[dict[str, Any]],
    count: int = 3,
) -> list[dict[str, str]]:
    """
    Pick `count` realistic distractor options for a target word.
    Favors words sharing prefix/suffix/length or confusable letters while ensuring distinct meanings.
    """
    t_word = target["word"].lower()
    t_meaning = format_primary_meaning(target["trans"])
    t_pos = (target["trans"][0].get("pos", "") if target["trans"] else "").lower().strip(".")

    # Pre-filter a candidate window for speed when pool has thousands of words
    if len(pool) > 350:
        same_first = [p for p in pool if p["word"].lower()[:1] == t_word[:1] and p["word"].lower() != t_word]
        others = random.sample(pool, min(260, len(pool)))
        candidates = same_first[:120] + others
    else:
        candidates = pool

    seen_words: set[str] = {t_word}
    seen_meanings: set[str] = {t_meaning}
    scored: list[tuple[float, dict[str, str]]] = []

    t_chars = set(t_word)
    for item in candidates:
        w = item["word"].lower()
        if w in seen_words:
            continue
        meaning = format_primary_meaning(item["trans"])
        if not meaning or meaning in seen_meanings:
            continue
        seen_words.add(w)

        score = 0.0
        # Similar starting letter / suffix / length gives authentic百词斩-like distractors
        if w[:2] == t_word[:2]:
            score += 4.0
        elif w[:1] == t_word[:1]:
            score += 2.0
        if len(w) >= 3 and len(t_word) >= 3 and w[-3:] == t_word[-3:]:
            score += 3.0
        score -= abs(len(w) - len(t_word)) * 0.35
        i_pos = (item["trans"][0].get("pos", "") if item["trans"] else "").lower().strip(".")
        if t_pos and i_pos and t_pos == i_pos:
            score += 2.2
        overlap = len(t_chars & set(w))
        score += overlap * 0.25
        # Add controlled randomness so options aren't identical across sessions
        score += random.uniform(0, 4.5)
        scored.append((score, {"word": item["display_word"], "meaning": meaning}))

    scored.sort(key=lambda x: x[0], reverse=True)
    picked: list[dict[str, str]] = []
    for _, opt in scored:
        if opt["meaning"] in seen_meanings:
            continue
        seen_meanings.add(opt["meaning"])
        picked.append(opt)
        if len(picked) >= count:
            break
    return picked


class StudyDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def close(self) -> None:
        self.conn.close()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS books (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                category TEXT DEFAULT 'built_in',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS word_profiles (
                word TEXT PRIMARY KEY COLLATE NOCASE,
                display_word TEXT NOT NULL,
                phonetic_us TEXT DEFAULT '',
                phonetic_uk TEXT DEFAULT '',
                trans_json TEXT DEFAULT '[]',
                english_def TEXT DEFAULT '',
                root_mnemonic TEXT DEFAULT '',
                sentences_json TEXT DEFAULT '[]',
                phrases_json TEXT DEFAULT '[]',
                derivatives_json TEXT DEFAULT '[]',
                inflections_json TEXT DEFAULT '[]',
                synonyms_json TEXT DEFAULT '[]',
                confusables_json TEXT DEFAULT '[]',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS book_words (
                book_id TEXT NOT NULL,
                word TEXT NOT NULL COLLATE NOCASE,
                order_index INTEGER DEFAULT 0,
                source_sentence TEXT DEFAULT '',
                source_sentence_cn TEXT DEFAULT '',
                source_image TEXT DEFAULT '',
                added_at TEXT NOT NULL,
                PRIMARY KEY (book_id, word),
                FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_book_words_order ON book_words(book_id, order_index);

            CREATE TABLE IF NOT EXISTS user_word_state (
                word TEXT PRIMARY KEY COLLATE NOCASE,
                status TEXT DEFAULT 'new',
                reps INTEGER DEFAULT 0,
                lapses INTEGER DEFAULT 0,
                ease_factor REAL DEFAULT 2.5,
                interval_days REAL DEFAULT 0,
                due_at TEXT DEFAULT '',
                last_reviewed_at TEXT DEFAULT '',
                wrong_count INTEGER DEFAULT 0,
                in_wrong_book INTEGER DEFAULT 0,
                starred INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_logs (
                day TEXT PRIMARY KEY,
                new_count INTEGER DEFAULT 0,
                review_count INTEGER DEFAULT 0,
                spell_count INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO app_settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        self.conn.commit()

    def get_all_settings(self) -> dict[str, Any]:
        return {
            "active_book_id": self.get_setting("active_book_id", "zhuan_sheng_ben"),
            "daily_new_goal": int(self.get_setting("daily_new_goal", "20")),
            "group_size": int(self.get_setting("group_size", "10")),
            "accent": self.get_setting("accent", "us"),
            "auto_play_audio": self.get_setting("auto_play_audio", "true") == "true",
        }

    # ------------------------------------------------------------------
    # Books & Word Profiles
    # ------------------------------------------------------------------
    def list_books(self) -> list[dict[str, Any]]:
        now = utc_now_iso()
        rows = self.conn.execute(
            "SELECT * FROM books ORDER BY CASE category WHEN 'exam' THEN 0 WHEN 'built_in' THEN 1 ELSE 2 END, created_at ASC"
        ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            bid = r["id"]
            stats = self.conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN COALESCE(s.status, 'new') = 'new' THEN 1 ELSE 0 END) AS new_count,
                    SUM(CASE WHEN s.status IN ('learning', 'mastered') THEN 1 ELSE 0 END) AS learned_count,
                    SUM(CASE WHEN s.status IN ('learning', 'mastered') AND s.due_at != '' AND s.due_at <= ? THEN 1 ELSE 0 END) AS due_count,
                    SUM(CASE WHEN s.status = 'chopped' THEN 1 ELSE 0 END) AS chopped_count,
                    SUM(CASE WHEN COALESCE(s.in_wrong_book, 0) = 1 THEN 1 ELSE 0 END) AS wrong_count
                FROM book_words bw
                LEFT JOIN user_word_state s ON bw.word = s.word
                WHERE bw.book_id = ?
                """,
                (now, bid),
            ).fetchone()
            result.append(
                {
                    "id": bid,
                    "name": r["name"],
                    "description": r["description"],
                    "category": r["category"],
                    "total": stats["total"] or 0,
                    "new_count": stats["new_count"] or 0,
                    "learned_count": stats["learned_count"] or 0,
                    "due_count": stats["due_count"] or 0,
                    "chopped_count": stats["chopped_count"] or 0,
                    "wrong_count": stats["wrong_count"] or 0,
                }
            )
        return result

    def create_book(self, book_id: str, name: str, description: str = "", category: str = "custom") -> dict[str, Any]:
        now = utc_now_iso()
        self.conn.execute(
            """
            INSERT INTO books(id, name, description, category, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET name = excluded.name, description = excluded.description, updated_at = excluded.updated_at
            """,
            (book_id, name, description, category, now, now),
        )
        self.conn.commit()
        return {"id": book_id, "name": name, "description": description, "category": category}

    def upsert_word_profile(self, profile: dict[str, Any], commit: bool = True) -> None:
        now = profile.get("updated_at") or utc_now_iso()
        word = profile["word"].strip().lower()
        display_word = profile.get("display_word") or profile["word"].strip()
        self.conn.execute(
            """
            INSERT INTO word_profiles (
                word, display_word, phonetic_us, phonetic_uk, trans_json, english_def,
                root_mnemonic, sentences_json, phrases_json, derivatives_json,
                inflections_json, synonyms_json, confusables_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(word) DO UPDATE SET
                display_word = COALESCE(NULLIF(excluded.display_word, ''), word_profiles.display_word),
                phonetic_us = COALESCE(NULLIF(excluded.phonetic_us, ''), word_profiles.phonetic_us),
                phonetic_uk = COALESCE(NULLIF(excluded.phonetic_uk, ''), word_profiles.phonetic_uk),
                trans_json = CASE WHEN excluded.trans_json != '[]' THEN excluded.trans_json ELSE word_profiles.trans_json END,
                english_def = COALESCE(NULLIF(excluded.english_def, ''), word_profiles.english_def),
                root_mnemonic = COALESCE(NULLIF(excluded.root_mnemonic, ''), word_profiles.root_mnemonic),
                sentences_json = CASE WHEN excluded.sentences_json != '[]' THEN excluded.sentences_json ELSE word_profiles.sentences_json END,
                phrases_json = CASE WHEN excluded.phrases_json != '[]' THEN excluded.phrases_json ELSE word_profiles.phrases_json END,
                derivatives_json = CASE WHEN excluded.derivatives_json != '[]' THEN excluded.derivatives_json ELSE word_profiles.derivatives_json END,
                inflections_json = CASE WHEN excluded.inflections_json != '[]' THEN excluded.inflections_json ELSE word_profiles.inflections_json END,
                synonyms_json = CASE WHEN excluded.synonyms_json != '[]' THEN excluded.synonyms_json ELSE word_profiles.synonyms_json END,
                confusables_json = CASE WHEN excluded.confusables_json != '[]' THEN excluded.confusables_json ELSE word_profiles.confusables_json END,
                updated_at = excluded.updated_at
            """,
            (
                word,
                display_word,
                profile.get("phonetic_us", ""),
                profile.get("phonetic_uk", ""),
                json.dumps(profile.get("trans", []), ensure_ascii=False),
                profile.get("english_def", ""),
                profile.get("root_mnemonic", ""),
                json.dumps(profile.get("sentences", []), ensure_ascii=False),
                json.dumps(profile.get("phrases", []), ensure_ascii=False),
                json.dumps(profile.get("derivatives", []), ensure_ascii=False),
                json.dumps(profile.get("inflections", []), ensure_ascii=False),
                json.dumps(profile.get("synonyms", []), ensure_ascii=False),
                json.dumps(profile.get("confusables", []), ensure_ascii=False),
                now,
            ),
        )
        if commit:
            self.conn.commit()

    def add_word_to_book(
        self,
        book_id: str,
        word: str,
        order_index: int | None = None,
        source_sentence: str = "",
        source_sentence_cn: str = "",
        source_image: str = "",
        reopen_if_chopped: bool = False,
        commit: bool = True,
    ) -> None:
        now = utc_now_iso()
        w = word.strip().lower()
        if order_index is None:
            row = self.conn.execute(
                "SELECT COALESCE(MAX(order_index), -1) + 1 AS next_idx FROM book_words WHERE book_id = ?",
                (book_id,),
            ).fetchone()
            order_index = int(row["next_idx"])

        self.conn.execute(
            """
            INSERT INTO book_words(book_id, word, order_index, source_sentence, source_sentence_cn, source_image, added_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(book_id, word) DO UPDATE SET
                source_sentence = COALESCE(NULLIF(excluded.source_sentence, ''), book_words.source_sentence),
                source_sentence_cn = COALESCE(NULLIF(excluded.source_sentence_cn, ''), book_words.source_sentence_cn),
                source_image = COALESCE(NULLIF(excluded.source_image, ''), book_words.source_image)
            """,
            (book_id, w, order_index, source_sentence, source_sentence_cn, source_image, now),
        )

        # If word from an exam paper was previously chopped, bring it back for review!
        if reopen_if_chopped:
            state = self.conn.execute(
                "SELECT status FROM user_word_state WHERE word = ?",
                (w,),
            ).fetchone()
            if state and state["status"] == "chopped":
                self.conn.execute(
                    """
                    UPDATE user_word_state
                    SET status = 'learning', due_at = ?, in_wrong_book = 1, updated_at = ?
                    WHERE word = ?
                    """,
                    (now, now, w),
                )

        if commit:
            self.conn.commit()

    def _hydrate_word_row(self, row: sqlite3.Row) -> dict[str, Any]:
        trans = json.loads(row["trans_json"] or "[]")
        sentences = json.loads(row["sentences_json"] or "[]")
        source_sentence = row["source_sentence"] if "source_sentence" in row.keys() else ""
        source_sentence_cn = row["source_sentence_cn"] if "source_sentence_cn" in row.keys() else ""
        if source_sentence:
            # Prepend the user's exam sentence as the primary context sentence
            sentences = [{"en": source_sentence, "cn": source_sentence_cn or "", "from_exam": True}] + [
                s for s in sentences if s.get("en") != source_sentence
            ]

        return {
            "word": row["word"],
            "display_word": row["display_word"],
            "phonetic_us": row["phonetic_us"] or "",
            "phonetic_uk": row["phonetic_uk"] or "",
            "trans": trans,
            "primary_meaning": format_primary_meaning(trans),
            "english_def": row["english_def"] or "",
            "root_mnemonic": row["root_mnemonic"] or "",
            "sentences": sentences,
            "phrases": json.loads(row["phrases_json"] or "[]"),
            "derivatives": json.loads(row["derivatives_json"] or "[]"),
            "inflections": json.loads(row["inflections_json"] or "[]"),
            "synonyms": json.loads(row["synonyms_json"] or "[]"),
            "confusables": json.loads(row["confusables_json"] or "[]"),
            "status": row["status"] if "status" in row.keys() and row["status"] else "new",
            "starred": bool(row["starred"]) if "starred" in row.keys() and row["starred"] is not None else False,
            "in_wrong_book": bool(row["in_wrong_book"]) if "in_wrong_book" in row.keys() and row["in_wrong_book"] is not None else False,
            "wrong_count": int(row["wrong_count"]) if "wrong_count" in row.keys() and row["wrong_count"] is not None else 0,
            "reps": int(row["reps"]) if "reps" in row.keys() and row["reps"] is not None else 0,
            "due_at": row["due_at"] if "due_at" in row.keys() and row["due_at"] else "",
            "source_sentence": source_sentence or "",
            "source_sentence_cn": source_sentence_cn or "",
        }

    def get_word_detail(self, word: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT wp.*, s.status, s.starred, s.in_wrong_book, s.wrong_count, s.reps, s.due_at
            FROM word_profiles wp
            LEFT JOIN user_word_state s ON wp.word = s.word
            WHERE wp.word = ?
            LIMIT 1
            """,
            (word.strip().lower(),),
        ).fetchone()
        if not row:
            return None
        return self._hydrate_word_row(row)

    def get_book_words(
        self,
        book_id: str,
        search: str = "",
        status_filter: str = "all",
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        where = ["bw.book_id = ?"]
        params: list[Any] = [book_id]

        if search.strip():
            q = f"%{search.strip().lower()}%"
            where.append("(wp.word LIKE ? OR wp.trans_json LIKE ?)")
            params.extend([q, q])

        if status_filter == "new":
            where.append("COALESCE(s.status, 'new') = 'new'")
        elif status_filter == "learned":
            where.append("s.status IN ('learning', 'mastered')")
        elif status_filter == "wrong":
            where.append("COALESCE(s.in_wrong_book, 0) = 1")
        elif status_filter == "chopped":
            where.append("s.status = 'chopped'")
        elif status_filter == "starred":
            where.append("COALESCE(s.starred, 0) = 1")

        where_sql = " AND ".join(where)
        total = self.conn.execute(
            f"""
            SELECT COUNT(*) FROM book_words bw
            JOIN word_profiles wp ON bw.word = wp.word
            LEFT JOIN user_word_state s ON bw.word = s.word
            WHERE {where_sql}
            """,
            params,
        ).fetchone()[0]

        offset = max(0, (page - 1) * page_size)
        rows = self.conn.execute(
            f"""
            SELECT wp.*, bw.source_sentence, bw.source_sentence_cn,
                   s.status, s.starred, s.in_wrong_book, s.wrong_count, s.reps, s.due_at
            FROM book_words bw
            JOIN word_profiles wp ON bw.word = wp.word
            LEFT JOIN user_word_state s ON bw.word = s.word
            WHERE {where_sql}
            ORDER BY bw.order_index ASC
            LIMIT ? OFFSET ?
            """,
            params + [page_size, offset],
        ).fetchall()
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": [self._hydrate_word_row(r) for r in rows],
        }

    # ------------------------------------------------------------------
    # Study Sessions & Spaced Repetition (Baicizhan Dual Mode)
    # ------------------------------------------------------------------
    def get_dashboard(self, book_id: str | None = None) -> dict[str, Any]:
        settings = self.get_all_settings()
        active_id = book_id or settings["active_book_id"]
        books = self.list_books()
        active_book = next((b for b in books if b["id"] == active_id), books[0] if books else None)
        if active_book:
            active_id = active_book["id"]

        today = today_str()
        log = self.conn.execute("SELECT * FROM daily_logs WHERE day = ?", (today,)).fetchone()
        today_new = int(log["new_count"]) if log else 0
        today_review = int(log["review_count"]) if log else 0
        today_spell = int(log["spell_count"]) if log else 0

        # Remaining new words towards daily goal (capped by available new words in book)
        avail_new = active_book["new_count"] if active_book else 0
        need_new_today = max(0, min(avail_new, settings["daily_new_goal"] - today_new))

        rhythm = self._compute_rhythm(days=7)

        return {
            "settings": settings,
            "active_book": active_book,
            "books": books,
            "today": {
                "day": today,
                "new_done": today_new,
                "review_done": today_review,
                "spell_done": today_spell,
                "need_new_today": need_new_today,
                "need_review": active_book["due_count"] if active_book else 0,
                "streak_days": rhythm["streak_days"],
                "recent_7": rhythm["recent_7"],
            },
        }

    def _compute_rhythm(self, days: int = 7) -> dict[str, Any]:
        today_dt = datetime.now().date()
        weekday_names = ["一", "二", "三", "四", "五", "六", "日"]
        rows = self.conn.execute(
            "SELECT day, new_count, review_count, spell_count FROM daily_logs ORDER BY day DESC LIMIT 120"
        ).fetchall()
        by_day = {
            r["day"]: {
                "new_count": int(r["new_count"]),
                "review_count": int(r["review_count"]),
                "spell_count": int(r["spell_count"]),
            }
            for r in rows
        }

        def _has_activity(day_iso: str) -> bool:
            rec = by_day.get(day_iso)
            return bool(rec and (rec["new_count"] + rec["review_count"] + rec["spell_count"]) > 0)

        # Streak counts consecutive active days up to today (or yesterday if today hasn't started yet)
        streak = 0
        cursor = today_dt
        if not _has_activity(cursor.strftime("%Y-%m-%d")):
            cursor = today_dt - timedelta(days=1)
        while _has_activity(cursor.strftime("%Y-%m-%d")):
            streak += 1
            cursor = cursor - timedelta(days=1)

        recent_7: list[dict[str, Any]] = []
        for offset in range(days - 1, -1, -1):
            d = today_dt - timedelta(days=offset)
            iso = d.strftime("%Y-%m-%d")
            rec = by_day.get(iso, {"new_count": 0, "review_count": 0, "spell_count": 0})
            total = rec["new_count"] + rec["review_count"] + rec["spell_count"]
            recent_7.append(
                {
                    "day": iso,
                    "weekday": weekday_names[d.weekday()],
                    "new_count": rec["new_count"],
                    "review_count": rec["review_count"],
                    "spell_count": rec["spell_count"],
                    "active": total > 0,
                    "is_today": offset == 0,
                }
            )
        return {"streak_days": streak, "recent_7": recent_7}

    def _get_distractor_pool(self, book_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT wp.word, wp.display_word, wp.trans_json
            FROM book_words bw
            JOIN word_profiles wp ON bw.word = wp.word
            WHERE bw.book_id = ?
            LIMIT 1200
            """,
            (book_id,),
        ).fetchall()
        pool = [
            {
                "word": r["word"],
                "display_word": r["display_word"],
                "trans": json.loads(r["trans_json"] or "[]"),
            }
            for r in rows
        ]
        # Supplement from global word_profiles if a custom exam book is small (< 40 words)
        if len(pool) < 60:
            extra_rows = self.conn.execute(
                "SELECT word, display_word, trans_json FROM word_profiles WHERE trans_json != '[]' LIMIT 500"
            ).fetchall()
            existing = {p["word"].lower() for p in pool}
            for r in extra_rows:
                if r["word"].lower() not in existing:
                    pool.append(
                        {
                            "word": r["word"],
                            "display_word": r["display_word"],
                            "trans": json.loads(r["trans_json"] or "[]"),
                        }
                    )
        return pool

    def build_study_session(
        self,
        book_id: str,
        mode: str = "new",
        group_size: int = 10,
        scope: str = "normal",
    ) -> dict[str, Any]:
        """
        Build a 10-word study group for either:
        - mode='new': unlearned words in the book (status = 'new')
        - mode='review': due words (status in learning/mastered & due_at <= now),
          or 'wrong' book words, or 'free' (all learned words) if requested.
        """
        now = utc_now_iso()
        if mode == "new":
            rows = self.conn.execute(
                """
                SELECT wp.*, bw.source_sentence, bw.source_sentence_cn,
                       s.status, s.starred, s.in_wrong_book, s.wrong_count, s.reps, s.due_at
                FROM book_words bw
                JOIN word_profiles wp ON bw.word = wp.word
                LEFT JOIN user_word_state s ON bw.word = s.word
                WHERE bw.book_id = ?
                  AND COALESCE(s.status, 'new') = 'new'
                  AND wp.trans_json != '[]'
                ORDER BY bw.order_index ASC
                LIMIT ?
                """,
                (book_id, group_size),
            ).fetchall()
            total_pending = self.conn.execute(
                """
                SELECT COUNT(*) FROM book_words bw
                JOIN word_profiles wp ON bw.word = wp.word
                LEFT JOIN user_word_state s ON bw.word = s.word
                WHERE bw.book_id = ? AND COALESCE(s.status, 'new') = 'new' AND wp.trans_json != '[]'
                """,
                (book_id,),
            ).fetchone()[0]
        elif scope == "wrong":
            rows = self.conn.execute(
                """
                SELECT wp.*, bw.source_sentence, bw.source_sentence_cn,
                       s.status, s.starred, s.in_wrong_book, s.wrong_count, s.reps, s.due_at
                FROM book_words bw
                JOIN word_profiles wp ON bw.word = wp.word
                JOIN user_word_state s ON bw.word = s.word
                WHERE bw.book_id = ? AND s.in_wrong_book = 1 AND s.status != 'chopped'
                ORDER BY s.wrong_count DESC, bw.order_index ASC
                LIMIT ?
                """,
                (book_id, group_size),
            ).fetchall()
            total_pending = self.conn.execute(
                """
                SELECT COUNT(*) FROM book_words bw
                JOIN user_word_state s ON bw.word = s.word
                WHERE bw.book_id = ? AND s.in_wrong_book = 1 AND s.status != 'chopped'
                """,
                (book_id,),
            ).fetchone()[0]
        else:
            # Due words first; if scope=='all_learned' allow reviewing all learned words freely
            if scope == "all_learned":
                cond = "s.status IN ('learning', 'mastered')"
                params_q: list[Any] = [book_id, group_size]
                params_c: list[Any] = [book_id]
            else:
                cond = "s.status IN ('learning', 'mastered') AND s.due_at != '' AND s.due_at <= ?"
                params_q = [book_id, now, group_size]
                params_c = [book_id, now]

            rows = self.conn.execute(
                f"""
                SELECT wp.*, bw.source_sentence, bw.source_sentence_cn,
                       s.status, s.starred, s.in_wrong_book, s.wrong_count, s.reps, s.due_at
                FROM book_words bw
                JOIN word_profiles wp ON bw.word = wp.word
                JOIN user_word_state s ON bw.word = s.word
                WHERE bw.book_id = ? AND {cond}
                ORDER BY s.due_at ASC, bw.order_index ASC
                LIMIT ?
                """,
                params_q,
            ).fetchall()
            total_pending = self.conn.execute(
                f"""
                SELECT COUNT(*) FROM book_words bw
                JOIN user_word_state s ON bw.word = s.word
                WHERE bw.book_id = ? AND {cond}
                """,
                params_c,
            ).fetchone()[0]

        pool = self._get_distractor_pool(book_id)
        cards: list[dict[str, Any]] = []
        for r in rows:
            w = self._hydrate_word_row(r)
            correct_opt = {"word": w["display_word"], "meaning": w["primary_meaning"], "is_correct": True}
            distractors = [
                {"word": d["word"], "meaning": d["meaning"], "is_correct": False}
                for d in _pick_distractors(w, pool, count=3)
            ]
            options = [correct_opt] + distractors
            random.shuffle(options)
            w["options"] = options
            cards.append(w)

        return {
            "book_id": book_id,
            "mode": mode,
            "scope": scope,
            "total_pending": total_pending,
            "group_size": len(cards),
            "words": cards,
        }

    def record_word_result(
        self,
        word: str,
        outcome: str,  # 'pass_clean' | 'pass_with_errors' | 'chop' | 'spell_pass' | 'spell_fail'
        mode: str = "new",
    ) -> dict[str, Any]:
        """Update SM-2 / Ebbinghaus scheduling state and daily stats."""
        now_dt = datetime.now()
        now = now_dt.strftime("%Y-%m-%d %H:%M:%S")
        today = now_dt.strftime("%Y-%m-%d")
        w = word.strip().lower()

        row = self.conn.execute(
            "SELECT * FROM user_word_state WHERE word = ?",
            (w,),
        ).fetchone()

        status = row["status"] if row else "new"
        reps = int(row["reps"]) if row else 0
        lapses = int(row["lapses"]) if row else 0
        ef = float(row["ease_factor"]) if row else 2.5
        interval = float(row["interval_days"]) if row else 0.0
        wrong_count = int(row["wrong_count"]) if row else 0
        in_wrong = int(row["in_wrong_book"]) if row else 0
        starred = int(row["starred"]) if row else 0
        due_at = row["due_at"] if row else ""

        if outcome == "chop":
            status = "chopped"
            due_at = ""
            in_wrong = 0
        elif outcome == "pass_clean":
            if status == "new":
                status = "learning"
                reps = 1
                interval = 1.0  # First review tomorrow!
            else:
                reps += 1
                if reps == 1:
                    interval = 1.0
                elif reps == 2:
                    interval = 3.0
                else:
                    interval = round(min(180.0, max(1.0, interval * ef)), 1)
                ef = min(2.8, ef + 0.05)
                if interval >= 21:
                    status = "mastered"
            due_at = (now_dt + timedelta(days=interval)).strftime("%Y-%m-%d %H:%M:%S")
            # Clear wrong-book flag after clean review/spelling pass
            if mode == "review":
                in_wrong = 0
        elif outcome == "pass_with_errors":
            status = "learning"
            reps = max(0, reps)
            lapses += 1
            wrong_count += 1
            in_wrong = 1
            ef = max(1.3, ef - 0.2)
            # Re-review in 4 hours (same day / next session) when learned with mistakes
            interval = 0.25
            due_at = (now_dt + timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S")
        elif outcome == "spell_pass":
            # Completing spelling stage boosts confidence slightly
            if status == "new":
                status = "learning"
            reps += 1
            interval = max(1.0, round(min(180.0, max(1.0, interval * ef if interval >= 1 else 2.0)), 1))
            due_at = (now_dt + timedelta(days=interval)).strftime("%Y-%m-%d %H:%M:%S")
            in_wrong = 0
        elif outcome == "spell_fail":
            lapses += 1
            wrong_count += 1
            in_wrong = 1
            ef = max(1.3, ef - 0.15)
            interval = 0.5
            due_at = (now_dt + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")

        self.conn.execute(
            """
            INSERT INTO user_word_state(
                word, status, reps, lapses, ease_factor, interval_days,
                due_at, last_reviewed_at, wrong_count, in_wrong_book, starred, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(word) DO UPDATE SET
                status = excluded.status,
                reps = excluded.reps,
                lapses = excluded.lapses,
                ease_factor = excluded.ease_factor,
                interval_days = excluded.interval_days,
                due_at = excluded.due_at,
                last_reviewed_at = excluded.last_reviewed_at,
                wrong_count = excluded.wrong_count,
                in_wrong_book = excluded.in_wrong_book,
                starred = excluded.starred,
                updated_at = excluded.updated_at
            """,
            (w, status, reps, lapses, ef, interval, due_at, now, wrong_count, in_wrong, starred, now),
        )

        # Update daily counters
        inc_new = 1 if (mode == "new" and outcome in ("pass_clean", "pass_with_errors", "chop")) else 0
        inc_rev = 1 if (mode == "review" and outcome in ("pass_clean", "pass_with_errors", "chop")) else 0
        inc_spl = 1 if outcome == "spell_pass" else 0
        self.conn.execute(
            """
            INSERT INTO daily_logs(day, new_count, review_count, spell_count, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET
                new_count = daily_logs.new_count + excluded.new_count,
                review_count = daily_logs.review_count + excluded.review_count,
                spell_count = daily_logs.spell_count + excluded.spell_count,
                updated_at = excluded.updated_at
            """,
            (today, inc_new, inc_rev, inc_spl, now),
        )
        self.conn.commit()
        return {"word": w, "status": status, "due_at": due_at, "in_wrong_book": bool(in_wrong)}

    def toggle_star(self, word: str) -> bool:
        now = utc_now_iso()
        w = word.strip().lower()
        row = self.conn.execute("SELECT starred FROM user_word_state WHERE word = ?", (w,)).fetchone()
        new_val = 0 if (row and row["starred"]) else 1
        if row:
            self.conn.execute(
                "UPDATE user_word_state SET starred = ?, updated_at = ? WHERE word = ?",
                (new_val, now, w),
            )
        else:
            self.conn.execute(
                "INSERT INTO user_word_state(word, status, starred, updated_at) VALUES (?, 'new', ?, ?)",
                (w, new_val, now),
            )
        self.conn.commit()
        return bool(new_val)

    def reset_book_progress(self, book_id: str) -> int:
        """Reset learning status and review schedule for all words in a book (keeps starred marks)."""
        now = utc_now_iso()
        cur = self.conn.execute(
            """
            UPDATE user_word_state
            SET status = 'new',
                reps = 0,
                lapses = 0,
                ease_factor = 2.5,
                interval_days = 0.0,
                due_at = '',
                last_reviewed_at = '',
                wrong_count = 0,
                in_wrong_book = 0,
                updated_at = ?
            WHERE word IN (SELECT word FROM book_words WHERE book_id = ?)
            """,
            (now, book_id),
        )
        self.conn.commit()
        return cur.rowcount
