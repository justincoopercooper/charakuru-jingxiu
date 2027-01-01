"""Check four-view evidence and review completeness. Visual approval remains manual."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys


PROFILE = 'eye brow lashes socket forehead nose philtrum lips chin jaw ear hair rear_depth'
CHECKS = {
    'front': 'expression eye_spacing pupils_highlights brow lashes nose lips cheeks_jaw bangs ornaments',
    'left': PROFILE,
    'right': PROFILE,
    'back': 'crown volume hair gaps curls ends ornaments ear_rims shading outlines',
}
BOARDS = {
    'board': 'multiview_board.png',
    'diff_board': 'multiview_diff_board.png',
    'head_profile_diff_board': 'head_profile_diff_board.png',
    'face_silhouette_1to1_overlay': 'face_silhouette_1to1_overlay.png',
}


def digest(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f'Missing or empty file: {path}')
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def check_png(path, reported, size=None):
    if Path(reported).resolve() != path.resolve():
        raise ValueError(f'Report path mismatch: {path}')
    with path.open('rb') as f:
        header = f.read(24)
        if len(header) != 24 or not header.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'):
            raise ValueError(f'Invalid PNG header: {path}')
        width, height = struct.unpack('>II', header[16:])
        if not width or not height or (size and (width, height) != (size, size)):
            raise ValueError(f'Unexpected dimensions: {path}')
        f.seek(-12, 2)
        if f.read() != b'\0\0\0\0IEND\xaeB`\x82':
            raise ValueError(f'Incomplete PNG: {path}')
    return digest(path)


def template(folder, master):
    path = folder / 'multiview_report.json'
    raw = path.read_bytes()
    report = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(report, dict):
        raise ValueError('Expected a multiview report object')
    if report.get('preview_only'):
        raise ValueError('Local previews cannot be used for final review')
    if master.suffix.lower() != '.blend' or Path(report['source_blend']).resolve() != master.resolve():
        raise ValueError('Expected --master to match source_blend')
    if report.get('edits'):
        raise ValueError('Re-render the saved candidate without in-memory edits')
    size = report['render_size']
    if not isinstance(size, int) or size < 4096:
        raise ValueError('Expected 4096 or larger square renders')
    comparison = report['comparison']
    flags = comparison['auto_flags']
    if not isinstance(flags, list):
        raise ValueError('Expected a list of auto_flags')
    flagged = {f['view'] for f in flags}
    angles = {side: side for side in CHECKS}
    for side in ('left', 'right'):
        if side + '38' in comparison['views']:
            angles[side + '38'] = side
    if flagged.difference(angles):
        raise ValueError('Unknown or missing view in auto_flags')
    evidence = {path.name: hashlib.sha256(raw).hexdigest()}
    views = {}
    for side, parts in CHECKS.items():
        checks = {part: {'status': '', 'note': ''} for part in parts.split()}
        views[side] = {'checks': checks, 'warnings': {}}
    for angle, side in angles.items():
        name = f'model_{angle}.png'
        sha = check_png(folder / name, report['renders'][angle], size)
        if sha in evidence.values():
            raise ValueError(f'Duplicate view: {name}')
        evidence[name] = sha
        metrics = comparison['views'][angle]
        # The close-up board only measures cardinal views. Oblique comparisons may lack it.
        profile_flag = metrics.get('head_profile_flagged', False if angle != side else None)
        if not isinstance(metrics['flagged'], bool) or not isinstance(profile_flag, bool):
            raise ValueError(f'Invalid warning flags for {angle}')
        warnings = views[side]['warnings']
        prefix = '' if angle == side else angle + '.'
        if metrics['flagged'] or angle in flagged:
            warnings[prefix + 'auto_flags'] = ''
        if profile_flag:
            warnings[prefix + 'head_profile_flagged'] = ''
    for key, name in BOARDS.items():
        evidence[name] = check_png(folder / name, comparison[key])
    return {'master_sha256': digest(master), 'evidence_sha256': evidence, 'views': views}


def explained(value):
    return isinstance(value, str) and value.strip().casefold() not in ('', 'pass', 'ok', 'todo', 'occluded')


def validate(review, expected):
    for key in ('master_sha256', 'evidence_sha256'):
        if review[key] != expected[key]:
            raise ValueError(f'{key} changed. Repeat the four-view review.')
    for side, required in expected['views'].items():
        view = review['views'][side]
        visible = False
        for part in required['checks']:
            item = view['checks'][part]
            if item['status'] not in ('pass', 'occluded') or not explained(item['note']):
                raise ValueError(f'{side}.{part} requires pass or occluded and a specific note')
            visible |= item['status'] == 'pass'
        if not visible:
            raise ValueError(f'{side} has no visible checks')
        for warning in required['warnings']:
            if not explained(view['warnings'][warning]):
                raise ValueError(f'{side}.{warning} requires a reason and visual evidence')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('four', type=Path)
    parser.add_argument('--master', type=Path, required=True)
    parser.add_argument('--review', type=Path)
    args = parser.parse_args()
    try:
        expected = template(args.four, args.master)
        if args.review is None:
            print(json.dumps(expected, indent=2))
            return 1
        validate(json.loads(args.review.read_text(encoding='utf-8-sig')), expected)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'Four-view review blocked: {exc}', file=sys.stderr)
        return 1
    print('Four-view records complete. Visual approval remains manual.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
