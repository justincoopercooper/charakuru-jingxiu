"""Plan focused head checks and reserve bounded repair attempts in a per-character ledger."""
import argparse
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3

from check_head_views import digest
from defect_tracker import ISSUES, track


ROUTES = ('geometry', 'occlusion', 'topology', 'atlas', 'pass2', 'ink', 'shading')
OUTCOMES = ('improved', 'unchanged', 'regressed', 'wrong-layer', 'unsafe')
SCHEMA = """CREATE TABLE IF NOT EXISTS trials (
    name TEXT PRIMARY KEY, route TEXT NOT NULL, issues TEXT NOT NULL,
    outcome TEXT, evidence TEXT, sha256 TEXT, metric TEXT, before REAL, after REAL
)"""
HOLDS = 'CREATE TABLE IF NOT EXISTS holds (issue TEXT PRIMARY KEY, reason TEXT NOT NULL)'


def trials(db):
    return [dict(row, issues=json.loads(row['issues']))
            for row in db.execute('SELECT * FROM trials ORDER BY rowid')]


def holds(db):
    # Existing ledgers can be inspected without running a migration.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='holds'").fetchone():
        return {}
    return dict(db.execute('SELECT issue, reason FROM holds ORDER BY issue'))


def change_hold(db, issues, reason=None):
    if reason is not None and not reason.strip():
        raise ValueError('Describe the missing evidence or decision')
    db.execute('BEGIN IMMEDIATE')
    db.execute(SCHEMA)
    db.execute(HOLDS)
    keys = sorted(set(issues))
    if reason is None:
        if set(keys).difference(holds(db)):
            raise ValueError('Only resume explicitly deferred checks')
        db.executemany('DELETE FROM holds WHERE issue=?', [(key,) for key in keys])
    else:
        db.executemany('INSERT OR REPLACE INTO holds VALUES(?,?)', [(key, reason.strip()) for key in keys])
    db.commit()
    return {'deferred': holds(db), 'next': 'Run plan with the existing reviews to select another check'}


def restriction(history, route, issues):
    related = [t for t in history if set(t['issues']).intersection(issues)]
    if any(t['outcome'] is None for t in related):
        return 'Resume the pending trial for this region'
    if route == 'pass2':
        projections = [t for t in history if t['route'] == 'pass2']
        if any(t['outcome'] is None for t in projections):
            return 'Finish the pending Pass 2 trial'
        if len(projections) >= 2:
            return 'Pass 2 budget used across this head. Inspect the source layer'
    for key in issues:
        prior = [t for t in related if t['route'] == route and key in t['issues']]
        if len(prior) >= 2 or any(t['outcome'] in ('wrong-layer', 'unsafe', 'regressed') for t in prior):
            return f'{key} needs a different approach. Inspect the source before editing'
    return None


def preview_views(issues):
    views = set()
    for key in issues:
        side, part = key.split('.')
        views.add(side)
        if side == 'back' or part in ('hair', 'rear_depth', 'ear'):
            views.update(('left', 'right', 'back'))
            if part in ('hair', 'rear_depth', 'gaps', 'curls', 'ends', 'volume'):
                views.update(('left135', 'right135'))
        else:
            views.add('front')
        if side != 'back':
            views.update(('left38', 'right38'))
        if part in ('bangs', 'brow', 'eye', 'eye_spacing', 'pupils_highlights', 'lashes', 'socket'):
            views.add('low')
    return sorted(views)


def begin(db, name, route, issues):
    if not name.strip() or not issues or set(issues).difference(ISSUES) or route not in ROUTES:
        raise ValueError('Expected a trial name, known route and four-view check keys')
    db.execute('BEGIN IMMEDIATE')
    db.execute(SCHEMA)
    blocked = set(issues).intersection(holds(db))
    if blocked:
        raise ValueError('Deferred checks: ' + ', '.join(sorted(blocked)))
    reason = restriction(trials(db), route, issues)
    if reason:
        raise ValueError(reason)
    db.execute('INSERT INTO trials(name,route,issues) VALUES(?,?,?)',
               (name, route, json.dumps(sorted(set(issues)))))
    db.commit()
    return {'pending': name, 'preview_views': preview_views(issues)}


