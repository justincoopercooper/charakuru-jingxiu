import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from preview_diff import compare_previews, measure


class PreviewDiffTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base, self.after = self.root / 'base', self.root / 'after'
        for folder in (self.base, self.after):
            folder.mkdir()
            path = folder / 'model_left.png'
            image = Image.new('RGBA', (64, 64), 'white')
            if folder == self.after:
                image.paste('red', (20, 20, 24, 24))
                image.putpixel((55, 59), (255, 255, 255, 0))
            image.save(path)
            data = dict(preview_only=True, engine='BLENDER_EEVEE', render_size=64,
                        pivot=[0, 0, 0], ortho_width=1, yaw_degrees={'left': 90},
                        renders={'left': str(path)})
            (folder / 'preview_report.json').write_text(json.dumps(data), encoding='utf-8')

    def test_detects_protected_change_and_never_overwrites(self):
        out = self.root / 'compare'
        args = dict(allowed={'left': [[20, 20, 24, 24]]}, out=out)
        result = compare_previews(self.base, self.after, ['left'], **args)
        self.assertEqual(result['next'], 'inspect_protected_changes')
        row = result['views']['left']
        self.assertEqual(row['changed_px'], 17)
        self.assertEqual(row['protected_changed_px'], 1)
        self.assertEqual(row['protected_box'], (55, 59, 56, 60))
        self.assertTrue((out / 'changes.json').is_file())
        with Image.open(out / 'left.png') as board:
            self.assertEqual(board.size, (64*3+8, 64))
        with self.assertRaises(FileExistsError):
            compare_previews(self.base, self.after, ['left'], **args)

    def test_catches_changed_camera_even_in_legacy_mode(self):
        path = self.after / 'preview_report.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        data['pivot'][1] = .01
        path.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaises(ValueError):
            compare_previews(self.base, self.after, ['left'], fixed=True)

    def test_legacy_previews_require_verified_camera(self):
        a, b = self.root / 'v1', self.root / 'v2'
        for folder in (a, b):
            folder.mkdir()
            Image.new('RGB', (32, 32), 'white').save(folder / 'front.png')
        with self.assertRaises(ValueError):
            compare_previews(a, b, ['front'])
        result = compare_previews(a, b, ['front'], fixed=True)
        self.assertEqual(result['changed_views'], [])
        self.assertIsNone(result['views']['front']['protected_changed_px'])
        self.assertEqual(result['next'], 'check_visibility_and_threshold')
        with self.assertRaises(ValueError):
            compare_previews(a, a, ['front'], fixed=True)

    def test_invalid_regions_and_hidden_pixels(self):
        for bad in ({}, {'left': None}, {'left': [[-1, 0, 64, 64]]}, {'left': [[0, 0, 0, 5]]}):
            with self.assertRaises(ValueError):
                compare_previews(self.base, self.after, ['left'], allowed=bad)
        result = compare_previews(self.base, self.after, ['left'], allowed={'left': []})
        self.assertEqual(result['views']['left']['protected_changed_px'], 17)
        a = Image.new('RGBA', (8, 8), (255, 0, 0, 0))
        b = Image.new('RGBA', (8, 8), (0, 0, 0, 0))
        self.assertEqual(measure(a, b, 0)[0]['changed_px'], 0)
        with self.assertRaises(ValueError):
            measure(a, b.resize((4, 4)), 0)
