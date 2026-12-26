"""Prepare already aligned anime views for Hunyuan. Never submits a job."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from PIL import Image


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("views", nargs="+", type=Path)
    p.add_argument("--exe", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--gpu", default="auto")
    p.add_argument("--limit", type=int, default=4096)
    p.add_argument("--bytes", type=int, default=9900000)
    args = p.parse_args()
    exe = args.exe.resolve(strict=True)
    model = "realesrgan-x4plus-anime"
    if len({f.stem.lower() for f in args.views}) != len(args.views):
        p.error("Each input must have a unique stem")
    if not 128 <= args.limit <= 4096:
        p.error("Invalid upload dimension")
    args.work.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    for source in args.views:
        flat = (args.work / (source.stem + "-white.png")).resolve()
        high = (args.work / (source.stem + "-x4.png")).resolve()
        target = args.out / (source.stem + "-sr.webp")
        report = args.work / (source.stem + "-sr.json")
        if any(f.exists() for f in [flat, high, target, report]):
            raise FileExistsError("Use new work and output names: " + source.stem)
        with Image.open(source) as im:
            rgba = im.convert("RGBA")
            w, h = im.size
            if min(w, h) < 128 or max(w, h) > 4096 or w*h > 12000000:
                raise ValueError("Use a 128-4096 px reference up to 12 MP")
            bg = Image.new("RGB", im.size, "white")
            bg.paste(rgba, mask=rgba.getchannel("A"))
            bg.save(flat, compress_level=1)
        cmd = [str(exe), "-i", str(flat), "-o", str(high), "-n", model,
               "-s", "4", "-t", "256", "-j", "1:1:1", "-g", args.gpu]
        print("Upscaling", source, flush=True)
        run = subprocess.run(cmd, cwd=exe.parent, capture_output=True)
        if run.returncode or not high.is_file():
            raise RuntimeError(run.stderr.decode(errors="replace")[-1600:])
        # Only the bounded, freshly generated local intermediate can exceed 89 MP.
        cap = Image.MAX_IMAGE_PIXELS
        try:
            Image.MAX_IMAGE_PIXELS = 16*w*h
            with Image.open(high) as img:
                if img.size != (4*w, 4*h):
                    raise ValueError("Unexpected SR dimensions")
                img.thumbnail((args.limit, args.limit), Image.Resampling.LANCZOS)
                if min(img.size) < 128:
                    raise ValueError("Upload too narrow")
                img.save(target, lossless=True, method=3)
                size = img.size
        finally:
            Image.MAX_IMAGE_PIXELS = cap
        if target.stat().st_size > args.bytes:
            raise ValueError("Over size cap; do not upload: " + str(target))
        record = dict(model=model, source=source.name, original=[w,h], sr=[4*w,4*h],
                      upload=size, bytes=target.stat().st_size,
                      original_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                      upload_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
        report.write_text(json.dumps(record, indent=2), encoding="utf-8")
        print(target, size, record["bytes"], flush=True)


if __name__ == "__main__":
    main()
