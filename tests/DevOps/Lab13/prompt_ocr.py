"""Read a small Ubuntu terminal shown beside the Jenkins browser evidence."""

import io
import os
import re
import subprocess

from PIL import Image, ImageFilter, ImageOps, ImageStat


def exact_prompt(text: str, username: str) -> str:
    """Require the registered username and the complete shape of a shell prompt."""
    if not username:
        return ""
    pattern = (
        rf"(?<![\w.-]){re.escape(username)}[ \t]*@[ \t]*ubuntu[ \t]*:[ \t]*"
        r"(?:[~/][a-z0-9_.~/ -]{0,70})?[ \t]*[$#](?=$|[ \t])"
    )
    match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    return match[0] if match else ""


def _side_panel(source: Image.Image, left: int, right: int) -> Image.Image:
    # Dark and light terminal themes both benefit from a high-contrast crop.
    pane = ImageOps.autocontrast(source.crop((left, 0, right, source.height)), cutoff=1)
    if ImageStat.Stat(pane).mean[0] < 124:
        pane = ImageOps.invert(pane)
    scale = min(4, max(2, round(1800 / pane.width)))
    while scale > 1 and pane.width * pane.height * scale * scale > 4_000_000:
        scale -= 1
    pane = pane.resize((pane.width * scale, pane.height * scale), Image.Resampling.LANCZOS)
    return ImageOps.expand(pane.filter(ImageFilter.SHARPEN), border=8, fill="white")


def _read_pane(pane: Image.Image) -> str:
    png = io.BytesIO()
    pane.save(png, format="PNG")
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "11", "--dpi", "300"],
        input=png.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"}, check=True, timeout=12,
    )
    return result.stdout.decode("utf-8", errors="replace")


def recover_prompt(image, username: str) -> str:
    """Try each side in isolation so browser and terminal text do not mix."""
    try:
        with Image.open(image) as opened:
            source = ImageOps.exif_transpose(opened).convert("L")
        for left, right in ((int(source.width * 0.55), source.width),
                            (0, max(1, int(source.width * 0.45)))):
            try:
                match = exact_prompt(_read_pane(_side_panel(source, left, right)), username)
            except (OSError, subprocess.SubprocessError):
                continue
            if match:
                return match
    except (OSError, ValueError, Image.DecompressionBombError):
        pass
    return ""
