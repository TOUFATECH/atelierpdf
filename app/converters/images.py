"""Pictures: format changes and picture -> PDF."""
from __future__ import annotations

import io
import os
from typing import List

from PIL import Image, ImageOps, UnidentifiedImageError

from .base import ConversionError, fresh_dir

Image.MAX_IMAGE_PIXELS = 120_000_000
A4 = (595.276, 841.89)


def _open(path: str) -> Image.Image:
    try:
        im = Image.open(path)
        im.load()
        return im
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ConversionError("Cette image est illisible, trop grande ou dans un format non pris en charge.") from exc


def _frames(im: Image.Image, limit: int = 200) -> List[Image.Image]:
    out = []
    for i in range(min(getattr(im, "n_frames", 1), limit)):
        im.seek(i)
        out.append(ImageOps.exif_transpose(im.copy()))
    return out


def _flatten(im: Image.Image) -> Image.Image:
    """RGB version on a white background (JPEG and PDF have no transparency)."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    return im.convert("RGB")


def convert_image(src: str, target: str, work: str) -> str:
    """Image -> jpg / png / webp / tiff / gif / bmp. Metadata (camera, GPS position) is not copied."""
    im = _open(src)
    frame = _frames(im, 1)[0]
    out = os.path.join(fresh_dir(work, "img-"), "image." + {"jpg": "jpg", "tiff": "tiff"}.get(target, target))
    if target == "jpg":
        _flatten(frame).save(out, "JPEG", quality=90, optimize=True, progressive=True)
    elif target == "png":
        keep = frame if frame.mode in ("RGB", "RGBA", "L", "LA", "P", "1") else frame.convert("RGBA")
        keep.save(out, "PNG", optimize=True)
    elif target == "webp":
        keep = frame if frame.mode in ("RGB", "RGBA") else frame.convert("RGBA" if "A" in frame.getbands() else "RGB")
        keep.save(out, "WEBP", quality=88, method=4)
    elif target == "tiff":
        keep = frame if frame.mode in ("RGB", "RGBA", "L", "1") else frame.convert("RGB")
        keep.save(out, "TIFF", compression="tiff_lzw")
    elif target == "gif":
        frame.convert("P", palette=Image.ADAPTIVE).save(out, "GIF")
    elif target == "bmp":
        _flatten(frame).save(out, "BMP")
    else:
        raise ConversionError("Format d'image non pris en charge.")
    return out


def image_to_pdf(src: str, work: str) -> str:
    """One A4 page per picture (or per frame of a multi-page TIFF), picture fitted to the page."""
    im = _open(src)
    frames = [_flatten(f) for f in _frames(im)]
    out = os.path.join(fresh_dir(work, "img-"), "document.pdf")
    pages = []
    for f in frames:
        landscape = f.width > f.height * 1.15
        pw, ph = ((A4[1], A4[0]) if landscape else A4)
        pw_in, ph_in = pw / 72.0, ph / 72.0
        # resolution at which the picture exactly fits the page, kept between 100 and 300 dpi
        res = max(f.width / pw_in, f.height / ph_in)
        if res > 300:
            k = 300.0 / res
            f = f.resize((max(1, int(f.width * k)), max(1, int(f.height * k))), Image.LANCZOS)
            res = 300.0
        res = max(res, 100.0)
        page = Image.new("RGB", (int(round(pw_in * res)), int(round(ph_in * res))), (255, 255, 255))
        page.paste(f, ((page.width - f.width) // 2, (page.height - f.height) // 2))
        pages.append((page, res))
    first, res = pages[0]
    first.save(out, "PDF", resolution=res, save_all=True, append_images=[p for p, _ in pages[1:]], quality=88)
    return out
