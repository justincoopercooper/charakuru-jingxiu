#!/usr/bin/env python3
"""Install calibrated PNGs without changing VRM geometry or shared textures.

Run with --config JOB.json. See references/region-lab-vrm.md for the job schema.
Run after texture encoding/NPR and before regenerating skin-matched face cards.
"""

import argparse
import hashlib
import io
import json
import struct
from pathlib import Path

from PIL import Image


def _index(items, index, label):
    if type(index) is not int or not 0 <= index < len(items):
        raise ValueError(f"Missing or invalid {label} index: {index!r}")
    return items[index]


def _read_glb(data):
    if len(data) < 28:
        raise ValueError("Truncated VRM container")
    magic, version, size, jsize, jtype = struct.unpack_from("<4sIII4s", data)
    offset = 20 + jsize
    if (magic != b"glTF" or version != 2 or size != len(data) or jtype != b"JSON"
            or jsize % 4 or offset + 8 > len(data)):
        raise ValueError("Expected a GLB 2.0 with JSON and embedded BIN chunks")
    bsize, btype = struct.unpack_from("<I4s", data, offset)
    if btype != b"BIN\0" or bsize % 4 or offset + 8 + bsize != len(data):
        raise ValueError("Expected one aligned embedded BIN chunk")
    doc = json.loads(data[20:offset])
    buffers = doc.get("buffers", [])
    if doc.get("extensions", {}).get("VRMC_vrm", {}).get("specVersion") != "1.0":
        raise ValueError("Only VRM 1.0 is supported")
    if (len(buffers) != 1 or "uri" in buffers[0] or type(buffers[0].get("byteLength")) is not int
            or not 0 <= bsize - buffers[0]["byteLength"] <= 3):
        raise ValueError("Expected one self-contained GLB buffer")
    return doc, bytearray(data[offset + 8:])


def _write_glb(doc, bin_data):
    doc["buffers"][0]["byteLength"] = len(bin_data)
    encoded = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    total = 28 + len(encoded) + len(bin_data)
    return (struct.pack("<4sIII4s", b"glTF", 2, total, len(encoded), b"JSON") + encoded
            + struct.pack("<I4s", len(bin_data), b"BIN\0") + bin_data)


def _image_bytes(doc, bin_data, image_index):
    image = _index(doc.get("images", []), image_index, "image")
    view = _index(doc.get("bufferViews", []), image.get("bufferView"), "image bufferView")
    off, size = view.get("byteOffset", 0), view.get("byteLength")
    if ("uri" in image or image.get("mimeType") not in {"image/png", "image/jpeg"}
            or view.get("buffer") != 0 or "extensions" in view
            or type(off) is not int or type(size) is not int or size <= 0
            or not 0 <= off <= off + size <= doc["buffers"][0]["byteLength"]):
        raise ValueError("Expected a plain embedded PNG or JPEG source")
    return bytes(bin_data[off:off + size])


def _rgba(raw, label, require_png=False):
    with Image.open(io.BytesIO(raw)) as image:
        if (image.format not in ("PNG", "JPEG") or (require_png and image.format != "PNG")
                or image.mode not in ("RGB", "RGBA") or getattr(image, "is_animated", False)
                or image.getexif().get(274, 1) != 1):
            raise ValueError(f"{label} must be orientation-normalized 8-bit RGB(A)"
                             + (" PNG" if require_png else " PNG or JPEG"))
        return image.convert("RGBA")


