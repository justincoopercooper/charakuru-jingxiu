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
from reference_consensus import analyze, cached_mask, compare, silhouette
from repair_controller import ROUTES, plan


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
        self.assertIn('pass2', self.call('plan', '--brief')['next_check']['blocked_routes'])

    def test_defer_selects_independent_work_and_preserves_old_ledger(self):
        review = self.review(1, ['right.brow', 'left.lashes', 'back.curls'])
        self.call('begin', 'brow', 'pass2', 'right.brow')
        self.call('finish', 'brow', review, '--outcome', 'wrong-layer')
        self.assertEqual(self.call('plan')['deferred'], {})
        self.call('defer', 'right.brow', '--reason', 'reference missing')
        result = self.call('plan', review)
        self.assertEqual(result['deferred'], {'right.brow': 'reference missing'})
        self.assertEqual(result['next_check']['issue'], 'back.curls')
        self.assertEqual(result['latest']['counts']['fail'], 3)
        self.call('begin', 'trial', 'ink', 'right.brow', code=2)
        self.call('begin', 'curl', 'geometry', 'back.curls')
        self.assertEqual(self.call('plan', review)['next_check']['action'], 'check_shared_layers_only')
        self.call('resume', 'right.brow', 'front.eye_spacing', code=2)
        self.assertIn('right.brow', self.call('plan')['deferred'])
        self.call('resume', 'right.brow')
        self.assertEqual(self.call('plan')['pass2_used_in_ledger'], 1)
        self.call('begin', 'again', 'pass2', 'right.brow', code=2)

    def test_pending_hold_before_first_review(self):
        self.call('defer', 'right.brow', '--reason', 'confirm design')
        next_check = self.call('plan')['next_check']
        self.assertEqual(next_check['action'], 'collect_evidence')
        self.assertNotEqual(next_check['area'], 'eye_fringe')
        review = self.review(1, ['right.brow'])
        self.assertEqual(self.call('plan', review)['next_check']['action'], 'resolve_holds')
        self.call('resume', 'right.brow')
        self.call('begin', 'brow', 'geometry', 'right.brow')
        self.assertEqual(self.call('plan', review)['next_check'], {'action': 'resume_trial', 'name': 'brow'})
        self.call('defer', 'right.brow', '--reason', 'await better reference')
        self.assertEqual(self.call('plan', review)['next_check']['action'], 'resolve_holds')
        self.call('resume', 'right.brow')
        self.assertEqual(self.call('plan')['pending'], ['brow'])

    def test_plan_rotates_after_attempt_and_prioritizes_regression(self):
        first = self.review(1, ['left.eye', 'back.hair'])
        self.call('begin', 'eye', 'ink', 'left.eye')
        self.call('finish', 'eye', first, '--outcome', 'unchanged')
        self.assertEqual(self.call('plan', first)['next_check']['issue'], 'back.hair')
        second = self.review(2, ['left.eye', 'back.hair', 'right.ear'])
        self.assertEqual(self.call('plan', first, second)['next_check']['issue'], 'right.ear')

    def test_exhausted_regression_does_not_prevent_other_checks(self):
        first = self.review(1, ['left.ear'])
        second = self.review(2, ['right.brow', 'left.ear'])
        history = [dict(name=route, issues=['right.brow'], route=route, outcome='unsafe') for route in ROUTES]
        result = plan(history, [first, second])
        self.assertEqual(result['next_check']['issue'], 'left.ear')
        self.assertEqual(result['latest']['regressed'], ['right.brow'])
        self.assertEqual(plan(history, [second], {'left.ear': 'hold'})['next_check']['action'],
                         'inspect_source_only')

    def test_brief_includes_observation_and_route_limits(self):
        review = self.review(1, ['right.brow'])
        self.call('begin', 'a', 'ink', 'right.brow')
        self.call('finish', 'a', review, '--outcome', 'unsafe')
        result = self.call('plan', review, '--brief')
        self.assertNotIn('checks', result)
        self.assertEqual(result['next_check']['blocked_routes'], ['ink'])
        self.assertEqual(result['next_check']['observation'], 'Check right brow')

    def test_mask_cache_invalidates_and_recovers(self):
        path = self.root / 'ref.png'
        cache = self.root / 'cache'
        stats = {'hits': 0, 'misses': 0}
        image = Image.new('RGB', (32, 32), 'white')
        image.paste('black', (8, 4, 24, 28))
        image.save(path)
        ref = cached_mask(path, 20, cache, stats)
        with patch('reference_consensus.silhouette', side_effect=AssertionError):
            np.testing.assert_array_equal(cached_mask(path, 20, cache, stats), ref)
        entry = next(cache.glob('*.mask'))
        entry.write_bytes(bytes(entry.stat().st_size))
        np.testing.assert_array_equal(cached_mask(path, 20, cache, stats), ref)
        cached_mask(path, 21, cache, stats)
        image.paste('black', (4, 4, 8, 28))
        image.save(path)
        self.assertNotEqual(cached_mask(path, 20, cache, stats).shape, ref.shape)
        self.assertEqual(stats, {'hits': 1, 'misses': 4})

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
