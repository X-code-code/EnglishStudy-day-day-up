from __future__ import annotations

import base64
import io
from pathlib import Path
from PIL import Image, ImageOps


SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def collect_images(paths: list[str | Path]) -> list[Path]:
    """Expand files and directories into an ordered list of supported image files."""
    images: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            raise FileNotFoundError(f"找不到输入路径: {p}")
        if p.is_dir():
            dir_imgs = sorted(
                (f for f in p.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_IMAGE_EXTS),
                key=lambda x: x.name.lower(),
            )
            images.extend(dir_imgs)
        elif p.is_file():
            if p.suffix.lower() not in SUPPORTED_IMAGE_EXTS:
                raise ValueError(f"不支持的图片格式: {p.name}")
            images.append(p)
    return images


def prepare_image_data_url(image_path: str | Path, max_side: int = 1600, quality: int = 88) -> tuple[str, tuple[int, int]]:
    """
    Open an image, fix EXIF orientation, resize longest side to `max_side` (if larger),
    encode as JPEG, and return `(data_url, (width, height))`.
    """
    path = Path(image_path)
    with Image.open(path) as img:
        # Correct phone camera rotation metadata
        img = ImageOps.exif_transpose(img)

        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")

        width, height = img.size
        longest = max(width, height)
        if max_side > 0 and longest > max_side:
            scale = max_side / longest
            new_size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
            img = img.resize(new_size, Image.Resampling.LANCZOS)
            width, height = img.size

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}", (width, height)