def install(data, mappings):
    """Return (new VRM bytes, receipt). Each mapping supplies the source and replacement bytes."""
    doc, bin_data = _read_glb(data)
    if not isinstance(mappings, list) or not mappings:
        raise ValueError("Provide at least one exact material mapping")
    used, new_images, new_textures, validated_pixels = set(), {}, {}, set()
    receipts = []
    for mapping in mappings:
        material_name = mapping["material"]
        matches = [i for i, m in enumerate(doc.get("materials", [])) if m.get("name") == material_name]
        if not isinstance(material_name, str) or not material_name.strip() or len(matches) != 1 or material_name in used:
            raise ValueError(f"{material_name}: need one unique exact material match and mapping")
        used.add(material_name)
        mat_idx = matches[0]
        mat = doc["materials"][mat_idx]
        pbr = mat.get("pbrMetallicRoughness", {})
        info = pbr.get("baseColorTexture")
        if not isinstance(info, dict):
            raise ValueError(f"{material_name}: no Base Color texture to replace")
        texcoord = info.get("extensions", {}).get("KHR_texture_transform", {}).get("texCoord", info.get("texCoord", 0))
        expected_uv = mapping["expected_texcoord"]
        if (type(expected_uv) is not int or expected_uv < 0 or type(texcoord) is not int
                or texcoord != expected_uv):
            raise ValueError(f"{material_name}: Base Color UV mismatch ({texcoord!r} vs {expected_uv!r})")
        primitive_uvs = [p.get("attributes", {}) for mesh in doc.get("meshes", [])
                         for p in mesh.get("primitives", []) if p.get("material") == mat_idx]
        if not primitive_uvs or any(f"TEXCOORD_{texcoord}" not in attrs for attrs in primitive_uvs):
            raise ValueError(f"{material_name}: missing TEXCOORD_{texcoord} on assigned primitives")
        old_tex_idx = info.get("index")
        texture = _index(doc.get("textures", []), old_tex_idx, "Base Color texture")
        # Texture-level image overrides can bypass the core `source` slot.
        if "extensions" in texture:
            raise ValueError(f"{material_name}: texture extensions are not supported")
        old_im_idx = texture.get("source")
        new_raw, src_raw = mapping["replacement"], mapping["source"]
        embedded = _image_bytes(doc, bin_data, old_im_idx)
        actual_hash = hashlib.sha256(embedded).hexdigest()
        if "expected_embedded_sha256" in mapping:
            expected_hash = mapping["expected_embedded_sha256"]
            if not isinstance(expected_hash, str) or actual_hash != expected_hash.lower():
                raise ValueError(f"{material_name}: embedded source SHA-256 mismatch; got {actual_hash}")
        src_hash = hashlib.sha256(src_raw).hexdigest()
        new_hash = hashlib.sha256(new_raw).hexdigest()
        checks = (actual_hash, src_hash, new_hash)
        if checks not in validated_pixels:
            source = _rgba(src_raw, "Calibration source")
            replacement = _rgba(new_raw, "Replacement", require_png=True)
            original = _rgba(embedded, "Embedded source")
            if original.size != source.size or original.tobytes() != source.tobytes():
                raise ValueError(f"{material_name}: embedded image does not match calibration source pixels")
            if source.size != replacement.size:
                raise ValueError(f"{material_name}: replacement changed atlas dimensions")
            if source.getchannel("A").tobytes() != replacement.getchannel("A").tobytes():
                raise ValueError(f"{material_name}: replacement changed the alpha channel")
            validated_pixels.add(checks)

        if new_hash not in new_images:
            offset = len(bin_data)
            bin_data.extend(new_raw)
            bin_data.extend(b"\0" * (-len(bin_data) % 4))
            bv_idx = len(doc["bufferViews"])
            doc["bufferViews"].append({"buffer": 0, "byteOffset": offset, "byteLength": len(new_raw)})
            new_images[new_hash] = len(doc["images"])
            doc["images"].append({"name": f"LabBaseColor_{new_hash[:12]}", "mimeType": "image/png", "bufferView": bv_idx})
        image_idx = new_images[new_hash]
        key = old_tex_idx, image_idx
        if key not in new_textures:
            new_textures[key] = len(doc["textures"])
            doc["textures"].append({**texture, "source": image_idx})
        tex_idx = new_textures[key]
        info["index"] = tex_idx
        receipts.append({"material": material_name, "material_index": mat_idx, "texcoord": texcoord,
                         "source_texture_index": old_tex_idx, "source_image_index": old_im_idx,
                         "replacement_texture_index": tex_idx, "replacement_image_index": image_idx,
                         "embedded_source_sha256": actual_hash, "calibration_source_sha256": src_hash,
                         "replacement_png_sha256": new_hash})
    return _write_glb(doc, bin_data), receipts


def run_job(config):
    config = Path(config).resolve()
    job = json.loads(config.read_text(encoding="utf-8-sig"))

    def resolve(name):
        return (config.parent / name).resolve()

    src = resolve(job["input_vrm"])
    out, report = (resolve(job[key]) for key in ("output_vrm", "report"))
    if out == report or any(path.exists() or path.is_symlink() for path in (out, report)):
        raise ValueError("VRM output and report must be distinct new files; existing files are not overwritten")
    blobs = {}

    def read(path):
        if path not in blobs:
            blobs[path] = path.read_bytes()
        return blobs[path]

    mappings = [{**m, "source": read(resolve(m["source_image"])), "replacement": read(resolve(m["replacement_png"]))}
                for m in job["materials"]]
    source_data = src.read_bytes()
    result, receipts = install(source_data, mappings)
    summary = {"schema_version": 1, "input_vrm": str(src), "output_vrm": str(out),
               "input_byte_length": len(source_data), "output_byte_length": len(result), "materials": receipts}
    for record, m in zip(receipts, job["materials"]):
        record["source_image"] = str(resolve(m["source_image"]))
        record["replacement_png"] = str(resolve(m["replacement_png"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    report.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as fp:
        fp.write(result)
    with report.open("x", encoding="utf-8") as fp:
        fp.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run_job(args.config)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.exit(2, f"VRM Base Color installation failed: {exc}\n")
    print(f"Installed {len(report['materials'])} Base Color mapping(s): {report['output_vrm']}")


if __name__ == "__main__":
    main()
