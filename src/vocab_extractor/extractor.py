from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from openai import OpenAI

from .config import PLACEHOLDER_API_KEY, AppConfig
from .image_utils import prepare_image_data_url


SYSTEM_PROMPT = """你是一个精准的外语学习助手，专门从试卷、文章或纸质材料照片中提取“被非黑色彩色笔标记过的英文生词或短语”。

请严格遵守以下规则：
1. 只提取被【非黑色彩色笔】（如红笔、蓝笔、绿笔、橙笔、紫笔、荧光笔等）标记过的英文单词或英文短语：
   - 标记方式包括：在单词下方/上方画横线、波浪线、用圈/框圈住、荧光笔涂亮。
   - 严禁提取没有任何彩色标记的普通黑色印刷文字。
   - 忽略试卷自带的红色印刷题号、纯中文批注、涂改划掉的错字、装饰线条。
2. 保持原文阅读顺序（从上到下、从左到右；如果是双栏试卷，先完整读完左栏，再读右栏）。
3. 如果一条连续下划线或一个圈同时覆盖了紧密相连的固定短语（如 "give up"、"in terms of"），作为一个短语条目输出；如果只是相邻但分别画了独立横线/圈的词，则分别输出。
4. 尽量提取该单词在试卷上所在的完整英文句子到 "sentence"，并给出简洁准确的整句中文翻译到 "sentence_cn"（如果实在找不到完整句子可留空字符串）。
5. 如果某个词被彩笔压住、模糊或拍摄反光导致你不太确定拼写，依然给出你最合理的猜测，并将 "uncertain" 设为 true，在 "note" 中简短说明原因。
6. 必须只输出合法的 JSON，不要输出任何额外解释文字。格式如下：
{
  "items": [
    {
      "text": "ubiquitous",
      "mark_type": "circle",
      "uncertain": false,
      "note": "",
      "sentence": "Smartphones have become ubiquitous in modern classrooms.",
      "sentence_cn": "智能手机在现代课堂中已经变得无处不在。"
    }
  ]
}
如果图片中没有任何被彩色笔标记的英文单词，返回 {"items": []}。
"""

USER_PROMPT = "请仔细检查这张图片，按阅读顺序提取所有被彩色笔（非黑色）画横线或圈出的英文单词/短语，仅返回 JSON。"


@dataclass
class ExtractedMark:
    text: str
    mark_type: str = "unknown"
    uncertain: bool = False
    note: str = ""
    source_image: str = ""
    sentence: str = ""
    sentence_cn: str = ""


_NON_CHAT_KEYWORDS = (
    "embedding",
    "rerank",
    "wanx",
    "wan2",
    "flux",
    "stable-diffusion",
    "cosyvoice",
    "paraformer",
    "sambert",
    "sensevoice",
    "tts",
    "asr",
    "whisper",
    "bge-",
    "gte-",
    "omni",     # Bailian qwen-omni requires stream=True
    "qvq",      # Bailian qvq reasoning models require stream=True
    "vl-ocr",   # Specialized OCR endpoint, not general JSON instruction chat
)

_VISION_RE = re.compile(
    r"(?:^|[-_.:/])(vl|vision|llava|pixtral|internvl|minicpm[-_]?v|glm[-_]?4(?:\.\d+)?v|gemma3|gpt[-_]?4o|gemini)(?:$|[-_.:/0-9])",
    re.IGNORECASE,
)

_PREFERRED_VISION_ORDER = (
    "qwen-vl-plus",
    "qwen-vl-max",
    "qwen2.5-vl-72b-instruct",
    "qwen2.5-vl-7b-instruct",
    "qwen2.5vl:7b",
    "qwen2.5vl:3b",
)


def is_vision_model_id(model_id: str) -> bool:
    """Heuristically identify vision-capable chat models while excluding embedding/TTS/image-gen models."""
    lower = model_id.lower()
    if any(bad in lower for bad in _NON_CHAT_KEYWORDS):
        return False
    if "vl" in lower and ("qwen" in lower or "intern" in lower or "glm" in lower or "deepseek" in lower):
        return True
    return bool(_VISION_RE.search(lower))


