from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

import requests
from openai import OpenAI

from .book_builder import build_profile_from_sources, ensure_builtin_books
from .cleaner import clean_word_text
from .config import PLACEHOLDER_API_KEY, PROJECT_ROOT, load_config
from .dictionary import DictionaryService
from .ecdict_setup import setup_ecdict
from .study_db import StudyDB, utc_now_iso


FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
AUDIO_CACHE_DIR = PROJECT_ROOT / "data" / "audio"
STUDY_DB_PATH = PROJECT_ROOT / "data" / "study.db"

_SAFE_WORD_FILE_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _is_private_lan_ip(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    if a == 192 and b == 168:
        return True
    if a == 10:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    return False


def get_lan_ip() -> str:
    """Best-effort detection of the host's real LAN IPv4 address (skipping VPN/TUN 198.18.x.x)."""
    # 1. Inspect local interface addresses first so VPN TUN adapters don't shadow Wi-Fi/hotspot IP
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

    # 2. Fallback: outbound UDP probe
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


def _fetch_or_cache_audio(word: str, accent: str) -> Path | None:
    clean = word.strip().lower()
    if not clean or len(clean) > 64:
        return None
    acc = "uk" if accent == "uk" else "us"
    voice_type = "1" if acc == "uk" else "2"
    safe_name = _SAFE_WORD_FILE_RE.sub("_", clean).strip("_")
    if not safe_name:
        return None

    target_dir = AUDIO_CACHE_DIR / acc
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / f"{safe_name}.mp3"
    if target_file.exists() and target_file.stat().st_size > 400:
        return target_file

    url = f"https://dict.youdao.com/dictvoice?audio={quote(clean)}&type={voice_type}"
    try:
        resp = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        if resp.ok and len(resp.content) > 400:
            tmp_file = target_file.with_suffix(".mp3.tmp")
            tmp_file.write_bytes(resp.content)
            os.replace(tmp_file, target_file)
            return target_file
    except Exception:
        pass
    return None


class StudyAppContext:
    def __init__(self, port: int = 8765) -> None:
        self.port = port
        self.config = load_config()
        if not self.config.dict_db_path.exists():
            print(f"首次启动：正在初始化本地 ECDICT 词库 ({self.config.dict_db_path})...")
            setup_ecdict(self.config.dict_db_path, full=True)

        self.study_db = StudyDB(STUDY_DB_PATH)
        ensure_builtin_books(self.study_db, self.config.dict_db_path)

        self.ecdict_conn: sqlite3.Connection | None = None
        if self.config.dict_db_path.exists():
            self.ecdict_conn = sqlite3.connect(self.config.dict_db_path, check_same_thread=False)
            self.ecdict_conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()

    def lookup_ecdict_row(self, word: str) -> sqlite3.Row | None:
        if not self.ecdict_conn:
            return None
        with self._lock:
            row = self.ecdict_conn.execute(
                "SELECT * FROM stardict WHERE LOWER(word) = ? LIMIT 1",
                (word.strip().lower(),),
            ).fetchone()
            return row

    def ensure_word_in_profiles(self, word: str) -> dict[str, Any]:
        w = word.strip().lower()
        existing = self.study_db.get_word_detail(w)
        if existing:
            return existing
        ec_row = self.lookup_ecdict_row(w)
        prof = build_profile_from_sources(w, ec_row, None)
        if not prof["trans"] and self.config.online_fallback:
            svc = DictionaryService(self.config.dict_db_path, online_fallback=True)
            try:
                hit = svc.lookup(w)
                if hit.translation:
                    prof["trans"] = [{"pos": "", "cn": line} for line in hit.translation.splitlines() if line.strip()]
                if hit.phonetic and not prof["phonetic_us"]:
                    prof["phonetic_us"] = hit.phonetic
                    prof["phonetic_uk"] = hit.phonetic
                if hit.example:
                    prof["sentences"] = [{"en": hit.example, "cn": ""}]
            finally:
                svc.close()
        self.study_db.upsert_word_profile(prof)
        return self.study_db.get_word_detail(w) or prof

    def enrich_word_with_ai(self, word: str) -> dict[str, Any]:
        """Use configured LLM (Bailian/Ollama) to generate missing root mnemonic, bilingual sentence, phrases, etc."""
        detail = self.ensure_word_in_profiles(word)
        cfg = load_config()
        if cfg.provider == "bailian" and (not cfg.api_key or cfg.api_key == PLACEHOLDER_API_KEY):
            raise ValueError("尚未配置阿里云百炼 API Key，无法自动补全单词全解")

        client = OpenAI(api_key=cfg.api_key, base_url=cfg.base_url, timeout=45.0)
        prompt = (
            f"请为英语备考单词 '{detail['display_word']}' 生成简洁准确的纯文字学习解析，"
            "严格返回合法 JSON，格式如下：\n"
            "{\n"
            '  "root_mnemonic": "词根词缀或联想记忆（一句话说清，没有标准词根就给构词/联想）",\n'
            '  "sentence": {"en": "地道实用例句（含目标词）", "cn": "中文翻译"},\n'
            '  "phrases": [{"en": "常用搭配1", "cn": "中文"}, {"en": "常用搭配2", "cn": "中文"}],\n'
            '  "synonyms": [{"pos": "词性", "cn": "近义词分组释义", "words": ["syn1", "syn2"]}],\n'
            '  "confusables": [{"word": "形近词1", "cn": "中文释义"}]\n'
            "}"
        )
        # Prefer fast text model if using bailian for pure-text enrichment, else configured model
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
            "root_mnemonic": detail["root_mnemonic"] or str(data.get("root_mnemonic") or "").strip(),
            "sentences": sentences,
            "phrases": detail["phrases"] or data.get("phrases") or [],
            "derivatives": detail["derivatives"],
            "inflections": detail["inflections"],
            "synonyms": detail["synonyms"] or data.get("synonyms") or [],
            "confusables": detail["confusables"] or data.get("confusables") or [],
        }
        self.study_db.upsert_word_profile(updated)
        return self.study_db.get_word_detail(detail["word"]) or updated

    def close(self) -> None:
        self.study_db.close()
        if self.ecdict_conn:
            self.ecdict_conn.close()