def finish(db, name, outcome, evidence, error=None):
    sha = digest(evidence)
    metric = before = after = None
    if error:
        metric, before, after = error
        before, after = float(before), float(after)
        if not metric.strip() or not all(math.isfinite(x) and x >= 0 for x in (before, after)):
            raise ValueError('Use a named, finite, nonnegative error metric')
        if outcome is None:
            outcome = 'improved' if after < before else 'regressed' if after > before else 'unchanged'
        elif outcome == 'improved' and after >= before:
            raise ValueError('Measured error did not decrease')
    if outcome not in OUTCOMES:
        raise ValueError('Supply --error or a visual --outcome')
    cur = db.execute('''UPDATE trials SET outcome=?, evidence=?, sha256=?, metric=?, before=?, after=?
                        WHERE name=? AND outcome IS NULL''',
                     (outcome, str(evidence.resolve()), sha, metric, before, after, name))
    if cur.rowcount != 1:
        raise ValueError('No pending trial with that name')
    db.commit()
    history = trials(db)
    trial = next(t for t in history if t['name'] == name)
    stop = restriction(history, trial['route'], trial['issues'])
    return {'outcome': outcome, 'keep_for_review': outcome == 'improved',
            'if_still_open': stop or 'Check protected regions before another attempt'}


def work_area(key):
    side, part = key.split('.')
    if part in ('eye', 'socket', 'brow', 'lashes', 'bangs', 'eye_spacing', 'pupils_highlights', 'forehead'):
        return 'eye_fringe'
    if part in ('chin', 'jaw', 'cheeks_jaw', 'nose', 'lips', 'philtrum', 'expression'):
        return 'profile'
    if part in ('ear', 'ear_rims') or (part == 'hair' and side != 'back'):
        return 'ear_temple'
    if part in ('outlines', 'shading'):
        return 'finish'
    if part == 'ornaments':
        return 'ornaments'
    return 'rear_hair'


def next_check(history, deferred, records):
    # Areas approximate dependencies for selecting an inspection, never for approving writes.
    pending = {key for t in history if t['outcome'] is None for key in t['issues']}
    busy = {work_area(key) for key in pending.union(deferred)}
    waiting = [t['name'] for t in history if t['outcome'] is None and not set(t['issues']).intersection(deferred)]
    if waiting and not records and not deferred:
        return {'action': 'resume_trial', 'name': waiting[0]}
    failed = records['open'] if records else {}
    unknown = records['unverified'] if records else ISSUES
    regressed = records['history'][-1]['regressed'] if records else []
    last_attempt = {key: index for index, trial in enumerate(history) for key in trial['issues']}
    choices = {}
    ordered = [*regressed, *sorted(failed, key=lambda k: last_attempt.get(k, -1)), *unknown]
    for key in dict.fromkeys(ordered):
        if key in deferred or key in pending:
            continue
        area = work_area(key)
        if area in busy:
            action = 'check_shared_layers_only'
        elif all(restriction(history, route, [key]) for route in ROUTES):
            action = 'inspect_source_only'
        else:
            action = 'inspect_failure' if key in failed else 'collect_evidence'
        choices[key] = (area, action)
    if not choices:
        if waiting:
            return {'action': 'resume_trial', 'name': waiting[0]}
        return {'action': 'resolve_holds' if deferred else 'verify_supplemental_views'}
    priority = {'inspect_source_only': 1, 'check_shared_layers_only': 2}
    key = min(choices, key=lambda k: priority.get(choices[k][1], 0))
    area, action = choices[key]
    others = dict.fromkeys(a for a, mode in choices.values() if a != area and mode not in priority)
    result = {'action': action, 'area': area, 'issue': key, 'preview_views': preview_views([key]),
              'other_areas': list(others),
              'blocked_routes': [route for route in ROUTES if restriction(history, route, [key])]}
    if key in failed:
        result['observation'] = failed[key]['note']
    return result