def sort_vision_models(model_ids: list[str]) -> list[str]:
    """Deduplicate and sort models with recommended vision models first."""
    seen: set[str] = set()
    uniq: list[str] = []
    for m in model_ids:
        m = m.strip()
        if m and m not in seen:
            seen.add(m)
            uniq.append(m)

    pref_rank = {name: idx for idx, name in enumerate(_PREFERRED_VISION_ORDER)}

    def _key(name: str) -> tuple[int, int, str]:
        lower = name.lower()
        if lower in pref_rank:
            return (0, pref_rank[lower], lower)
        # Prefer latest/plus/max/ocr qwen-vl variants next
        if "qwen" in lower and "vl" in lower:
            if "latest" in lower or "plus" in lower or "max" in lower or "ocr" in lower:
                return (1, 0, lower)
            return (1, 1, lower)
        return (2, 0, lower)

    return sorted(uniq, key=_key)


def list_available_models(
    provider: str,
    api_key: str,
    base_url: str,
    timeout: float = 15.0,
) -> tuple[list[str], list[str]]:
    """
    Query the provider's OpenAI-compatible `/models` endpoint.
    Returns `(vision_models, all_models)`.
    """
    if provider == "bailian" and (not api_key or api_key == PLACEHOLDER_API_KEY):
        raise ValueError("请先填入有效的阿里云百炼 API Key")

    client = OpenAI(
        api_key=api_key or "ollama",
        base_url=base_url,
        timeout=timeout,
        max_retries=0,
    )
    resp = client.models.list()
    all_ids = [getattr(m, "id", "").strip() for m in getattr(resp, "data", []) if getattr(m, "id", "").strip()]
    all_sorted = sort_vision_models(all_ids)
    vision_models = [m for m in all_sorted if is_vision_model_id(m)]
    return vision_models, all_sorted


def _parse_json_response(raw_text: str) -> list[dict]:
    """Extract JSON payload robustly even if wrapped in markdown code fences."""
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Fallback: locate outermost {...} or [...]
        obj_match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", text)
        if not obj_match:
            raise ValueError(f"模型返回内容无法解析为 JSON:\n{raw_text[:500]}")
        data = json.loads(obj_match.group(1))

    if isinstance(data, dict):
        items = data.get("items", [])
    elif isinstance(data, list):
        items = data
    else:
        items = []

    return [item for item in items if isinstance(item, dict)]


class VisionWordExtractor:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        if config.provider == "bailian" and (
            not config.api_key or config.api_key == PLACEHOLDER_API_KEY
        ):
            raise ValueError(
                "尚未配置阿里云百炼 API Key！\n"
                "请先复制 .env.example 为 .env，并在 DASHSCOPE_API_KEY 中填入你的 Key，"
                "或使用 --provider ollama 切换到本地离线模型。"
            )
        self.client = OpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=120.0,
        )

    def extract_from_image(
        self,
        image_path: str | Path,
        log_cb: Callable[[str], None] | None = None,
    ) -> list[ExtractedMark]:
        path = Path(image_path)
        data_url, (w, h) = prepare_image_data_url(path, max_side=self.config.max_image_side)
        msg = f"  -> 图片预处理完成: {w}x{h}"
        if log_cb:
            log_cb(msg)
        else:
            print(msg)

        response = self.client.chat.completions.create(
            model=self.config.model,
            temperature=0.0,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": USER_PROMPT},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                },
            ],
        )

        content = response.choices[0].message.content or ""
        raw_items = _parse_json_response(content)

        results: list[ExtractedMark] = []
        for item in raw_items:
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            results.append(
                ExtractedMark(
                    text=text,
                    mark_type=str(item.get("mark_type", "unknown")).strip().lower(),
                    uncertain=bool(item.get("uncertain", False)),
                    note=str(item.get("note", "")).strip(),
                    source_image=path.name,
                    sentence=str(item.get("sentence", "")).strip(),
                    sentence_cn=str(item.get("sentence_cn", "")).strip(),
                )
            )
        return results
