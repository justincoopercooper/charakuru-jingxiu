import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check_head_views.py'


def png(size, label):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    header = struct.pack('>IIBBBBB', size, size, 1, 0, 0, 0, 0)
    rows = bytes(1 + size // 8) * size
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'tEXt', b'View\0' + label.encode())
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


class HeadViewsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.master = self.root / 'candidate.blend'
        self.master.write_bytes(b'candidate')
        self.report = self.root / 'multiview_report.json'
        renders, metrics = {}, {}
        for side in ('front', 'left', 'right', 'back'):
            path = self.root / f'model_{side}.png'
            path.write_bytes(png(4096, side))
            renders[side] = str(path)
            metrics[side] = dict(flagged=side == 'right', head_profile_flagged=side != 'left')
        comparison = dict(views=metrics, auto_flags=[dict(view='right')])
        for key in ('board', 'diff_board', 'head_profile_diff_board', 'face_silhouette_1to1_overlay'):
            path = self.root / (('multiview_' if key in ('board', 'diff_board') else '') + key + '.png')
            path.write_bytes(png(8, key))
            comparison[key] = str(path)
        self.data = dict(source_blend=str(self.master), out_blend=None, edits={}, render_size=4096,
                         renders=renders, comparison=comparison)
        self.report.write_text(json.dumps(self.data), encoding='utf-8')

    def check(self, review=None, expected=1):
        cmd = [sys.executable, SCRIPT, self.root, '--master', self.master]
        if review is not None:
            path = self.root / 'review.json'
            path.write_text(json.dumps(review), encoding='utf-8-sig')
            cmd.extend(['--review', path])
        p = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(p.returncode, expected, p.stderr)
        self.assertNotIn('Traceback', p.stderr)
        return p.stdout

    def completed(self):
        data = json.loads(self.check())
        for side, view in data['views'].items():
            for part, check in view['checks'].items():
                check.update(status='pass', note=f'{side} {part} matches the reference')
            for key in view['warnings']:
                view['warnings'][key] = f'Framing difference confirmed in model_{side}.png'
        return data

    def test_template_is_bound_and_never_passes_by_default(self):
        data = json.loads(self.check())
        self.assertEqual(data['master_sha256'], hashlib.sha256(b'candidate').hexdigest())
        self.assertEqual(set(data['evidence_sha256']), {p.name for p in self.root.glob('*.png')} | {self.report.name})
        views = data['views']
        self.assertEqual(set(views), {'front', 'left', 'right', 'back'})
        for side in ('left', 'right'):
            self.assertTrue({'eye', 'brow', 'lashes', 'nose', 'lips', 'chin', 'ear', 'hair'} <= views[side]['checks'].keys())
        self.assertTrue({'hair', 'ornaments'} <= views['back']['checks'].keys())
        self.assertEqual(views['right']['warnings'], {'auto_flags': '', 'head_profile_flagged': ''})
        self.assertEqual(views['left']['warnings'], {})
        self.check(data)

    def test_complete_review_and_explained_occlusion(self):
        data = self.completed()
        ear = data['views']['left']['checks']['ear']
        ear.update(status='occluded', note='Side hair covers the left ear except the lower rim')
        self.check(data, 0)
        ear['note'] = '  '
        self.check(data)

    def test_missing_or_failed_checks_and_warnings(self):
        data = self.completed()
        right = data['views']['right']
        for key in list(right['warnings']):
            note = right['warnings'].pop(key)
            self.check(data)
            right['warnings'][key] = note
        right['checks']['eye']['status'] = 'fail'
        self.check(data)
        del right['checks']['eye']
        self.check(data)

    def test_an_entire_view_cannot_be_waived(self):
        data = self.completed()
        for check in data['views']['back']['checks'].values():
            check['status'] = 'occluded'
        self.check(data)

    def test_extra_oblique_warnings_do_not_replace_the_profile(self):
        path = self.root / 'model_left38.png'
        path.write_bytes(png(4096, 'left38'))
        self.data['renders']['left38'] = str(path)
        comparison = self.data['comparison']
        comparison['views']['left38'] = dict(flagged=True, head_profile_flagged=True)
        comparison['auto_flags'].append(dict(view='left38'))
        self.report.write_text(json.dumps(self.data), encoding='utf-8')
        data = self.completed()
        self.assertIn(path.name, data['evidence_sha256'])
        self.assertIn('left38.auto_flags', data['views']['left']['warnings'])
        self.assertIn('left38.head_profile_flagged', data['views']['left']['warnings'])
        self.check(data, 0)
        del comparison['views']['left38']['head_profile_flagged']
        self.report.write_text(json.dumps(self.data), encoding='utf-8')
        data = self.completed()
        self.assertIn('left38.auto_flags', data['views']['left']['warnings'])
        self.check(data, 0)
        (self.root / 'model_left.png').unlink()
        self.check(data)

    def test_stale_master_or_evidence(self):
        data = self.completed()
        self.master.write_bytes(b'changed')
        self.check(data)
        self.master.write_bytes(b'candidate')
        (self.root / 'model_left.png').write_bytes(png(4096, 'updated'))
        self.check(data)

    def test_missing_duplicate_or_small_render(self):
        right = self.root / 'model_right.png'
        right.unlink()
        self.assertFalse(self.check())
        right.write_bytes((self.root / 'model_left.png').read_bytes())
        self.assertFalse(self.check())
        right.write_bytes(png(512, 'right'))
        self.assertFalse(self.check())

    def test_invalid_report_or_wrong_source(self):
        for report in (None, {}, dict(self.data, source_blend='other.blend'), dict(self.data, render_size=512),
                       dict(self.data, preview_only=True)):
            self.report.write_text(json.dumps(report), encoding='utf-8')
            self.assertFalse(self.check())
