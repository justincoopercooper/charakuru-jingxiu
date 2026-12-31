#!/usr/bin/env python3
"""Transfer CIELAB color between explicit semantic mattes, without image registration.

Run with --config JOB.json. Inputs must be orientation-normalized 8-bit sRGB
images and corresponding grayscale masks (white = included). Output paths
are separate from all input paths. Optional VRM output patches shade only;
the calibrated Base Color PNG is not embedded or installed by this command.
"""

import argparse
import copy
import json
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


SEMANTICS = {"skin", "face", "neck", "hand", "leg", "hair", "main_cloth"}
MTOON = "VRMC_materials_mtoon"
WHITE = np.array([0.95047, 1.0, 1.08883])
RGB_TO_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                       [0.2126729, 0.7151522, 0.0721750],
                       [0.0193339, 0.1191920, 0.9503041]])
XYZ_TO_RGB = np.linalg.inv(RGB_TO_XYZ)
DELTA = 6 / 29
MIN_PIXELS = 16
SAMPLE_LIMIT = 131_072


def srgb_to_lab(rgb):
    srgb = np.asarray(rgb, dtype=np.float64) / 255.0
    linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    xyz = (linear @ RGB_TO_XYZ.T) / WHITE
    f = np.where(xyz > DELTA ** 3, np.cbrt(xyz), xyz / (3 * DELTA ** 2) + 4 / 29)
    return np.stack((116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])), axis=-1)


def _lab_to_linear(lab):
    light = (lab[..., 0] + 16) / 116
    f = np.stack((light + lab[..., 1] / 500, light, light - lab[..., 2] / 200), axis=-1)
    xyz = np.where(f > DELTA, f ** 3, 3 * DELTA ** 2 * (f - 4 / 29)) * WHITE
    return xyz @ XYZ_TO_RGB.T


def _gamut_map(lab):
    rgb = _lab_to_linear(lab)
    outside = np.any((rgb < -1e-7) | (rgb > 1 + 1e-7), axis=-1)
    if np.any(outside):
        reduced = lab[outside].copy()
        ab = reduced[:, 1:].copy()
        lo = np.zeros(len(reduced))
        hi = np.ones_like(lo)
        # Reduce chroma, not L* or hue, when the requested RGB cannot be represented.
        for _ in range(12):
            mid = (lo + hi) * 0.5
            reduced[:, 1:] = ab * mid[:, None]
            trial = _lab_to_linear(reduced)
            good = np.all((trial >= -1e-7) & (trial <= 1 + 1e-7), axis=1)
            lo = np.where(good, mid, lo)
            hi = np.where(good, hi, mid)
        reduced[:, 1:] = ab * lo[:, None]
        rgb[outside] = _lab_to_linear(reduced)
    return np.clip(rgb, 0.0, 1.0), int(np.count_nonzero(outside))


def _linear_to_u8(rgb):
    srgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return np.rint(srgb * 255).astype(np.uint8)


def _rgb_image(arr):
    arr = np.asarray(arr)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4) or arr.dtype != np.uint8 or not arr.size:
        raise ValueError("Expected an 8-bit sRGB or sRGBA image")
    return arr


def _mask_image(arr, shape):
    arr = np.asarray(arr)
    if arr.shape != shape:
        raise ValueError("Mask dimensions must match its own image")
    if arr.dtype == np.uint8:
        return arr
    if not np.all(np.isfinite(arr) & (arr >= 0) & (arr <= 1)):
        raise ValueError("Mask weights must be in [0, 1] (or uint8 grayscale)")
    return np.rint(arr * 255).astype(np.uint8)


def _lab_sample(image, mask, label):
    core = mask >= 245
    if image.shape[2] == 4:
        core &= image[..., 3] >= 245
    count_by_row = np.cumsum(np.count_nonzero(core, axis=1))
    count = int(count_by_row[-1])
    if count < MIN_PIXELS:
        raise ValueError(f"{label} needs at least {MIN_PIXELS} opaque core pixels")
    if count <= SAMPLE_LIMIT:
        return srgb_to_lab(image[core, :3]), count
    sample_ids = np.linspace(0, count - 1, SAMPLE_LIMIT, dtype=np.int64)
    rows = np.searchsorted(count_by_row, sample_ids, side="right")
    unique_rows, starts = np.unique(rows, return_index=True)
    columns = np.empty_like(sample_ids)
    for row, a, b in zip(unique_rows, starts, np.r_[starts[1:], len(rows)]):
        before = count_by_row[row - 1] if row else 0
        columns[a:b] = np.flatnonzero(core[row])[sample_ids[a:b] - before]
    return srgb_to_lab(image[rows, columns, :3]), count


