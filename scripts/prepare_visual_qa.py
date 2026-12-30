#!/usr/bin/env python3
"""
prepare_visual_qa.py — Coarse-to-Fine 8K Visual QA packager for charakuru-jingxiu.

Generates:
  1. High-quality overview image(s) (max edge <= 2048 px, JPEG q=92, ~200-500 KB)
     from 4K/8K PNGs so global proportions & lighting can be checked without
     uploading 10+ MB PNGs on every agent turn.
  2. Lossless 1:1 native-pixel side-by-side crop comparisons (ref | render) for
     key facial/seam regions so 8K pixel fidelity is preserved at ~200-500 KB.

Works with either:
  - Standard Python with Pillow (PIL) or OpenCV (cv2):
      python scripts/prepare_visual_qa.py --config qa_job.json
      python scripts/prepare_visual_qa.py --overview img1.png img2.png --out-dir qa_preview
  - Blender bundled Python (zero external deps, uses bpy.data.images + numpy):
      blender -b --factory-startup --python-exit-code 1 -P scripts/prepare_visual_qa.py -- --config qa_job.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

HAS_PIL = False
HAS_CV2 = False
HAS_BPY = False

try:
    from PIL import Image  # type: ignore
    HAS_PIL = True
except Exception:
    pass

if not HAS_PIL:
    try:
        import cv2  # type: ignore
        HAS_CV2 = True
    except Exception:
        pass

try:
    import bpy  # type: ignore
    HAS_BPY = True
except Exception:
    pass


def _load_rgb_u8(path: Path) -> np.ndarray:
    """Load image as HxWx3 uint8 RGB (top-down)."""
    if HAS_PIL:
        with Image.open(path) as im:
            return np.asarray(im.convert("RGB"), dtype=np.uint8)
    if HAS_CV2:
        bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if bgr is None:
            raise RuntimeError(f"Failed to read image via cv2: {path}")
        return bgr[:, :, ::-1].copy()
    if HAS_BPY:
        img = bpy.data.images.load(str(path), check_existing=False)
        try:
            w, h = int(img.size[0]), int(img.size[1])
            buf = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(buf)
            rgba = buf.reshape((h, w, 4))
            rgb = np.clip(rgba[::-1, :, :3] * 255.0 + 0.5, 0, 255).astype(np.uint8)
            return rgb
        finally:
            bpy.data.images.remove(img)
    raise RuntimeError(
        "No image backend available. Install Pillow (`pip install pillow`), "
        "OpenCV, or run via `blender -b --factory-startup -P prepare_visual_qa.py -- ...`."
    )


def _save_image(rgb: np.ndarray, out_path: Path, jpeg_quality: int = 92) -> None:
    """Save HxWx3 uint8 RGB as JPEG/WebP/PNG depending on extension."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ext = out_path.suffix.lower()
    if HAS_PIL:
        im = Image.fromarray(rgb, mode="RGB")
        if ext in (".jpg", ".jpeg"):
            im.save(out_path, format="JPEG", quality=jpeg_quality, subsampling=0, optimize=True)
        elif ext == ".webp":
            im.save(out_path, format="WEBP", quality=jpeg_quality, method=6)
        else:
            im.save(out_path, format="PNG", compress_level=6)
        return
    if HAS_CV2:
        bgr = rgb[:, :, ::-1]
        if ext in (".jpg", ".jpeg"):
            cv2.imwrite(str(out_path), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
        elif ext == ".webp":
            cv2.imwrite(str(out_path), bgr, [int(cv2.IMWRITE_WEBP_QUALITY), jpeg_quality])
        else:
            cv2.imwrite(str(out_path), bgr)
        return
    if HAS_BPY:
        h, w = int(rgb.shape[0]), int(rgb.shape[1])
        img = bpy.data.images.new(name=out_path.name, width=w, height=h, alpha=False)
        try:
            rgba = np.ones((h, w, 4), dtype=np.float32)
            rgba[:, :, :3] = rgb[::-1, :, :].astype(np.float32) / 255.0
            img.pixels.foreach_set(rgba.ravel())
            scene = bpy.context.scene
            prev_fmt = scene.render.image_settings.file_format
            prev_q = scene.render.image_settings.quality
            try:
                if ext in (".jpg", ".jpeg"):
                    scene.render.image_settings.file_format = "JPEG"
                    scene.render.image_settings.quality = jpeg_quality
                elif ext == ".webp":
                    scene.render.image_settings.file_format = "WEBP"
                    scene.render.image_settings.quality = jpeg_quality
                else:
                    scene.render.image_settings.file_format = "PNG"
                img.save_render(str(out_path), scene=scene)
            finally:
                scene.render.image_settings.file_format = prev_fmt
                scene.render.image_settings.quality = prev_q
        finally:
            bpy.data.images.remove(img)
        return
    raise RuntimeError("No image backend available to save image.")


def _resize_rgb(rgb: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    if rgb.shape[1] == new_w and rgb.shape[0] == new_h:
        return rgb
    if HAS_PIL:
        im = Image.fromarray(rgb, mode="RGB")
        resample = getattr(Image, "Resampling", Image).LANCZOS
        return np.asarray(im.resize((new_w, new_h), resample=resample), dtype=np.uint8)
    if HAS_CV2:
        return cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_AREA)
    # Pure NumPy bilinear fallback (works in Blender Python without PIL)
    h, w = rgb.shape[:2]
    ys = np.linspace(0, h - 1, new_h, dtype=np.float32)
    xs = np.linspace(0, w - 1, new_w, dtype=np.float32)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    wy = (ys - y0)[:, None, None]
    wx = (xs - x0)[None, :, None]
    top = rgb[y0][:, x0] * (1.0 - wx) + rgb[y0][:, x1] * wx
    bot = rgb[y1][:, x0] * (1.0 - wx) + rgb[y1][:, x1] * wx
    out = top * (1.0 - wy) + bot * wy
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def _clamp_box(box: List[float], w: int, h: int) -> Tuple[int, int, int, int]:
    """Accept either normalized [0..1] or pixel [x0, y0, x1, y1] coordinates."""
    x0, y0, x1, y1 = [float(v) for v in box]
    if max(abs(x0), abs(y0), abs(x1), abs(y1)) <= 1.001:
        x0, x1 = x0 * w, x1 * w
        y0, y1 = y0 * h, y1 * h
    ix0 = max(0, min(w - 1, int(round(x0))))
    iy0 = max(0, min(h - 1, int(round(y0))))
    ix1 = max(ix0 + 1, min(w, int(round(x1))))
    iy1 = max(iy0 + 1, min(h, int(round(y1))))
    return ix0, iy0, ix1, iy1


def make_overview(
    src_path: Path,
    out_dir: Path,
    max_edge: int = 2048,
    quality: int = 92,
    ext: str = ".jpg",
) -> Dict[str, Any]:
    rgb = _load_rgb_u8(src_path)
    h, w = rgb.shape[:2]
    scale = min(1.0, float(max_edge) / float(max(w, h)))
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    resized = _resize_rgb(rgb, nw, nh)
    out_path = out_dir / f"{src_path.stem}_overview{ext}"
    _save_image(resized, out_path, jpeg_quality=quality)
    return {
        "kind": "overview",
        "source": str(src_path),
        "output": str(out_path),
        "source_px": [w, h],
        "output_px": [nw, nh],
        "source_kb": round(src_path.stat().st_size / 1024.0, 1),
        "output_kb": round(out_path.stat().st_size / 1024.0, 1),
    }


def make_crop_compare(
    name: str,
    ref_path: Path,
    render_path: Path,
    ref_box: List[float],
    render_box: Optional[List[float]],
    out_dir: Path,
    divider_px: int = 4,
    lossless_png: bool = True,
    quality: int = 95,
) -> Dict[str, Any]:
    """Extract 1:1 native-pixel side-by-side (ref | render) crop without downscaling."""
    ref_rgb = _load_rgb_u8(ref_path)
    ren_rgb = _load_rgb_u8(render_path)

    rx0, ry0, rx1, ry1 = _clamp_box(ref_box, ref_rgb.shape[1], ref_rgb.shape[0])
    ref_crop = ref_rgb[ry0:ry1, rx0:rx1]

    rbox = render_box if render_box is not None else ref_box
    mx0, my0, mx1, my1 = _clamp_box(rbox, ren_rgb.shape[1], ren_rgb.shape[0])
    ren_crop = ren_rgb[my0:my1, mx0:mx1]

    # Match height without downscaling the higher-res side (upscale smaller side only if needed)
    target_h = max(ref_crop.shape[0], ren_crop.shape[0])
    if ref_crop.shape[0] != target_h:
        nw = max(1, int(round(ref_crop.shape[1] * (target_h / ref_crop.shape[0]))))
        ref_crop = _resize_rgb(ref_crop, nw, target_h)
    if ren_crop.shape[0] != target_h:
        nw = max(1, int(round(ren_crop.shape[1] * (target_h / ren_crop.shape[0]))))
        ren_crop = _resize_rgb(ren_crop, nw, target_h)

    divider = np.full((target_h, divider_px, 3), 240, dtype=np.uint8)
    board = np.concatenate([ref_crop, divider, ren_crop], axis=1)

    ext = ".png" if lossless_png else ".jpg"
    out_path = out_dir / f"crop_1to1_{name}{ext}"
    _save_image(board, out_path, jpeg_quality=quality)
    return {
        "kind": "crop_1to1_compare",
        "name": name,
        "ref_source": str(ref_path),
        "render_source": str(render_path),
        "output": str(out_path),
        "output_px": [int(board.shape[1]), int(board.shape[0])],
        "output_kb": round(out_path.stat().st_size / 1024.0, 1),
    }


def _resolve(base: Path, p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else (base / path).resolve()


def _parse_argv() -> List[str]:
    argv = sys.argv[1:]
    if "--" in argv:
        return argv[argv.index("--") + 1 :]
    return argv


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare Coarse-to-Fine 8K Visual QA assets.")
    parser.add_argument("--config", type=str, help="Path to JSON job file.")
    parser.add_argument("--overview", nargs="*", help="One or more high-res images to convert to <=2048px overview.")
    parser.add_argument("--out-dir", type=str, default="qa_preview", help="Output directory.")
    parser.add_argument("--max-edge", type=int, default=2048, help="Max edge for overview images (default 2048).")
    parser.add_argument("--quality", type=int, default=92, help="JPEG/WebP quality for overview images (default 92).")
    parser.add_argument("--format", type=str, default="jpg", choices=["jpg", "webp"], help="Overview format.")
    args = parser.parse_args(_parse_argv())

    results: List[Dict[str, Any]] = []
    if args.config:
        cfg_path = Path(args.config).resolve()
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        base = cfg_path.parent
        out_dir = _resolve(base, cfg.get("out_dir", "qa_preview"))
        max_edge = int(cfg.get("max_edge", args.max_edge))
        quality = int(cfg.get("quality", args.quality))
        ext = "." + str(cfg.get("format", args.format)).lstrip(".")

        for item in cfg.get("overviews", []):
            src = _resolve(base, item if isinstance(item, str) else item["path"])
            item_edge = int(item.get("max_edge", max_edge)) if isinstance(item, dict) else max_edge
            results.append(make_overview(src, out_dir, max_edge=item_edge, quality=quality, ext=ext))

        for crop in cfg.get("crops", []):
            results.append(
                make_crop_compare(
                    name=str(crop["name"]),
                    ref_path=_resolve(base, crop["ref"]),
                    render_path=_resolve(base, crop["render"]),
                    ref_box=crop["ref_box"],
                    render_box=crop.get("render_box"),
                    out_dir=out_dir,
                    lossless_png=bool(crop.get("lossless_png", True)),
                    quality=int(crop.get("quality", 95)),
                )
            )
    else:
        out_dir = Path(args.out_dir).resolve()
        ext = "." + args.format.lstrip(".")
        for p in args.overview or []:
            results.append(make_overview(Path(p).resolve(), out_dir, max_edge=args.max_edge, quality=args.quality, ext=ext))

    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "qa_manifest.json"
    manifest = {"items": results}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
