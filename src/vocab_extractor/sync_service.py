from __future__ import annotations

import json
import socket
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .audio_service import fetch_or_cache_audio
from .study_db import StudyDB, utc_now_iso


def _is_private_lan_ip(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    return (a == 192 and b == 168) or a == 10 or (a == 172 and 16 <= b <= 31)


def get_lan_ip() -> str:
    """Detect the host's real Wi-Fi/hotspot LAN IPv4 address (skipping VPN TUN adapters)."""
    candidates: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                candidates.append(ip)
    except Exception:
        pass

    for ip in candidates:
        if _is_private_lan_ip(ip):
            return ip

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        if ip and not ip.startswith("127.") and not ip.startswith("198.18."):
            return ip
    except Exception:
        pass
    finally:
        s.close()

    return candidates[0] if candidates else "127.0.0.1"


def export_sync_payload(study_db: StudyDB, since: str = "") -> dict[str, Any]:
    """Export incremental study state, books, book_words, and word_profiles changed since `since`."""
    where_state = "WHERE updated_at > ?" if since else ""
    params = (since,) if since else ()

    states = [
        dict(r)
        for r in study_db.conn.execute(f"SELECT * FROM user_word_state {where_state}", params).fetchall()
    ]
    books = [
        dict(r)
        for r in study_db.conn.execute("SELECT * FROM books").fetchall()
    ]
    book_words = [
        dict(r)
        for r in study_db.conn.execute(
            "SELECT * FROM book_words" + (" WHERE added_at > ?" if since else ""),
            params,
        ).fetchall()
    ]
    profiles = [
        dict(r)
        for r in study_db.conn.execute(
            "SELECT * FROM word_profiles" + (" WHERE updated_at > ?" if since else ""),
            params,
        ).fetchall()
    ]
    daily_logs = [
        dict(r)
        for r in study_db.conn.execute(
            "SELECT * FROM daily_logs" + (" WHERE updated_at > ?" if since else ""),
            params,
        ).fetchall()
    ]
    return {
        "server_time": utc_now_iso(),
        "books": books,
        "book_words": book_words,
        "word_profiles": profiles,
        "user_word_state": states,
        "daily_logs": daily_logs,
    }


def merge_sync_payload(study_db: StudyDB, payload: dict[str, Any]) -> dict[str, int]:
    """Last-write-wins timestamp merge for bidirectional LAN sync with Android app."""
    conn = study_db.conn
    merged_states = 0
    merged_words = 0

    for b in payload.get("books") or []:
        conn.execute(
            """
            INSERT INTO books(id, name, description, category, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = CASE WHEN excluded.updated_at > books.updated_at THEN excluded.name ELSE books.name END,
                description = CASE WHEN excluded.updated_at > books.updated_at THEN excluded.description ELSE books.description END,
                updated_at = MAX(books.updated_at, excluded.updated_at)
            """,
            (b["id"], b["name"], b.get("description", ""), b.get("category", "custom"), b["created_at"], b["updated_at"]),
        )

    for p in payload.get("word_profiles") or []:
        study_db.upsert_word_profile(
            {
                "word": p["word"],
                "display_word": p["display_word"],
                "phonetic_us": p.get("phonetic_us", ""),
                "phonetic_uk": p.get("phonetic_uk", ""),
                "trans": json.loads(p["trans_json"]) if isinstance(p.get("trans_json"), str) else p.get("trans", []),
                "english_def": p.get("english_def", ""),
                "root_mnemonic": p.get("root_mnemonic", ""),
                "sentences": json.loads(p["sentences_json"]) if isinstance(p.get("sentences_json"), str) else p.get("sentences", []),
                "phrases": json.loads(p["phrases_json"]) if isinstance(p.get("phrases_json"), str) else p.get("phrases", []),
                "derivatives": json.loads(p["derivatives_json"]) if isinstance(p.get("derivatives_json"), str) else p.get("derivatives", []),
                "inflections": json.loads(p["inflections_json"]) if isinstance(p.get("inflections_json"), str) else p.get("inflections", []),
                "synonyms": json.loads(p["synonyms_json"]) if isinstance(p.get("synonyms_json"), str) else p.get("synonyms", []),
                "confusables": json.loads(p["confusables_json"]) if isinstance(p.get("confusables_json"), str) else p.get("confusables", []),
                "updated_at": p.get("updated_at", utc_now_iso()),
            },
            commit=False,
        )

    for bw in payload.get("book_words") or []:
        study_db.add_word_to_book(
            bw["book_id"],
            bw["word"],
            order_index=bw.get("order_index"),
            source_sentence=bw.get("source_sentence", ""),
            source_sentence_cn=bw.get("source_sentence_cn", ""),
            source_image=bw.get("source_image", ""),
            commit=False,
        )
        merged_words += 1

    for st in payload.get("user_word_state") or []:
        w = st["word"].strip().lower()
        existing = conn.execute("SELECT updated_at FROM user_word_state WHERE word = ?", (w,)).fetchone()
        if existing and existing["updated_at"] >= st.get("updated_at", ""):
            continue
        conn.execute(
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
                wrong_count = MAX(user_word_state.wrong_count, excluded.wrong_count),
                in_wrong_book = excluded.in_wrong_book,
                starred = excluded.starred,
                updated_at = excluded.updated_at
            """,
            (
                w,
                st.get("status", "new"),
                int(st.get("reps", 0)),
                int(st.get("lapses", 0)),
                float(st.get("ease_factor", 2.5)),
                float(st.get("interval_days", 0.0)),
                st.get("due_at", ""),
                st.get("last_reviewed_at", ""),
                int(st.get("wrong_count", 0)),
                int(st.get("in_wrong_book", 0)),
                int(st.get("starred", 0)),
                st.get("updated_at", utc_now_iso()),
            ),
        )
        merged_states += 1

    for dl in payload.get("daily_logs") or []:
        conn.execute(
            """
            INSERT INTO daily_logs(day, new_count, review_count, spell_count, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET
                new_count = MAX(daily_logs.new_count, excluded.new_count),
                review_count = MAX(daily_logs.review_count, excluded.review_count),
                spell_count = MAX(daily_logs.spell_count, excluded.spell_count),
                updated_at = MAX(daily_logs.updated_at, excluded.updated_at)
            """,
            (
                dl["day"],
                int(dl.get("new_count", 0)),
                int(dl.get("review_count", 0)),
                int(dl.get("spell_count", 0)),
                dl.get("updated_at", utc_now_iso()),
            ),
        )

    conn.commit()
    return {"merged_words": merged_words, "merged_states": merged_states}


class LanSyncServer:
    """In-app LAN-only HTTP API server for syncing with the native Android app (no web frontend)."""

    def __init__(self, study_db_path: Path, port: int = 8765) -> None:
        self.study_db_path = study_db_path
        self.port = port
        self._lock = threading.RLock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._db: StudyDB | None = None
        self.on_sync_event = None  # optional callback(str)

    @property
    def is_running(self) -> bool:
        return self._server is not None

    def get_sync_url(self) -> str:
        return f"http://{get_lan_ip()}:{self.port}"

    def start(self) -> str:
        if self._server is not None:
            return self.get_sync_url()

        self._db = StudyDB(self.study_db_path)
        parent = self

        class SyncHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _send_json(self, data: Any, status: int = 200) -> None:
                raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                qs = parse_qs(parsed.query)
                try:
                    if parsed.path == "/api/sync/ping":
                        return self._send_json({"ok": True, "app": "EnglishStudy-LAN-Sync", "time": utc_now_iso()})

                    if parsed.path == "/api/sync/export":
                        since = qs.get("since", [""])[0]
                        with parent._lock:
                            assert parent._db is not None
                            payload = export_sync_payload(parent._db, since=since)
                        if parent.on_sync_event:
                            parent.on_sync_event(f"手机端拉取了同步数据（词条 {len(payload['book_words'])} / 进度 {len(payload['user_word_state'])}）")
                        return self._send_json(payload)

                    if parsed.path.startswith("/api/audio/"):
                        parts = parsed.path[len("/api/audio/") :].strip("/").split("/", 1)
                        if len(parts) == 2:
                            accent, word = parts[0], unquote(parts[1])
                            if word.lower().endswith(".mp3"):
                                word = word[:-4]
                            f = fetch_or_cache_audio(word, accent)
                            if f and f.exists():
                                raw = f.read_bytes()
                                self.send_response(200)
                                self.send_header("Content-Type", "audio/mpeg")
                                self.send_header("Content-Length", str(len(raw)))
                                self.end_headers()
                                self.wfile.write(raw)
                                return
                        return self._send_json({"ok": False}, status=404)

                    return self._send_json({"error": "Not found"}, status=404)
                except Exception as exc:
                    return self._send_json({"ok": False, "error": str(exc)}, status=500)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                try:
                    length = int(self.headers.get("Content-Length", "0") or 0)
                    body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                    if parsed.path == "/api/sync/merge":
                        since = str(body.get("since", ""))
                        with parent._lock:
                            assert parent._db is not None
                            stats = merge_sync_payload(parent._db, body)
                            server_delta = export_sync_payload(parent._db, since=since)
                        if parent.on_sync_event:
                            parent.on_sync_event(f"完成双向同步：合并进度 {stats['merged_states']} 条，词条 {stats['merged_words']} 条")
                        return self._send_json({"ok": True, "stats": stats, "server_delta": server_delta})
                    return self._send_json({"error": "Not found"}, status=404)
                except Exception as exc:
                    return self._send_json({"ok": False, "error": str(exc)}, status=500)

        self._server = ThreadingHTTPServer(("0.0.0.0", self.port), SyncHandler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.get_sync_url()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._db is not None:
            self._db.close()
            self._db = None
