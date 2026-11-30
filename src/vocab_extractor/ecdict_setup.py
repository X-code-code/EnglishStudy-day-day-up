from __future__ import annotations

import argparse
import csv
import io
import re
import sqlite3
import zipfile
from pathlib import Path
import requests

from .config import PROJECT_ROOT


MINI_CSV_URLS = [
    "https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.mini.csv",
    "https://ghfast.top/https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.mini.csv",
]

FULL_SQLITE_ZIP_URLS = [
    "https://github.com/skywind3000/ECDICT/releases/download/1.0.28/ecdict-sqlite-28.zip",
    "https://ghfast.top/https://github.com/skywind3000/ECDICT/releases/download/1.0.28/ecdict-sqlite-28.zip",
]


def strip_word(word: str) -> str:
    """ECDICT standard stripped-word normalization (alphanumeric lowercase only)."""
    return re.sub(r"[^a-z0-9]", "", word.lower())


def _download_bytes(urls: list[str], label: str) -> bytes:
    last_err: Exception | None = None
    for url in urls:
        try:
            print(f"正在下载 {label}: {url}")
            resp = requests.get(url, timeout=60, stream=True)
            resp.raise_for_status()
            chunks: list[bytes] = []
            total = int(resp.headers.get("Content-Length", "0") or 0)
            downloaded = 0
            for chunk in resp.iter_content(chunk_size=1024 * 128):
                if chunk:
                    chunks.append(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = downloaded * 100 / total
                        print(f"\r  进度: {downloaded / 1024 / 1024:.1f} MB / {total / 1024 / 1024:.1f} MB ({pct:.0f}%)", end="", flush=True)
            if total > 0:
                print()
            return b"".join(chunks)
        except Exception as exc:
            print(f"\n  下载失败 ({exc})，尝试备用源...")
            last_err = exc
    raise RuntimeError(f"所有下载源均失败: {last_err}")


def build_lemma_index(conn: sqlite3.Connection) -> int:
    """
    Build `lemma_map(form, lemma)` from ECDICT's `exchange` column so inflected
    words (running, went, children, better...) map back to their base lemma.
    """
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS lemma_map")
    cur.execute(
        """
        CREATE TABLE lemma_map (
            form TEXT NOT NULL,
            lemma TEXT NOT NULL,
            PRIMARY KEY (form, lemma)
        )
        """
    )

    cur.execute("SELECT word, exchange FROM stardict WHERE exchange IS NOT NULL AND exchange != ''")
    rows_to_insert: list[tuple[str, str]] = []
    batch_size = 50_000
    inserted = 0

    for word, exchange in cur.fetchall():
        base = word.strip()
        base_lower = base.lower()
        for part in exchange.split("/"):
            if ":" not in part:
                continue
            code, target = part.split(":", 1)
            code = code.strip()
            target = target.strip()
            if not target:
                continue
            # '0' means lemma of this word (e.g. word='ran', exchange='0:run/1:p')
            if code == "0":
                rows_to_insert.append((base_lower, target))
            # p(past), d(past participle), i(ing), 3(3rd singular), r(comp), t(super), s(plural)
            elif code in ("p", "d", "i", "3", "r", "t", "s"):
                rows_to_insert.append((target.lower(), base))

        if len(rows_to_insert) >= batch_size:
            cur.executemany("INSERT OR IGNORE INTO lemma_map(form, lemma) VALUES (?, ?)", rows_to_insert)
            inserted += len(rows_to_insert)
            rows_to_insert.clear()

    if rows_to_insert:
        cur.executemany("INSERT OR IGNORE INTO lemma_map(form, lemma) VALUES (?, ?)", rows_to_insert)
        inserted += len(rows_to_insert)

    cur.execute("CREATE INDEX IF NOT EXISTS idx_lemma_form ON lemma_map(form)")
    conn.commit()
    return inserted


def init_db_from_csv_bytes(csv_bytes: bytes, db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE stardict (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word TEXT NOT NULL COLLATE NOCASE UNIQUE,
            sw TEXT NOT NULL COLLATE NOCASE,
            phonetic TEXT,
            definition TEXT,
            translation TEXT,
            pos TEXT,
            collins INTEGER DEFAULT 0,
            oxford INTEGER DEFAULT 0,
            tag TEXT,
            bnc INTEGER DEFAULT 0,
            frq INTEGER DEFAULT 0,
            exchange TEXT,
            detail TEXT,
            audio TEXT
        )
        """
    )

    text_stream = io.StringIO(csv_bytes.decode("utf-8-sig", errors="replace"))
    reader = csv.DictReader(text_stream)
    batch: list[tuple] = []
    count = 0

    def _to_int(val: str | None) -> int:
        try:
            return int(val or 0)
        except ValueError:
            return 0

    for row in reader:
        word = (row.get("word") or "").strip()
        if not word:
            continue
        batch.append(
            (
                word,
                strip_word(word),
                (row.get("phonetic") or "").strip(),
                (row.get("definition") or "").strip(),
                (row.get("translation") or "").strip(),
                (row.get("pos") or "").strip(),
                _to_int(row.get("collins")),
                _to_int(row.get("oxford")),
                (row.get("tag") or "").strip(),
                _to_int(row.get("bnc")),
                _to_int(row.get("frq")),
                (row.get("exchange") or "").strip(),
                (row.get("detail") or "").strip(),
                (row.get("audio") or "").strip(),
            )
        )
        if len(batch) >= 20_000:
            cur.executemany(
                """
                INSERT OR IGNORE INTO stardict
                (word, sw, phonetic, definition, translation, pos, collins, oxford, tag, bnc, frq, exchange, detail, audio)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            count += len(batch)
            batch.clear()

    if batch:
        cur.executemany(
            """
            INSERT OR IGNORE INTO stardict
            (word, sw, phonetic, definition, translation, pos, collins, oxford, tag, bnc, frq, exchange, detail, audio)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
        count += len(batch)

    cur.execute("CREATE INDEX IF NOT EXISTS idx_stardict_word_lower ON stardict(LOWER(word))")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_stardict_sw ON stardict(sw)")
    conn.commit()
    print(f"已导入词条: {count} 条，正在构建词形变化反查表...")
    lemma_cnt = build_lemma_index(conn)
    conn.close()
    print(f"词形反查表构建完成（{lemma_cnt} 条映射），词库已保存到: {db_path}")


def init_db_from_full_zip(zip_bytes: bytes, db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        db_members = [name for name in zf.namelist() if name.lower().endswith(".db")]
        if not db_members:
            raise RuntimeError("压缩包中未找到 .db 文件")
        with zf.open(db_members[0]) as src, open(db_path, "wb") as dst:
            dst.write(src.read())

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("CREATE INDEX IF NOT EXISTS idx_stardict_word_lower ON stardict(LOWER(word))")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_stardict_sw ON stardict(sw)")
    conn.commit()
    print("完整版 ECDICT SQLite 解压完成，正在构建词形变化反查表...")
    lemma_cnt = build_lemma_index(conn)
    conn.close()
    print(f"词形反查表构建完成（{lemma_cnt} 条映射），词库已保存到: {db_path}")


def setup_ecdict(db_path: Path, full: bool = True) -> None:
    if full:
        raw = _download_bytes(FULL_SQLITE_ZIP_URLS, "ECDICT 完整版 (77万词条)")
        init_db_from_full_zip(raw, db_path)
    else:
        raw = _download_bytes(MINI_CSV_URLS, "ECDICT 精简示例版")
        init_db_from_csv_bytes(raw, db_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="下载并初始化本地 ECDICT SQLite 词库")
    parser.add_argument(
        "--db",
        default=str(PROJECT_ROOT / "data" / "ecdict.db"),
        help="目标 SQLite 文件路径（默认 data/ecdict.db）",
    )
    parser.add_argument(
        "--mini",
        action="store_true",
        help="仅下载极简示例词表（仅用于测试）",
    )
    args = parser.parse_args()
    setup_ecdict(Path(args.db), full=not args.mini)


if __name__ == "__main__":
    main()