def _measure(image, mask, label):
    lab, count = _lab_sample(image, mask, label)
    light = lab[:, 0]
    q16, q20, q24, q81, q85, q89 = np.percentile(light, [16, 20, 24, 81, 85, 89])

    def band_ab(lo, mid, hi):
        near = lab[(light >= lo) & (light <= hi), 1:]
        if len(near) < 4:
            nearest = np.argsort(np.abs(light - mid), kind="stable")[:max(4, len(lab) // 20)]
            near = lab[nearest, 1:]
        return np.median(near, axis=0)

    shade_ab = band_ab(q16, q20, q24)
    highlight_ab = band_ab(q81, q85, q89)
    shade, adjusted = _gamut_map(np.array([[q20, *shade_ab]]))
    return {
        "opaque_pixels": count, "sampled_pixels": len(lab),
        "l20": float(q20), "l85": float(q85),
        "a_b_at_l20": shade_ab.tolist(), "a_b_at_l85": highlight_ab.tolist(),
        "l20_shade_linear_rgb": shade[0].tolist(), "shade_gamut_mapped": bool(adjusted),
    }


def _number(value, low, high, label):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label} must be in [{low}, {high}]")
    return float(value)


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be explicit and nonempty")
    return value


def _adjust_region(source, output, mask, strength, feather, measured, target):
    if strength == 0:
        return 0, 0, "disabled"
    if feather:
        smoothed = Image.fromarray(mask).filter(ImageFilter.GaussianBlur(feather))
        # Use only the interior of the user mask, never grow over neighboring UV islands.
        smooth_weights = np.asarray(smoothed)
    else:
        smooth_weights = None
    lo, hi = (measured[key] for key in ("l20", "l85"))
    ref_lo, ref_hi = (target[key] for key in ("l20", "l85"))
    use_pair = hi - lo >= 1.0 and ref_hi - ref_lo >= 1.0
    if use_pair:
        lsrc, ldst = [lo, hi], [ref_lo, ref_hi]
    else:
        # A solid-color patch provides no trustworthy contrast information.
        lsrc, ldst = [(lo + hi) / 2], [(ref_lo + ref_hi) / 2]
    lsrc = np.clip(lsrc, 0, 100).tolist()
    ldst = np.clip(ldst, 0, 100).tolist()
    # Anchor the tails unless the measured statistic already lies at an endpoint.
    if lsrc[0] > 0:
        lsrc.insert(0, 0.0)
        ldst.insert(0, 0.0)
    if lsrc[-1] < 100:
        lsrc.append(100.0)
        ldst.append(100.0)
    dark_delta = np.subtract(target["a_b_at_l20"], measured["a_b_at_l20"])
    light_delta = np.subtract(target["a_b_at_l85"], measured["a_b_at_l85"])
    changed = 0
    gamut = 0
    for start in range(0, len(source), 96):
        src = source[start:start + 96]
        dst = output[start:start + 96]
        local_mask = mask[start:start + 96]
        active = local_mask > 0
        if source.shape[2] == 4:
            active &= src[..., 3] > 0
        if not np.any(active):
            continue
        values = src[active, :3]
        lab = srgb_to_lab(values)
        light = np.clip(lab[:, 0], 0.0, 100.0)
        weight = strength * local_mask[active].astype(np.float64) / 255.0
        if smooth_weights is not None:
            weight *= smooth_weights[start:start + 96][active] / 255.0
        t = np.clip((light - lo) / (hi - lo), 0.0, 1.0) if use_pair else 0.5
        t = np.broadcast_to(t, light.shape)[:, None]
        lab[:, 0] = light + weight * (np.interp(light, lsrc, ldst) - light)
        lab[:, 1:] += weight[:, None] * (dark_delta + t * (light_delta - dark_delta))
        linear, out_of_gamut = _gamut_map(lab)
        rgb = _linear_to_u8(linear)
        dst[active, :3] = rgb
        changed += int(np.count_nonzero(np.any(values != rgb, axis=1)))
        gamut += out_of_gamut
    return changed, gamut, "two_quantiles" if use_pair else "single_anchor_preserve_contrast"


def transfer_regions(source_image, regions):
    """Return (corrected uint8 image, measurements keyed by explicit region name)."""
    source = _rgb_image(source_image)
    output = source.copy()
    occupied = np.zeros(source.shape[:2], dtype=bool)
    reports = {}
    for region in regions:
        name = _text(region.get("name"), "region name")
        if name in reports:
            raise ValueError(f"Duplicate region name: {name}")
        semantic = region.get("semantic")
        if semantic not in SEMANTICS:
            raise ValueError(f"{name}: semantic must be one of {', '.join(sorted(SEMANTICS))}")
        lighting = region.get("reference_lighting")
        if lighting not in ("neutral", "calibrated"):
            raise ValueError(f"{name}: reference_lighting must be neutral or calibrated")
        provenance = _text(region.get("reference_provenance"), f"{name}: reference_provenance")
        strength = _number(region.get("strength", 1), 0, 1, "strength")
        feather = _number(region.get("feather_px", 0), 0, 128, "feather_px")
        mask = _mask_image(region["source_mask"], source.shape[:2])
        support = mask > 0
        if np.any(support & occupied):
            raise ValueError(f"{name}: region masks overlap; make mattes disjoint")
        occupied |= support
        reference = _rgb_image(region["reference_image"])
        ref_mask = _mask_image(region["reference_mask"], reference.shape[:2])
        measured = _measure(source, mask, f"{name}: source mask")
        target = _measure(reference, ref_mask, f"{name}: reference mask")
        changed, gamut, strategy = _adjust_region(source, output, mask, strength, feather, measured, target)
        reports[name] = {
            "semantic": semantic, "reference_lighting": lighting, "reference_provenance": provenance,
            "strength": strength, "feather_px": feather, "strategy": strategy,
            "source": measured, "reference": target, "output": _measure(output, mask, f"{name}: output mask"),
            "changed_pixels": changed, "chroma_gamut_mapped_pixels": gamut,
        }
    if not reports:
        raise ValueError("At least one semantic region is required")
    return output, reports


def patch_mtoon(document, measurements, mappings):
    """Return a shade-only VRM 1.0 JSON copy and exact-material edit receipts."""
    if document.get("extensions", {}).get("VRMC_vrm", {}).get("specVersion") != "1.0":
        raise ValueError("MToon writeback requires VRM 1.0")
    if not isinstance(mappings, list) or not mappings:
        raise ValueError("MToon writeback requires explicit material mappings")
    output = copy.deepcopy(document)
    seen = set()
    edits = []
    for mapping in mappings:
        material_name = _text(mapping.get("material"), "exact MToon material name")
        region = _text(mapping.get("region"), "measured region name")
        if mapping.get("whole_material") is not True:
            raise ValueError(f"{material_name}: confirm whole_material=true; a factor affects every texel of the material")
        matches = [(idx, mat) for idx, mat in enumerate(output.get("materials", [])) if mat.get("name") == material_name]
        if len(matches) != 1 or material_name in seen:
            raise ValueError(f"{material_name}: need one unique exact material match and mapping")
        if region not in measurements:
            raise ValueError(f"{material_name}: unknown measured region {region}")
        seen.add(material_name)
        idx, material = matches[0]
        mtoon = material.get("extensions", {}).get(MTOON)
        if not mtoon or mtoon.get("specVersion") != "1.0":
            raise ValueError(f"{material_name}: material must be MToon 1.0")
        reference = measurements[region]["reference"]
        desired = np.array(reference["l20_shade_linear_rgb"], dtype=np.float64)
        factor = desired.copy()
        tex = mtoon.get("shadeMultiplyTexture")
        sample = mapping.get("shade_texture_sample")
        if tex is not None:
            if not isinstance(sample, dict) or sample.get("index") != tex.get("index"):
                raise ValueError(f"{material_name}: shadeMultiplyTexture requires a sample with matching texture index")
            rgb = np.asarray(sample.get("linear_rgb"), dtype=np.float64)
            if rgb.shape != (3,) or not np.all(np.isfinite(rgb) & (rgb > 0) & (rgb <= 1)):
                raise ValueError(f"{material_name}: shade texture sample must be a nonzero linear RGB triplet within [0,1]")
            _text(sample.get("provenance"), f"{material_name}: shade texture sample provenance")
            # MToon 1.0 multiplies this linear factor by the sampled shade texture.
            factor /= rgb
            if np.any(factor > 1.0 + 1e-9):
                raise ValueError(f"{material_name}: compensated shade factor is outside [0,1] range; use a calibrated shade texture")
        elif sample is not None:
            raise ValueError(f"{material_name}: has no shadeMultiplyTexture to compensate")
        factor = np.clip(factor, 0, 1).tolist()
        edits.append({
            "material": material_name, "material_index": idx, "region": region,
            "reference_provenance": measurements[region]["reference_provenance"],
            "reference_l20": reference["l20"], "target_linear_rgb": desired.tolist(),
            "previous_factor": mtoon.get("shadeColorFactor"), "applied_factor": factor,
            "shade_texture_sample": sample,
        })
        mtoon["shadeColorFactor"] = factor
    return output, edits


def _patch_vrm(data, stats, mappings):
    if len(data) < 20:
        raise ValueError("Truncated VRM GLB header")
    magic, version, total = struct.unpack_from("<4sII", data)
    size, kind = struct.unpack_from("<I4s", data, 12)
    offset = 20 + size
    if magic != b"glTF" or version != 2 or total != len(data) or kind != b"JSON" or size % 4 or offset > total:
        raise ValueError("Expected valid VRM GLB 2.0 with a first JSON chunk")
    patched, edits = patch_mtoon(json.loads(data[20:offset]), stats, mappings)
    encoded = json.dumps(patched, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    suffix = data[offset:]
    return (struct.pack("<4sIII4s", magic, version, 20 + len(encoded) + len(suffix), len(encoded), kind)
            + encoded + suffix), edits


def _read_image(path, is_mask=False):
    with Image.open(path) as image:
        if is_mask:
            if image.mode not in ("1", "L"):
                raise ValueError(f"Expected a grayscale mask: {path}")
            return np.asarray(image.convert("L"))
        if image.mode not in ("RGB", "RGBA"):
            raise ValueError(f"Expected an 8-bit sRGB or sRGBA file: {path}")
        return np.asarray(image)


def run_job(config):
    config = Path(config).resolve()
    job = json.loads(config.read_text(encoding="utf-8-sig"))

    def resolve(value):
        return (config.parent / _text(value, "path")).resolve()

    source = resolve(job["source_image"])
    final_texture = resolve(job["output_image"])
    report_path = resolve(job["report"])
    if final_texture.suffix.lower() != ".png":
        raise ValueError("output_image must be a lossless PNG")
    inputs = {source, config}
    outputs = [final_texture, report_path]
    region_paths = []
    for region in job["regions"]:
        paths = {key: resolve(region[key]) for key in ("source_mask", "reference_image", "reference_mask")}
        inputs.update(paths.values())
        region_paths.append(paths)
    vrm = job.get("mtoon")
    if vrm is not None:
        input_vrm = resolve(vrm["input_vrm"])
        output_vrm = resolve(vrm["output_vrm"])
        inputs.add(input_vrm)
        outputs.append(output_vrm)
    if len(set(outputs)) != len(outputs) or any(path in inputs for path in outputs):
        raise ValueError("All output paths must be distinct from each other and from every input")

    def loaded_regions():
        for region, paths in zip(job["regions"], region_paths):
            yield {**region, **{key: _read_image(path, key.endswith("mask")) for key, path in paths.items()}}

    result, stats = transfer_regions(_read_image(source), loaded_regions())
    for region, paths in zip(job["regions"], region_paths):
        stats[region["name"]].update({key: str(path) for key, path in paths.items()})
    report = {"schema_version": 1, "color_space": "CIELAB D65 / sRGB",
              "source_image": str(source), "output_image": str(final_texture), "regions": stats}
    if vrm is not None:
        vrm_bytes, edits = _patch_vrm(input_vrm.read_bytes(), stats, vrm["materials"])
        report["mtoon"] = {"input_vrm": str(input_vrm), "output_vrm": str(output_vrm),
                           "base_color_png_embedded": False, "materials": edits}
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(result).save(final_texture)
    if vrm is not None:
        output_vrm.write_bytes(vrm_bytes)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run_job(args.config)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"Region color transfer failed: {exc}\n")
    print(f"Measured {len(report['regions'])} regions: {report['output_image']}")


if __name__ == "__main__":
    main()