def make_handler(ctx: StudyAppContext):
    class StudyRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep console output clean unless errors happen
            pass

        def _send_cors_headers(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, data: bytes, content_type: str, status: int = 200, cache_control: str = "") -> None:
            self.send_response(status)
            self._send_cors_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if cache_control:
                self.send_header("Cache-Control", cache_control)
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            try:
                if path == "/api/health":
                    return self._send_json({"ok": True, "time": utc_now_iso()})

                if path == "/api/dashboard":
                    book_id = qs.get("book_id", [None])[0]
                    with ctx._lock:
                        return self._send_json(ctx.study_db.get_dashboard(book_id))

                if path == "/api/books":
                    with ctx._lock:
                        return self._send_json({"books": ctx.study_db.list_books()})

                if path.startswith("/api/books/") and path.endswith("/words"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 4:
                        book_id = unquote(parts[2])
                        search = qs.get("search", [""])[0]
                        status_filter = qs.get("filter", ["all"])[0]
                        page = int(qs.get("page", ["1"])[0])
                        page_size = int(qs.get("page_size", ["40"])[0])
                        with ctx._lock:
                            return self._send_json(
                                ctx.study_db.get_book_words(book_id, search=search, status_filter=status_filter, page=page, page_size=page_size)
                            )

                if path == "/api/study/session":
                    with ctx._lock:
                        book_id = qs.get("book_id", [ctx.study_db.get_setting("active_book_id", "zhuan_sheng_ben")])[0]
                        mode = qs.get("mode", ["new"])[0]
                        group_size = int(qs.get("group_size", ["10"])[0])
                        scope = qs.get("scope", ["normal"])[0]
                        return self._send_json(
                            ctx.study_db.build_study_session(book_id, mode=mode, group_size=group_size, scope=scope)
                        )

                if path.startswith("/api/words/"):
                    word = unquote(path[len("/api/words/") :]).strip("/")
                    with ctx._lock:
                        detail = ctx.ensure_word_in_profiles(word)
                    return self._send_json(detail)

                if path.startswith("/api/audio/"):
                    parts = path[len("/api/audio/") :].strip("/").split("/", 1)
                    if len(parts) == 2:
                        accent, word = parts[0], unquote(parts[1])
                        if word.lower().endswith(".mp3"):
                            word = word[:-4]
                        audio_file = _fetch_or_cache_audio(word, accent)
                        if audio_file and audio_file.exists():
                            return self._send_bytes(
                                audio_file.read_bytes(),
                                "audio/mpeg",
                                cache_control="public, max-age=31536000",
                            )
                        return self._send_json({"ok": False, "error": "audio_unavailable"}, status=404)

                if path == "/api/sync/info":
                    ip = get_lan_ip()
                    return self._send_json({"ip": ip, "port": ctx.port, "url": f"http://{ip}:{ctx.port}"})

                # Static frontend fallback
                return self._serve_frontend(path)
            except Exception as exc:
                return self._send_json({"ok": False, "error": str(exc)}, status=500)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json_body()

                if path == "/api/settings":
                    with ctx._lock:
                        for k in ("active_book_id", "daily_new_goal", "group_size", "accent", "auto_play_audio"):
                            if k in body:
                                val = body[k]
                                if isinstance(val, bool):
                                    val = "true" if val else "false"
                                ctx.study_db.set_setting(k, str(val))
                        return self._send_json({"ok": True, "settings": ctx.study_db.get_all_settings()})

                if path == "/api/books":
                    name = str(body.get("name", "")).strip()
                    if not name:
                        return self._send_json({"ok": False, "error": "词书名称不能为空"}, status=400)
                    book_id = str(body.get("id") or f"custom_{int(os.getpid())}_{hash(name) & 0xFFFF:x}")
                    desc = str(body.get("description", "")).strip()
                    with ctx._lock:
                        book = ctx.study_db.create_book(book_id, name, desc, category="custom")
                    return self._send_json({"ok": True, "book": book})

                if path.startswith("/api/books/") and path.endswith("/import"):
                    parts = path.strip("/").split("/")
                    book_id = unquote(parts[2])
                    raw_words = body.get("words") or []
                    if isinstance(raw_words, str):
                        raw_words = [ln.strip() for ln in re.split(r"[\r\n,;]+", raw_words) if ln.strip()]
                    reopen = bool(body.get("reopen_if_chopped", True))
                    added = 0
                    with ctx._lock:
                        for item in raw_words:
                            if isinstance(item, str):
                                w = clean_word_text(item).lower()
                                sent, sent_cn, src_img = "", "", ""
                            else:
                                w = clean_word_text(str(item.get("word", ""))).lower()
                                sent = str(item.get("sentence", "")).strip()
                                sent_cn = str(item.get("sentence_cn", "")).strip()
                                src_img = str(item.get("source_image", "")).strip()
                            if len(w) < 2:
                                continue
                            ctx.ensure_word_in_profiles(w)
                            ctx.study_db.add_word_to_book(
                                book_id,
                                w,
                                source_sentence=sent,
                                source_sentence_cn=sent_cn,
                                source_image=src_img,
                                reopen_if_chopped=reopen,
                            )
                            added += 1
                    return self._send_json({"ok": True, "added": added})

                if path == "/api/study/result":
                    word = str(body.get("word", "")).strip()
                    outcome = str(body.get("outcome", "pass_clean")).strip()
                    mode = str(body.get("mode", "new")).strip()
                    if not word:
                        return self._send_json({"ok": False, "error": "missing word"}, status=400)
                    with ctx._lock:
                        res = ctx.study_db.record_word_result(word, outcome=outcome, mode=mode)
                    return self._send_json({"ok": True, "result": res})

                if path.startswith("/api/words/") and path.endswith("/star"):
                    word = unquote(path[len("/api/words/") : -len("/star")]).strip("/")
                    with ctx._lock:
                        starred = ctx.study_db.toggle_star(word)
                    return self._send_json({"ok": True, "starred": starred})

                if path.startswith("/api/words/") and path.endswith("/enrich"):
                    word = unquote(path[len("/api/words/") : -len("/enrich")]).strip("/")
                    enriched = ctx.enrich_word_with_ai(word)
                    return self._send_json({"ok": True, "word": enriched})

                return self._send_json({"ok": False, "error": f"Unknown API endpoint: {path}"}, status=404)
            except Exception as exc:
                return self._send_json({"ok": False, "error": str(exc)}, status=500)

        def _serve_frontend(self, req_path: str) -> None:
            if not FRONTEND_DIST.exists():
                msg = (
                    "<h2>前端尚未构建</h2>"
                    "<p>请在 frontend 目录运行 <code>npm install &amp;&amp; npm run build</code>。</p>"
                ).encode("utf-8")
                return self._send_bytes(msg, "text/html; charset=utf-8", status=503)

            clean = req_path.lstrip("/")
            if not clean:
                clean = "index.html"
            candidate = (FRONTEND_DIST / clean).resolve()
            # Prevent directory traversal outside FRONTEND_DIST
            try:
                candidate.relative_to(FRONTEND_DIST.resolve())
            except ValueError:
                return self._send_json({"error": "Forbidden"}, status=403)

            if not candidate.exists() or candidate.is_dir():
                candidate = FRONTEND_DIST / "index.html"

            ctype, _ = mimetypes.guess_type(str(candidate))
            ctype = ctype or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype = f"{ctype}; charset=utf-8"
            return self._send_bytes(candidate.read_bytes(), ctype)

    return StudyRequestHandler


def _open_desktop_window(url: str) -> None:
    """Try opening Edge or Chrome in clean app-window mode; fall back to system browser."""
    if sys.platform == "win32":
        for exe in (
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ):
            if exe.exists():
                subprocess.Popen([str(exe), f"--app={url}"])
                return
    webbrowser.open(url)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="启动专升本提词与类百词斩学习桌面端")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0 以支持局域网手机连接）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument("--no-browser", action="store_true", help="仅启动服务，不自动弹出窗口")
    args = parser.parse_args(argv)

    ctx = StudyAppContext(port=args.port)
    handler_cls = make_handler(ctx)
    server = ThreadingHTTPServer((args.host, args.port), handler_cls)

    local_url = f"http://127.0.0.1:{args.port}"
    lan_url = f"http://{get_lan_ip()}:{args.port}"
    print(f"学习服务已启动: {local_url}")
    print(f"局域网同步/访问地址: {lan_url}")

    if not args.no_browser:
        threading.Timer(0.6, lambda: _open_desktop_window(local_url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭服务...")
    finally:
        server.server_close()
        ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
