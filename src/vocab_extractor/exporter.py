from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .cleaner import CleanedCandidate
from .dictionary import DictEntry
from .extractor import ExtractedMark


@dataclass
class VocabRecord:
    candidate: CleanedCandidate
    entry: DictEntry


_MATCH_TYPE_DESC = {
    "exact": "本地词库",
    "normalized": "本地词库",
    "lemma": "本地词库（词形还原）",
    "phrase_split": "本地词库（短语拆解）",
    "fuzzy": "本地词库（模糊匹配，请核对）",
    "online": "在线词典",
    "not_found": "未命中",
}


def format_wordbook_txt(
    records: list[VocabRecord],
    rejected_marks: list[ExtractedMark],
    source_images: list[str],
    provider_label: str,
) -> str:
    found_records = [r for r in records if r.entry.match_type != "not_found"]
    not_found_records = [r for r in records if r.entry.match_type == "not_found"]
    uncertain_items: list[str] = []

    for r in records:
        if r.candidate.uncertain:
            note = f" 备注: {r.candidate.note}" if r.candidate.note else ""
            uncertain_items.append(
                f"- [识别存疑] {r.candidate.cleaned} ({r.candidate.source_image}){note}"
            )
        elif r.entry.match_type == "fuzzy":
            uncertain_items.append(
                f"- [模糊匹配] {r.candidate.cleaned} -> {r.entry.matched_word} ({r.candidate.source_image})"
            )

    for rej in rejected_marks:
        note = f" 备注: {rej.note}" if rej.note else ""
        uncertain_items.append(f"- [格式过滤] {rej.text} ({rej.source_image}){note}")

    lines: list[str] = []
    sep = "=" * 60
    thin_sep = "-" * 60

    lines.append(sep)
    lines.append("生词本")
    lines.append(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"来源图片: {', '.join(source_images) if source_images else '无'}")
    lines.append(f"识别引擎: {provider_label}")
    lines.append(
        f"收录生词: {len(found_records)} 个 | 待确认: {len(uncertain_items)} 条 | 未命中: {len(not_found_records)} 个"
    )
    lines.append(sep)
    lines.append("")

    if not found_records:
        lines.append("（未识别到有效生词，请检查图片清晰度或彩笔标记是否明显。）")
        lines.append("")
    else:
        for idx, rec in enumerate(found_records, start=1):
            c = rec.candidate
            e = rec.entry

            header = f"{idx}. {c.cleaned}"
            if e.match_type in ("lemma", "fuzzy") and e.matched_word.lower() != c.cleaned.lower():
                tag = "原形" if e.match_type == "lemma" else "疑似"
                header += f"  ({tag}: {e.matched_word})"
            if e.phonetic:
                header += f"  /{e.phonetic}/"
            if c.uncertain:
                header += "  [待确认]"
            lines.append(header)

            # Translation (Chinese)
            if e.translation:
                trans_lines = [ln.strip() for ln in e.translation.splitlines() if ln.strip()]
                lines.append(f"   释义: {trans_lines[0]}")
                for extra in trans_lines[1:]:
                    lines.append(f"         {extra}")
            elif e.definition:
                def_lines = [ln.strip() for ln in e.definition.splitlines() if ln.strip()]
                lines.append(f"   英释: {def_lines[0]}")
                for extra in def_lines[1:]:
                    lines.append(f"         {extra}")

            # Optional inflections
            if e.exchange_text:
                lines.append(f"   词形: {e.exchange_text}")

            # Optional example sentence
            if e.example:
                lines.append(f"   例句: {e.example}")

            # Source tag
            src_desc = _MATCH_TYPE_DESC.get(e.match_type, e.source)
            lines.append(f"   来源: {src_desc}")

            lines.append("")
            if idx < len(found_records):
                lines.append(thin_sep)
                lines.append("")

    if uncertain_items:
        lines.append(sep)
        lines.append("【待确认列表】（笔迹遮挡 / 模糊匹配 / 噪声过滤，建议人工核对）")
        lines.append(sep)
        lines.extend(uncertain_items)
        lines.append("")

    if not_found_records:
        lines.append(sep)
        lines.append("【未命中词表】（本地与在线均未查到，请人工补充）")
        lines.append(sep)
        for rec in not_found_records:
            lines.append(f"- {rec.candidate.cleaned} ({rec.candidate.source_image})")
        lines.append("")

    return "\n".join(lines)


def save_wordbook_txt(content: str, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path
