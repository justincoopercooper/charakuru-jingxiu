"""Whole-head registration and per-region likeness tests (not a color gate).

The job contains a `views` map. Each view names two full-head `images`
(reference, model), `confirmed_full_head_and_pose`, corresponding `anchors`
and independent `check` pairs, plus `zones` of corresponding contour points.
Coordinates are top-down pixels in the original images. Use matching camera
and neutral expression. Never stretch one axis or fit the contours under test.
"""
import argparse
import json
from pathlib import Path
from textwrap import wrap

import numpy as np


FRONT = ('left_cheek_jaw', 'right_cheek_jaw', 'chin')
FEATURES = ('feature_eyes', 'feature_nose', 'feature_mouth')
PROFILE = ('profile', 'jaw_neck')
SIDES = {'left', 'right'}
ANGLES = SIDES | {'left38', 'right38'}


def points(coords, minimum):
    arr = np.asarray(coords, dtype=float)
    if arr.ndim != 2 or arr.shape[1] != 2 or len(arr) < minimum or not np.isfinite(arr).all():
        raise ValueError('Not enough finite 2D annotations')
    return arr


def fit_view(ref, model, ref_check, model_check):
    a, b = points(ref, 3), points(model, 3)
    c, d = points(ref_check, 1), points(model_check, 1)
    if a.shape != b.shape or c.shape != d.shape:
        raise ValueError('Corresponding annotations must have the same length')
    ao, bo = a.mean(axis=0), b.mean(axis=0)
    x, y = b - bo, a - ao
    if min(np.linalg.matrix_rank(x), np.linalg.matrix_rank(y)) != 2:
        raise ValueError('Registration needs non-collinear anchors')
    if any(np.min(np.linalg.norm(p[:, None] - q[None], axis=2)) < 1 for p, q in ((c, a), (d, b))):
        raise ValueError('Registration check must be independent of the fit')
    u, s, vt = np.linalg.svd(x.T @ y)
    if np.linalg.det(u @ vt) <= 0:
        raise ValueError('Reflected view is not a camera match')
    rotation = u @ vt
    scale = float(s.sum() / (x * x).sum())
    span = float(np.linalg.norm(a[:, None] - a[None], axis=2).max())

    def transform(p):
        return scale * (np.asarray(p) - bo) @ rotation + ao

    error = max(np.linalg.norm(transform(b) - a, axis=1).max(),
                np.linalg.norm(transform(d) - c, axis=1).max()) / span
    return transform, span, float(error)


def measure_view(name, view, sizes, limit, registration_limit):
    def checked(pair, n):
        a, b = (points(x, n) for x in pair)
        for arr, size in zip((a, b), sizes):
            if ((arr < 1) | (arr >= np.asarray(size) - 1)).any():
                raise ValueError('Annotation outside usable image bounds; possible crop')
        return a, b

    try:
        if name not in (ANGLES | {'front', 'back'}):
            raise ValueError('Unsupported view')
        transform, span, err = fit_view(*checked(view['anchors'], 3), *checked(view['check'], 1))
        if span < 16 or err > registration_limit:
            raise ValueError(f'Weak registration: held-out/fit residual {err:.3f} of anchor span')
        required = FRONT if name == 'front' else PROFILE if name in ANGLES else ('head_outline',)
        zones = view['zones']
        results = {}
        for key, pair in zones.items():
            a, b = checked(pair, 1 if key.startswith('feature_') else 3)
            if a.shape != b.shape:
                raise ValueError(f'{key}: annotate corresponding points in the same order')
            aligned = transform(b)
            peak = float(np.linalg.norm(aligned - a, axis=1).max() / span)
            results[key] = {'status': 'FAIL' if peak > limit else 'PASS', 'max_error': peak,
                            'reference': a.tolist(), 'aligned_model': aligned.tolist()}
        status = 'FAIL' if any(z['status'] == 'FAIL' for z in results.values()) else 'PASS'
        result = {'status': status, 'anchor_span_px': span, 'registration_error': err, 'zones': results}
        missing = sorted(set(required) - zones.keys())
        if missing and status == 'PASS':
            result.update(status='UNJUDGEABLE', reason='Missing regions: ' + ', '.join(missing))
        return result
    except (KeyError, ValueError, TypeError, np.linalg.LinAlgError) as exc:
        return {'status': 'UNJUDGEABLE', 'reason': str(exc)}


def verdict(views):
    def passed(name):
        return views.get(name, {}).get('status') == 'PASS'

    if any(v['status'] == 'FAIL' for v in views.values()):
        return 'FAIL'
    return 'PASS' if passed('front') and passed('back') and any(map(passed, SIDES)) else 'UNJUDGEABLE'


