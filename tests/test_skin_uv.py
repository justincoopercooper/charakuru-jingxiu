import importlib.util
from pathlib import Path
import sys
from unittest import TestCase, mock

import numpy as np


path = Path(__file__).resolve().parents[1] / 'scripts/bake_toon_emit_4k.py'
spec = importlib.util.spec_from_file_location('baker', path)
baker = importlib.util.module_from_spec(spec)
with mock.patch.dict(sys.modules, bpy=mock.Mock()):
    spec.loader.exec_module(baker)


class SkinMaskTest(TestCase):
    def test_dark_skin_keeps_shading_inside_reviewed_neck(self):
        src = np.full((16, 16, 4), .065, dtype='f4')
        src[1, 1, :3] = .059
        image = mock.Mock(size=(16, 16))
        image.pixels.__getitem__ = mock.Mock(return_value=src.ravel())
        data = dict(skin_reviewed=True, skin_rgb_linear=[.08, .04, .02],
                    neck_tris=[[[0, 0], [1, 0], [0, 1]]], body_protected_tris=[])
        baker._postprocess_baked_image(image, None, 'body', data, baker.reviewed_anchor(data))
        result = image.pixels.foreach_set.call_args.args[0].reshape(src.shape)
        np.testing.assert_allclose(result[3, 3, :3], data['skin_rgb_linear'], rtol=1e-5)
        self.assertTrue((result[1, 1, :3] < result[3, 3, :3]).all())

    def test_rejects_unreviewed_or_invalid_anchor_and_missing_protection(self):
        valid = dict(skin_reviewed=True, skin_rgb_linear=[.21, .12, .08], neck_tris=[[[0,0],[1,0],[0,1]]], body_protected_tris=[])
        np.testing.assert_allclose(baker.reviewed_anchor(valid), valid['skin_rgb_linear'])
        for data in ({}, dict(valid, skin_rgb_linear=[100, 128, 155]), dict(valid, skin_reviewed=False),
                     dict(valid, skin_rgb_linear=[float('nan'), 0, 0]), dict(valid, body_protected_tris=None)):
            with self.assertRaises(ValueError):
                baker.reviewed_anchor(data)

    def test_collar_inside_bounding_box_is_not_skin(self):
        tri = [[0, 0], [1, 0], [0, 1]]
        for vertices in (tri, tri[::-1]):
            mask = baker._rasterize_tris_np([vertices], 16, 8)
            self.assertTrue(mask[1, 1])
            self.assertFalse(mask[6, 13])
            self.assertEqual(mask.sum(), 64)

    def test_empty_or_degenerate_faces(self):
        for tris in ([], [[[.2, .2], [.3, .3], [.4, .4]]], [[[2, 2], [3, 2], [2, 3]]]):
            self.assertFalse(baker._rasterize_tris_np(tris, 16, 16).any())

    def test_skin_write_requires_review_and_excludes_protected_triangles(self):
        anchor = [.3, .15, .09]
        src = np.full((16, 16, 4), .65, dtype='f4')
        tri = [[0, 0], [1, 0], [0, 1]]
        guard = [[0, 0], [.35, 0], [0, .35]]
        for reviewed in (False, True):
            image = mock.Mock(size=(16, 16))
            image.pixels.__getitem__ = mock.Mock(return_value=src.copy().ravel())
            data = {'neck_tris': [tri], 'body_protected_tris': [guard], 'skin_reviewed': reviewed}
            baker._postprocess_baked_image(image, None, 'body', data, np.array(anchor))
            result = image.pixels.foreach_set.call_args.args[0].reshape(src.shape)
            np.testing.assert_array_equal(result[1, 1], src[1, 1])
            np.testing.assert_array_equal(result[14, 14], src[14, 14])
            np.testing.assert_allclose(result[6, 5, :3], anchor if reviewed else src[6, 5, :3])
