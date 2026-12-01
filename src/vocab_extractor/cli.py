from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .cleaner import clean_and_deduplicate
from .config import load_config
from .dictionary import DictionaryService
from .ecdict_setup import setup_ecdict
from .exporter import VocabRecord, format_wordbook_txt, save_wordbook_txt
from .extractor import ExtractedMark, VisionWordExtractor
from .image_utils import collect_images


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vocab-extract",
        description="从彩色笔标记的图片/照片中自动提取英文生词，查询释义并生成生词本.txt",
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="一张或多张图片路径，或包含图片的文件夹路径",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="输出 txt 文件路径（默认输出到第一张图片同目录的 生词本.txt）",
    )
    parser.add_argument(
        "--provider",
        choices=["bailian", "ollama"],
        default=None,
        help="视觉提词后端：bailian (阿里云百炼) 或 ollama (本机4060离线)，默认读 .env",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="覆盖默认视觉模型名，例如 qwen-vl-max 或 qwen2.5vl:7b",
    )
    parser.add_argument(
        "--no-dedup",
        action="store_true",
        help="不去重，保留原文每次出现",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="查词阶段禁用在线回退（仅使用本地 ECDICT 词库）",
    )
    return parser


def resolve_output_path(output_arg: str | None, first_image: Path) -> Path:
    """Return explicit output path or a non-overwriting default 生词本[_N].txt."""
    if output_arg:
        return Path(output_arg)
    base_dir = first_image.parent
    candidate = base_dir / "生词本.txt"
    if not candidate.exists():
        return candidate
    idx = 2
    while True:
        candidate = base_dir / f"生词本_{idx}.txt"
        if not candidate.exists():
            return candidate
        idx += 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        images = collect_images(args.inputs)
    except Exception as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1

    if not images:
        print("[错误] 未找到任何支持的图片文件。", file=sys.stderr)
        return 1

    try:
        config = load_config(
            provider_override=args.provider,
            model_override=args.model,
            online_fallback_override=False if args.offline else None,
        )
    except Exception as exc:
        print(f"[配置错误] {exc}", file=sys.stderr)
        return 1

    # Ensure local ECDICT database exists
    if not config.dict_db_path.exists():
        print(f"未检测到本地词库 {config.dict_db_path}，正在自动下载初始化 ECDICT 本地词库...")
        try:
            setup_ecdict(config.dict_db_path, full=True)
        except Exception as exc:
            print(f"[警告] 自动下载本地词库失败 ({exc})，将仅尝试在线查词。", file=sys.stderr)

    print(f"识别引擎: {config.provider} / {config.model}")
    print(f"待处理图片: {len(images)} 张")

    try:
        extractor = VisionWordExtractor(config)
    except Exception as exc:
        print(f"[初始化失败] {exc}", file=sys.stderr)
        return 1

    all_marks: list[ExtractedMark] = []
    succeeded_images = 0
    for idx, img in enumerate(images, start=1):
        print(f"[{idx}/{len(images)}] 正在识别彩色标记: {img.name} ...")
        try:
            marks = extractor.extract_from_image(img)
            succeeded_images += 1
            print(f"  -> 提取到 {len(marks)} 个彩色标记候选")
            all_marks.extend(marks)
        except Exception as exc:
            print(f"  -> [失败] 处理 {img.name} 出错: {exc}", file=sys.stderr)

    if succeeded_images == 0:
        print("[错误] 所有图片识别均失败，未生成生词本。请检查 API Key、网络或模型配置。", file=sys.stderr)
        return 1

    candidates, rejected = clean_and_deduplicate(all_marks, deduplicate=not args.no_dedup)
    print(f"清洗后有效生词: {len(candidates)} 个（过滤噪声: {len(rejected)} 条）")

    dict_service = DictionaryService(
        db_path=config.dict_db_path,
        online_fallback=config.online_fallback,
    )
    records: list[VocabRecord] = []
    try:
        for cand in candidates:
            entry = dict_service.lookup(cand.cleaned)
            records.append(VocabRecord(candidate=cand, entry=entry))
    finally:
        dict_service.close()

    out_path = resolve_output_path(args.output, images[0])

    content = format_wordbook_txt(
        records=records,
        rejected_marks=rejected,
        source_images=[img.name for img in images],
        provider_label=f"{config.provider} / {config.model}",
    )
    saved = save_wordbook_txt(content, out_path)

    hit_cnt = sum(1 for r in records if r.entry.match_type != "not_found")
    miss_cnt = len(records) - hit_cnt
    print(f"\n完成！共收录 {hit_cnt} 个生词（未命中 {miss_cnt} 个）。")
    print(f"生词本已保存到: {saved.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
