from __future__ import annotations

import argparse
import csv
import io
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
import requests

from .config import PROJECT_ROOT

ProgressCallback = Callable[[str, float | None], None]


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


def _download_to_file(
    urls: list[str],
    dest_path: Path,
    label: str,
    progress_cb: ProgressCallback | None = None,
) -> Path:
    last_err: Exception | None = None
    for url in urls:
        try:
            msg = f"正在下载 {label}: {url}"
            if progress_cb:
                progress_cb(msg, 0.0)
            else:
                print(msg)
            with requests.get(url, timeout=60, stream=True) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("Content-Length", "0") or 0)
                downloaded = 0
                last_reported_pct = -1
                with open(dest_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=1024 * 128):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)
                            if total > 0:
                                pct = int(downloaded * 100 / total)
                                if progress_cb:
                                    if pct >= last_reported_pct + 5 or pct == 100:
                                        last_reported_pct = pct
                                        progress_cb(
                                            f"下载进度: {downloaded / 1024 / 1024:.1f} MB / {total / 1024 / 1024:.1f} MB ({pct}%)",
                                            min(0.85, (downloaded / total) * 0.85),
                                        )
                                else:
                                    print(
                                        f"\r  进度: {downloaded / 1024 / 1024:.1f} MB / {total / 1024 / 1024:.1f} MB ({pct}%)",
                                        end="",
                                        flush=True,
                                    )
            if total > 0 and not progress_cb:
                print()
            return dest_path
        except Exception as exc:
            err_msg = f"下载失败 ({exc})，尝试备用源..."
            if progress_cb:
                progress_cb(err_msg, None)
            else:
                print(f"\n  {err_msg}")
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
            if code == "0":
                rows_to_insert.append((base_lower, target))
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
    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(tmp_db)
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
        conn = None

        os.replace(tmp_db, db_path)
        print(f"词形反查表构建完成（{lemma_cnt} 条映射），词库已保存到: {db_path}")
    except Exception:
        if conn is not None:
            conn.close()
        if tmp_db.exists():
            tmp_db.unlink()
        raise


def init_db_from_full_zip_file(
    zip_path: Path,
    db_path: Path,
    progress_cb: ProgressCallback | None = None,
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = db_path.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    conn: sqlite3.Connection | None = None
    try:
        if progress_cb:
            progress_cb("正在解压 ECDICT SQLite 数据库...", 0.88)
        with zipfile.ZipFile(zip_path) as zf:
            db_members = [name for name in zf.namelist() if name.lower().endswith(".db")]
            if not db_members:
                raise RuntimeError("压缩包中未找到 .db 文件")
            with zf.open(db_members[0]) as src, open(tmp_db, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)

        conn = sqlite3.connect(tmp_db)
        cur = conn.cursor()
        cur.execute("CREATE INDEX IF NOT EXISTS idx_stardict_word_lower ON stardict(LOWER(word))")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_stardict_sw ON stardict(sw)")
        conn.commit()
        index_msg = "完整版 ECDICT SQLite 解压完成，正在构建词形变化反查表..."
        if progress_cb:
            progress_cb(index_msg, 0.93)
        else:
            print(index_msg)
        lemma_cnt = build_lemma_index(conn)
        conn.close()
        conn = None

        os.replace(tmp_db, db_path)
        done_msg = f"词形反查表构建完成（{lemma_cnt} 条映射），词库已保存到: {db_path}"
        if progress_cb:
            progress_cb(done_msg, 1.0)
        else:
            print(done_msg)
    except Exception:
        if conn is not None:
            conn.close()
        if tmp_db.exists():
            tmp_db.unlink()
        raise


def setup_ecdict(
    db_path: Path,
    full: bool = True,
    progress_cb: ProgressCallback | None = None,
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=db_path.parent) as tmp_dir:
        tmp_dir_path = Path(tmp_dir)
        if full:
            zip_file = _download_to_file(
                FULL_SQLITE_ZIP_URLS,
                tmp_dir_path / "ecdict.zip",
                "ECDICT 完整版 (77万词条)",
                progress_cb=progress_cb,
            )
            init_db_from_full_zip_file(zip_file, db_path, progress_cb=progress_cb)
        else:
            csv_file = _download_to_file(
                MINI_CSV_URLS,
                tmp_dir_path / "ecdict.mini.csv",
                "ECDICT 精简示例版",
                progress_cb=progress_cb,
            )
            init_db_from_csv_bytes(csv_file.read_bytes(), db_path)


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