def audit(job, base_dir):
    from PIL import Image

    limits = job['tolerances']
    limit, reg = float(limits['contour']), float(limits['registration'])
    if not 0 < reg <= limit <= .1 or not limits['basis'].strip():
        raise ValueError('Set reference-specific contour/registration limits and explain their basis')
    views = {}
    for name, view in job['views'].items():
        try:
            if view.get('unjudgeable') or not view.get('confirmed_full_head_and_pose'):
                raise ValueError(view.get('unjudgeable') or 'Unverified framing or camera')
            sizes = []
            for image in view['images']:
                with Image.open(base_dir / image) as im:
                    sizes.append(im.size)
            if len(sizes) != 2:
                raise ValueError('Provide reference and model images for each view')
            views[name] = measure_view(name, view, sizes, limit, reg)
            if views[name]['status'] == 'PASS':
                required = {'head_outline'} | (set(FEATURES) if name == 'front' else set())
                if not required <= views[name]['zones'].keys():
                    views[name].update(status='UNJUDGEABLE', reason='Missing head outline or feature checks')
        except (OSError, KeyError, TypeError, ValueError) as exc:
            views[name] = {'status': 'UNJUDGEABLE', 'reason': str(exc)}
    return {'status': verdict(views), 'views': views, 'tolerances': limits}


def make_board(job, result, base_dir):
    """Summarize existing frames and measured overlays without invoking a renderer."""
    from PIL import Image, ImageDraw

    palette = {'PASS': '#77d9a5', 'FAIL': '#ff9292', 'UNJUDGEABLE': '#ffce80'}
    rows = list(result['views'].items())
    for name, present in (('front', 'front' in result['views']),
                          ('side', bool(SIDES & result['views'].keys())),
                          ('back', 'back' in result['views'])):
        if not present:
            rows.append((name, {'status': 'UNJUDGEABLE', 'reason': 'Required view missing'}))

    size, row_height, margin = 272, 336, 16
    board = Image.new('RGB', (3 * size + 4 * margin, 52 + len(rows) * row_height), '#20252b')
    draw = ImageDraw.Draw(board)
    draw.text((margin, 12), f"Whole-head fidelity  |  {result['status']}", palette[result['status']])
    draw.text((margin, 30), 'Reference contour: cyan   Model: green (pass) or red (fail)', '#d4dbe3')

    for index, (name, assessment) in enumerate(rows):
        y = 52 + index * row_height
        coords = job['views'].get(name, {}).get('images') or []
        status = assessment['status']
        draw.text((margin, y), f'{name.upper()}  |  {status}', palette[status])
        for col, label in enumerate(('Reference', 'Model', 'Aligned contour and landmarks')):
            x = margin + col * (size + margin)
            top = y + 34
            draw.text((x, y + 17), label, '#d4dbe3')
            draw.rectangle((x, top, x + size - 1, top + size - 1), fill='#15191e')
            try:
                with Image.open(base_dir / coords[col % 2]) as source:
                    width, height = source.size
                    source.thumbnail((size, size), Image.Resampling.LANCZOS)
                    tile = source.convert('RGBA')
                    offset = (x + (size - tile.width) // 2, top + (size - tile.height) // 2)
                    board.paste(tile, offset, tile)
            except (OSError, TypeError, IndexError):
                draw.text((x + 8, top + 8), 'Frame unavailable', '#aeb9c4')
                continue
            if col != 2:
                continue
            overlay = ImageDraw.Draw(tile)
            zones = assessment.get('zones', {})
            if not zones:
                draw.rectangle((x, top, x + size - 1, top + size - 1), fill='#15191e')
                draw.text((x + 8, top + 8), 'No registered evidence', palette[status])
                continue
            for zone in sorted(zones.values(), key=lambda z: z['status'] == 'FAIL'):
                for key, color in (('reference', '#46e6fb'), ('aligned_model', palette[zone['status']])):
                    points_px = [(px * tile.width / width, py * tile.height / height) for px, py in zone[key]]
                    if len(points_px) > 1:
                        overlay.line(points_px, fill=color, width=2)
                    for px, py in points_px:
                        overlay.ellipse((px - 2, py - 2, px + 2, py + 2), fill=color)
            board.paste(tile, offset, tile)
        failed = [key for key, zone in assessment.get('zones', {}).items() if zone['status'] == 'FAIL']
        note = assessment.get('reason') or ('Failed: ' + ', '.join(failed) if failed else '')
        for line, text in enumerate(wrap(note, width=127, max_lines=2, placeholder='...')):
            draw.text((margin, y + 308 + 12 * line), text, palette[status])
    return board


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('job', type=Path)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--board', type=Path, help='Optional single PNG assembled from existing images')
    args = parser.parse_args()
    job = json.loads(args.job.read_text(encoding='utf-8-sig'))
    base_dir = args.job.resolve().parent
    result = audit(job, base_dir)
    if args.board:
        with args.board.open('xb') as stream:
            make_board(job, result, base_dir).save(stream, format='PNG')
    with args.report.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2)
    print(result['status'])
    raise SystemExit({'PASS': 0, 'FAIL': 2, 'UNJUDGEABLE': 3}[result['status']])


if __name__ == '__main__':
    main()
