"""Compare existing four-view reviews, oldest first. Never approve or edit a candidate."""
import argparse
import json
from pathlib import Path

from check_head_views import CHECKS, explained


ISSUES = tuple(f'{side}.{part}' for side, parts in CHECKS.items() for part in parts.split())


def snapshot(review):
    result = {}
    for key in ISSUES:
        side, part = key.split('.')
        item = review['views'].get(side, {}).get('checks', {}).get(part, {})
        state, note = item.get('status'), item.get('note')
        if state not in ('pass', 'fail', 'occluded') or not explained(note):
            state = 'unverified'
        result[key] = (state, note)
    return result


def track(paths):
    seen, streak, history = set(), dict.fromkeys(ISSUES, 0), []
    previous = {}
    for path in paths:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        master = data['master_sha256']
        if (not isinstance(master, str) or len(master) != 64 or
                set(master).difference('0123456789abcdef') or master in seen):
            raise ValueError(f'Invalid or repeated candidate in {path}')
        seen.add(master)
        checks = snapshot(data)
        counts = {s: 0 for s in ('pass', 'fail', 'occluded', 'unverified')}
        cleared, regressed, lost = [], [], []
        for key, (state, note) in checks.items():
            counts[state] += 1
            streak[key] = streak[key] + 1 if state == 'fail' else 0
            if previous:
                prior = previous[key][0]
                if state == 'pass' and prior == 'fail':
                    cleared.append(key)
                if state == 'fail' and prior == 'pass':
                    regressed.append(key)
                if state in ('occluded', 'unverified') and prior in ('pass', 'fail'):
                    lost.append(key)
        history.append({
            'review': str(path), 'master': master, 'counts': counts,
            'cleared': cleared, 'regressed': regressed, 'visibility_or_evidence_lost': lost,
            'repeated_notes': sum(bool(note) and previous.get(k, (None, None))[1] == note
                                  for k, (_, note) in checks.items()),
        })
        previous = checks
    if not history:
        raise ValueError('Provide at least one review')
    return {
        'history': history,
        'open': {k: {'consecutive_reviews': streak[k], 'note': previous[k][1]}
                 for k in sorted(ISSUES, key=lambda key: -streak[key]) if streak[k]},
        'unverified': [k for k in ISSUES if previous[k][0] == 'unverified'],
        'scope': 'recorded observations only; recheck evidence before approval',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reviews', nargs='+', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(track(args.reviews), indent=2, ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
