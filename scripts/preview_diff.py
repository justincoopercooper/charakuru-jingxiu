"""Localize changes between fixed-camera previews. No inference of quality or approval."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops

from check_head_views import CHECKS


VIEWS = (*CHECKS, 'left38', 'right38', 'low', 'left135', 'right135')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def inputs(folder, views, fixed):
    report = folder / 'preview_report.json'
    if not report.exists():
        if not fixed:
            raise ValueError('Missing preview_report.json. Verify framing before using --fixed-camera')
        return {key: folder / f'{key}.png' for key in views}, None
    data = read_json(report)
    if data.get('preview_only') is not True:
        raise ValueError('Expected a local preview report')
    paths = {}
    for key in views:
        path = folder / f'model_{key}.png'
        if path.resolve() != Path(data['renders'][key]).resolve():
            raise ValueError(f'Mismatched render path for {key}')
        paths[key] = path
    frame = {k: data[k] for k in ('engine', 'render_size', 'pivot', 'ortho_width')}
    frame['yaw'] = {key: data['yaw_degrees'][key] for key in views}
    return paths, frame


def measure(before, after, threshold, allowed=None):
    # Compare visible color plus alpha, even when a fully opaque image has no alpha difference.
    if before.size != after.size:
        raise ValueError('Image sizes differ')
    channels = ImageChops.difference(before.convert('RGBa'), after.convert('RGBa')).split()
    diff = ImageChops.lighter(ImageChops.lighter(*channels[:2]), ImageChops.lighter(*channels[2:]))
    mask = diff.point(lambda v: 255 if v > threshold else 0)
    count = mask.histogram()[255]
    result = {'changed_px': count, 'box': mask.getbbox(), 'max_delta': diff.getextrema()[1],
              'protected_changed_px': None}
    if allowed is not None:
        if not isinstance(allowed, list):
            raise ValueError('Use a list of editable pixel boxes or [] to protect an entire view')
        outside = mask.copy()
        for box in allowed:
            if (not isinstance(box, list) or len(box) != 4 or any(type(i) is not int for i in box)
                    or not (0 <= box[0] < box[2] <= mask.width and 0 <= box[1] < box[3] <= mask.height)):
                raise ValueError('Invalid editable pixel box')
            outside.paste(0, tuple(box))
        result['protected_changed_px'] = outside.histogram()[255]
        result['protected_box'] = outside.getbbox()
    return result, mask


def comparison(before, after, mask, box):
    x0, y0, x1, y1 = box
    crop = (max(0, x0-24), max(0, y0-24), min(before.width, x1+24), min(before.height, y1+24))
    a, b = (im.crop(crop).convert('RGBA') for im in (before, after))
    mark = Image.new('RGB', b.size, '#efefef')
    mark.paste(b, (0, 0), b)
    mark.paste((235, 40, 80), mask=mask.crop(crop))
    board = Image.new('RGB', (a.width*3 + 8, a.height), '#efefef')
    board.paste(a, (0, 0), a)
    board.paste(b, (a.width+4, 0), b)
    board.paste(mark, (2*a.width+8, 0))
    return board


def compare_previews(base, candidate, views, threshold=12, allowed=None, fixed=False, out=None):
    if not views or len(set(views)) != len(views) or set(views).difference(VIEWS):
        raise ValueError('Specify distinct known views')
    if not 0 <= threshold < 255:
        raise ValueError('Threshold outside 0..254')
    if allowed is not None and (not isinstance(allowed, dict) or set(allowed) != set(views)
                                or not all(isinstance(v, list) for v in allowed.values())):
        raise ValueError('Specify editable boxes for every requested view, or [] for whole-view protection')
    left, frame = inputs(base, views, fixed)
    right, other = inputs(candidate, views, fixed)
    if frame != other:
        raise ValueError('Different framing, engine or view angles. Repeat with fixed camera settings')
    result = {'scope': 'pixel_changes_only', 'threshold': threshold, 'camera': frame or 'caller_verified',
              'before': str(base.resolve()), 'after': str(candidate.resolve()), 'editable_boxes': allowed,
              'views': {}}
    if out is not None and out.exists():
        raise FileExistsError(f'Choose a new output directory: {out}')
    if out is not None:
        out.mkdir(parents=True, exist_ok=False)
    for name in views:
        if left[name].samefile(right[name]):
            raise ValueError(f'Identical input path for {name}')
        with Image.open(left[name]) as a, Image.open(right[name]) as b:
            if frame and a.size != (frame['render_size'],)*2:
                raise ValueError('Render size differs from report')
            row, mask = measure(a, b, threshold, None if allowed is None else allowed[name])
            if out is not None and row['box']:
                comparison(a, b, mask, row['box']).save(out / f'{name}.png')
            result['views'][name] = row
    rows = result['views'].values()
    result['changed_views'] = [name for name, row in result['views'].items() if row['changed_px']]
    if any(row['protected_changed_px'] for row in rows):
        result['next'] = 'inspect_protected_changes'
    elif not result['changed_views']:
        result['next'] = 'check_visibility_and_threshold'
    else:
        result['next'] = 'review_local_changes'
    if out is not None:
        (out / 'changes.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--views', nargs='+', choices=VIEWS, required=True)
    parser.add_argument('--threshold', type=int, default=12)
    parser.add_argument('--editable', type=Path, help='Per-view editable pixel boxes. Everything else protected')
    parser.add_argument('--fixed-camera', action='store_true', help='Verified legacy <view>.png pairs without reports')
    parser.add_argument('--out', type=Path, help='New folder for before/after/highlight boards and changes.json')
    args = parser.parse_args()
    try:
        allowed = read_json(args.editable) if args.editable else None
        if args.editable and allowed is None:
            raise ValueError('Empty protection settings')
        result = compare_previews(args.before, args.after, args.views, args.threshold, allowed,
                                  args.fixed_camera, args.out)
        print(json.dumps(result, indent=2))
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