def plan(history, paths, deferred=None, brief=False):
    deferred = deferred or {}
    records = track(paths) if paths else None
    result = {'pending': [t['name'] for t in history if t['outcome'] is None],
              'deferred': deferred, 'next_check': next_check(history, deferred, records),
              'pass2_used_in_ledger': sum(t['route'] == 'pass2' for t in history)}
    if not brief:
        result['latest_attempts'] = history[-3:]
    if not records:
        return result
    latest = records['history'][-1]
    result.update(latest=latest, unverified=records['unverified'])
    if brief:
        return result
    groups = {}
    for key, info in records['open'].items():
        side, part = key.split('.')
        if part in ('eye', 'socket', 'brow', 'lashes', 'bangs', 'eye_spacing', 'pupils_highlights'):
            group = 'isolate_eye_lashes_and_fringe'
        elif part in ('chin', 'jaw', 'cheeks_jaw', 'nose', 'lips', 'philtrum'):
            group = 'check_profile_landmarks'
        elif part in ('outlines', 'shading'):
            group = 'compare_ink_and_base_color'
        elif side == 'back' or part == 'rear_depth':
            group = 'check_shared_silhouette_and_strands'
        else:
            group = 'inspect_local_layers'
        row = groups.setdefault(group, {'issues': [], 'regressed': [], 'persistent': [], 'blocked_routes': {}})
        row['issues'].append(key)
        if key in latest['regressed']:
            row['regressed'].append(key)
        if info['consecutive_reviews'] >= 2:
            row['persistent'].append(key)
        for route in ROUTES:
            if key in deferred or restriction(history, route, [key]):
                row['blocked_routes'].setdefault(route, []).append(key)
    for row in groups.values():
        row['preview_views'] = preview_views(row['issues'])
    result['checks'] = dict(sorted(groups.items(), key=lambda item: (
        -len(item[1]['regressed']), -len(item[1]['persistent']), -len(item[1]['issues']))))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path('head-repairs.sqlite3'))
    cmds = parser.add_subparsers(dest='command', required=True)
    show = cmds.add_parser('plan')
    show.add_argument('reviews', type=Path, nargs='*', help='views.json paths, oldest first')
    show.add_argument('--brief', action='store_true', help='Show the next check and holds without full history')
    defer = cmds.add_parser('defer', help='Set aside only checks awaiting evidence or a decision')
    defer.add_argument('issues', nargs='+', choices=ISSUES)
    defer.add_argument('--reason', required=True)
    resume = cmds.add_parser('resume', help='Release holds without changing trial counts or review status')
    resume.add_argument('issues', nargs='+', choices=ISSUES)
    start = cmds.add_parser('begin')
    start.add_argument('name')
    start.add_argument('route', choices=ROUTES)
    start.add_argument('issues', nargs='+', choices=ISSUES)
    end = cmds.add_parser('finish')
    end.add_argument('name')
    end.add_argument('evidence', type=Path)
    end.add_argument('--outcome', choices=OUTCOMES)
    end.add_argument('--error', nargs=3, metavar=('METRIC', 'BEFORE', 'AFTER'))
    args = parser.parse_args()
    try:
        if args.command == 'plan':
            history = []
            deferred = {}
            if args.db.exists():
                with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                    db.row_factory = sqlite3.Row
                    db.execute('BEGIN')
                    history = trials(db)
                    deferred = holds(db)
            output = plan(history, args.reviews, deferred, args.brief)
        else:
            if args.command in ('finish', 'resume') and not args.db.is_file():
                raise ValueError('No repair ledger. Check the character directory')
            with closing(sqlite3.connect(args.db)) as db:
                db.row_factory = sqlite3.Row
                if args.command == 'begin':
                    output = begin(db, args.name, args.route, args.issues)
                elif args.command in ('defer', 'resume'):
                    output = change_hold(db, args.issues, getattr(args, 'reason', None))
                else:
                    output = finish(db, args.name, args.outcome, args.evidence, args.error)
        print(json.dumps(output, indent=2, ensure_ascii=False))
    except (sqlite3.Error, OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
