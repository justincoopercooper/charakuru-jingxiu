import itertools
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from check_head_views import CHECKS
from defect_tracker import track
from head_fidelity import verdict
from reference_consensus import analyze, compare, silhouette


class RepairTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def review(self, number, failures):
        data = {'master_sha256': f'{number:064x}', 'views': {}}
        for side, parts in CHECKS.items():
            data['views'][side] = {'checks': {
                key: dict(status='fail' if f'{side}.{key}' in failures else 'pass', note=f'Check {side} {key}')
                for key in parts.split()
            }}
        path = self.root / f'{number}.json'
        path.write_text(json.dumps(data), encoding='utf-8-sig')
        return path

    def call(self, *args, code=0):
        p = subprocess.run([sys.executable, '-B', SCRIPTS / 'repair_controller.py', *args],
                           cwd=self.root, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn('Traceback', p.stderr)
        return json.loads(p.stdout) if not code else p.stderr

    def test_both_sides_are_required(self):
        for states in itertools.product(['PASS', 'FAIL', 'UNJUDGEABLE', None], repeat=4):
            views = {k: {'status': s} for k, s in zip(CHECKS, states) if s}
            views['left38'] = {'status': 'PASS'}
            expected = 'FAIL' if 'FAIL' in states else 'PASS' if states.count('PASS') == 4 else 'UNJUDGEABLE'
            self.assertEqual(verdict(views), expected)

    def test_observations_are_not_attempts(self):
        first = self.review(1, ['left.eye', 'right.eye'])
        second = self.review(2, ['left.eye', 'back.curls'])
        data = track([first, second])
        self.assertEqual(data['open']['left.eye']['consecutive_reviews'], 2)
        self.assertEqual(data['history'][-1]['cleared'], ['right.eye'])
        with self.assertRaises(ValueError):
            track([first, first])
        result = self.call('plan', first, second)
        self.assertFalse((self.root / 'head-repairs.sqlite3').exists())
        self.assertEqual(result['latest']['regressed'], ['back.curls'])
        self.assertEqual(result['pass2_used_in_ledger'], 0)
        self.assertEqual(next(iter(result['checks'])), 'check_shared_silhouette_and_strands')
        item = json.loads(second.read_text(encoding='utf-8-sig'))
        del item['views']['left']['checks']['eye']
        item['views']['right']['checks']['eye']['status'] = 'occluded'
        second.write_text(json.dumps(item), encoding='utf-8')
        result = self.call('plan', first, second)
        self.assertEqual(result['unverified'], ['left.eye'])
        self.assertEqual(result['latest']['cleared'], [])
        self.assertEqual(result['latest']['visibility_or_evidence_lost'], ['left.eye', 'right.eye'])

    def test_recovery_and_budget(self):
        evidence = self.review(1, ['left.lips'])
        self.call('begin', 'a', 'geometry', 'left.lips')
        self.assertEqual(self.call('plan')['pending'], ['a'])
        self.call('begin', 'b', 'ink', 'left.lips', code=2)
        self.call('finish', 'a', evidence, '--error', 'gap_px', 'nan', '1', code=2)
        self.call('finish', 'a', evidence, '--error', 'gap_px', '2', '2')
        self.call('finish', 'a', evidence, '--outcome', 'improved', code=2)
        self.call('begin', 'b', 'geometry', 'right.lips', 'left.lips')
        result = self.call('finish', 'b', evidence, '--error', 'gap_px', '2', '1')
        self.assertTrue(result['keep_for_review'])
        self.call('begin', 'c', 'geometry', 'left.lips', code=2)
        self.call('begin', 'c', 'ink', 'left.lips')
        self.call('finish', 'c', evidence, '--outcome', 'unsafe')
        self.call('begin', 'd', 'ink', 'left.lips', code=2)
        self.call('begin', 'd', 'geometry', 'right.lips')

    def test_projection_budget_is_per_head(self):
        evidence = self.review(1, [])
        for name, key in (('test1', 'left.eye'), ('test2', 'front.brow')):
            self.call('begin', name, 'pass2', key)
            self.call('finish', name, evidence, '--outcome', 'unchanged')
        self.call('begin', 'third', 'pass2', 'right.lips', code=2)
        self.assertEqual(self.call('plan')['pass2_used_in_ledger'], 2)

    def test_silhouette_separates_conflicts(self):
        ref = np.eye(6, dtype=bool)
        other = ref.copy()
        other[0, 2] = True
        model = ref.copy()
        model[1, 1] = False
        values, board = compare(ref, other[:, ::-1], model, model[:, ::-1], draw=True)
        self.assertEqual(board.getpixel((2, 0)), (248, 185, 69))
        self.assertEqual(board.getpixel((1, 1)), (217, 55, 81))
        self.assertEqual(values['disagreement_pixels'], 1)
        self.assertEqual(values['shared_error_by_view'], [1, 1])
        self.assertEqual(values['error_in_disagreement'], 1)
        self.assertEqual(values['model_iou'], 1)

    def test_masks_and_matched_baselines(self):
        path = self.root / 'ref.png'
        image = Image.new('RGB', (64, 64), 'white')
        image.save(path)
        with self.assertRaises(ValueError):
            silhouette(path, 20)
        image.paste('black', (16, 4, 48, 60))
        image.save(path)
        render = Image.new('RGBA', (64, 64))
        render.paste('white', (16, 4, 48, 60))
        for side in CHECKS:
            render.save(self.root / f'model_{side}.png')
        job = self.root / 'job.json'
        data = {'references': dict.fromkeys(CHECKS, 'ref.png'), 'out_dir': '.'}
        job.write_text(json.dumps(data), encoding='utf-8')
        result, tiles = analyze(job, baseline=job)
        self.assertFalse(tiles)
        self.assertEqual(result['pairs']['front_back']['shared_error'], 0)
        other = self.root / 'other.json'
        data['references']['back'] = 'model_back.png'
        other.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaises(ValueError):
            analyze(job, baseline=other)

    def test_preview_selection_and_profile_boxes(self):
        with patch.dict(sys.modules, {'bpy': MagicMock(), 'mathutils': MagicMock()}):
            module = runpy.run_path(str(SCRIPTS / 'multiview_batch.py'))
        views = module['select_views']
        self.assertEqual([k for k, v in views({'include_oblique': False})], list(CHECKS))
        self.assertEqual(views({'preview_views': ['right38', 'low']}), [('right38', -38), ('low', 0)])
        for names in ([], 'front', ['fron'], ['left', 'left']):
            with self.assertRaises(ValueError):
                views({'preview_views': names})
        with self.assertRaises(ValueError):
            views({'preview_views': ['front'], 'out_blend': 'main.blend'})
        image = np.zeros((100, 100, 4))
        mask = np.ones((100, 100), bool)
        crop = module['profile_slice']
        self.assertEqual(crop(image, mask)[1].shape, (42, 100))
        self.assertEqual(crop(image, mask, [.2, .4, .7, .8])[1].shape, (40, 50))
        with self.assertRaises(ValueError):
            crop(image, mask, [-.1, 0, .6, .7])
