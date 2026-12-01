from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER_API_KEY = "你的阿里云百炼API_KEY"


@dataclass(frozen=True)
class AppConfig:
    provider: str
    api_key: str
    base_url: str
    model: str
    max_image_side: int
    dict_db_path: Path
    online_fallback: bool


def load_config(
    provider_override: str | None = None,
    model_override: str | None = None,
    dict_db_override: str | Path | None = None,
    online_fallback_override: bool | None = None,
) -> AppConfig:
    """Load configuration from .env and environment variables."""
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)
    else:
        load_dotenv(override=False)

    provider = (provider_override or os.getenv("PROVIDER", "bailian")).strip().lower()

    if provider == "bailian":
        api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
        base_url = os.getenv(
            "DASHSCOPE_BASE_URL",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ).strip()
        model = (model_override or os.getenv("DASHSCOPE_MODEL", "qwen-vl-plus")).strip()
    elif provider == "ollama":
        api_key = os.getenv("OLLAMA_API_KEY", "ollama").strip() or "ollama"
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").strip()
        model = (model_override or os.getenv("OLLAMA_MODEL", "qwen2.5vl:7b")).strip()
    else:
        raise ValueError(f"不支持的 PROVIDER: {provider}（可选: bailian, ollama）")

    max_image_side = int(os.getenv("MAX_IMAGE_SIDE", "1600"))

    raw_db = dict_db_override or os.getenv("DICT_DB_PATH", "data/ecdict.db")
    db_path = Path(raw_db)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path

    if online_fallback_override is not None:
        online_fallback = online_fallback_override
    else:
        online_fallback = os.getenv("ONLINE_FALLBACK", "true").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )

    return AppConfig(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=model,
        max_image_side=max_image_side,
        dict_db_path=db_path,
        online_fallback=online_fallback,
    )


def save_env_settings(updates: dict[str, str]) -> Path:
    """Persist key=value settings into PROJECT_ROOT/.env while preserving existing lines."""
    env_path = PROJECT_ROOT / ".env"
    example_path = PROJECT_ROOT / ".env.example"

    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    elif example_path.exists():
        lines = example_path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in remaining:
                new_lines.append(f"{k}={remaining.pop(k)}")
                continue
        new_lines.append(line)

    for k, v in remaining.items():
        new_lines.append(f"{k}={v}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    for k, v in updates.items():
        os.environ[k] = v
    return env_path
