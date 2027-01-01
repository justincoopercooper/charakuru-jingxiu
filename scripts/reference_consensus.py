"""Locate opposing silhouette disagreements and shared errors in saved orthographic renders."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops

from check_head_views import digest


PAIRS = (('front', 'back'), ('left', 'right'))
SIZE = 960


def silhouette(path, threshold):
    with Image.open(path) as source:
        # Limit working memory for 8K references. All fitting preserves aspect ratio.
        source.thumbnail((2 * SIZE, 2 * SIZE), Image.Resampling.BOX)
        alpha = (source.getchannel('A') if 'A' in source.getbands()
                 else source.convert('RGBA').getchannel('A'))
        if alpha.getextrema()[0] < 250:
            mask = alpha.point(lambda x: 255 if x > 38 else 0)
        else:
            rgb = source.convert('RGB')
            corners = [rgb.getpixel((x, y)) for x in (0, rgb.width - 1) for y in (0, rgb.height - 1)]
            bg = tuple(np.median(corners, axis=0).astype(int).tolist())
            r, g, b = ImageChops.difference(rgb, Image.new('RGB', rgb.size, bg)).split()
            mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point(
                lambda x: 255 if x > threshold else 0)
    box = mask.getbbox()
    if not box or min(box[:2]) == 0 or box[2] == mask.width or box[3] == mask.height:
        raise ValueError(f'Empty, clipped or noisy silhouette. Inspect mask and framing in {path}')
    crop = mask.crop(box)
    width = max(1, round(SIZE * crop.width / crop.height))
    if width > 4 * SIZE:
        raise ValueError(f'Unexpected silhouette aspect in {path}')
    return np.asarray(crop.resize((width, SIZE), Image.Resampling.BOX)) > 127


def compare(ref_a, ref_b, model_a, model_b, draw=False):
    # Flip only the opposing silhouettes into a common projection for this calculation.
    width = max(m.shape[1] for m in (ref_a, ref_b, model_a, model_b))

    def centered(mask):
        gap = width - mask.shape[1]
        return np.pad(mask, ((0, 0), (gap // 2, gap - gap // 2)))

    a, b = centered(ref_a), centered(ref_b[:, ::-1])
    m, n = centered(model_a), centered(model_b[:, ::-1])
    conflict = a ^ b
    errors = (a ^ m).astype(np.uint8) + (b ^ n)
    total = int(errors.sum())
    shared = int(errors.sum(where=~conflict))
    board = None
    if draw:
        pixels = np.full((*a.shape, 3), 246, dtype=np.uint8)

        def paint(mask, color):
            np.copyto(pixels, np.asarray(color, dtype=np.uint8), where=mask[..., None])

        paint(a & b, (195, 205, 215))
        paint(conflict, (248, 185, 69))
        paint(~conflict & (errors > 0) & a, (217, 55, 81))
        paint(~conflict & (errors > 0) & ~a, (20, 145, 161))
        board = Image.fromarray(pixels)

    def overlap(x, y):
        return round(int((x & y).sum()) / max(1, int((x | y).sum())), 5)

    return {
        'reference_iou': overlap(a, b), 'model_iou': overlap(m, n),
        'disagreement_pixels': int(conflict.sum()),
        'error_in_disagreement': total - shared,
        'shared_error': shared,
        'shared_error_by_view': [int(((r ^ s) & ~conflict).sum()) for r, s in ((a, m), (b, n))],
    }, board


def inputs(job_path):
    job = json.loads(job_path.read_text(encoding='utf-8-sig'))
    root = job_path.resolve().parent
    refs = {side: root / job['references'][side] for pair in PAIRS for side in pair}
    return refs, root / job['out_dir']


def analyze(job, threshold=20, baseline=None, draw=False):
    refs, folder = inputs(job)
    old = None
    if baseline:
        prior, old = inputs(baseline)
        for key, path in refs.items():
            if path.resolve() != prior[key].resolve() and digest(path) != digest(prior[key]):
                raise ValueError(f'Different {key} references. Compare the same inputs.')
    result = {'scope': 'outer_silhouette_only', 'height': SIZE, 'threshold': threshold, 'pairs': {}}
    tiles = []
    for a, b in PAIRS:
        masks = [silhouette(refs[k], threshold) for k in (a, b)]

        def measure(directory, with_board=False):
            renders = [silhouette(directory / f'model_{k}.png', threshold) for k in (a, b)]
            return compare(*masks, *renders, draw=with_board)

        values, tile = measure(folder, draw)
        if old:
            before, _ = measure(old)
            values['baseline_shared_error'] = before['shared_error']
            values['shared_error_reduction'] = before['shared_error'] - values['shared_error']
        result['pairs'][f'{a}_{b}'] = values
        if tile is not None:
            tiles.append(tile)
    return result, tiles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('job', type=Path, help='Existing multiview_batch job JSON')
    parser.add_argument('--baseline', type=Path, help='Earlier job with the same reference images')
    parser.add_argument('--threshold', type=int, default=20, help='Opaque background RGB tolerance 0..254')
    parser.add_argument('--board', type=Path, help='New diagnostic PNG, front/back then left/right')
    args = parser.parse_args()
    if not 0 <= args.threshold < 255:
        parser.error('Invalid threshold')
    try:
        result, tiles = analyze(args.job, args.threshold, args.baseline, draw=args.board is not None)
        if args.board:
            board = Image.new('RGB', (sum(t.width for t in tiles) + 8, SIZE), '#414957')
            board.paste(tiles[0])
            board.paste(tiles[1], (tiles[0].width + 8, 0))
            with args.board.open('xb') as stream:
                board.save(stream, 'PNG')
        print(json.dumps(result, indent=2))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
