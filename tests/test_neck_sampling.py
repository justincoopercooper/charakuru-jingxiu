import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_npr_pack_only import NPR


AUDIT = Path(os.environ.get('NECK_TEST_AUDIT', Path(__file__).resolve().parents[1] / 'scripts' / 'audit_vrm_textures.py'))


def fixture(path, neck_rgb, skin_slot=True, transformed=True):
    buf = bytearray()
    gltf = dict(asset={'version': '2.0'}, buffers=[{}], bufferViews=[], accessors=[])

    def view(data):
        buf.extend(bytes(-len(buf) % 4))
        i = len(gltf['bufferViews'])
        gltf['bufferViews'].append(dict(buffer=0, byteOffset=len(buf), byteLength=len(data)))
        buf.extend(data)
        return i

    def accessor(data, kind):
        array = NPR.np.asarray(data, dtype='<f4')
        idx = len(gltf['accessors'])
        gltf['accessors'].append(dict(bufferView=view(array.tobytes()), componentType=5126,
                                      count=len(array), type=kind))
        return idx

    cheek = [245, 225, 208]
    gold = [230, 185, 95]
    pixels = NPR.np.array([[gold, gold], [neck_rgb, cheek], [gold, gold], [[255, 254, 253]] * 2], dtype='u1')
    gltf['images'] = [dict(bufferView=view(NPR.encode_png_bytes(pixels)), mimeType='image/png')]
    gltf['textures'] = [{'source': 0}]
    gltf['materials'] = [dict(name=name, pbrMetallicRoughness={'baseColorTexture': {'index': 0}})
                         for name in ('Face8K', 'BodySkin' if skin_slot else 'Body')]
    gltf['materials'][1]['pbrMetallicRoughness']['baseColorTexture']['extensions'] = {
        'KHR_texture_transform': {'texCoord': 1, 'offset': [0, .125]}}
    tri = [[.014, 1.441, 0], [.021, 1.445, 0], [.018, 1.450, .004]]
    collar_tri = [[x, 1.410 + (y - 1.441), z] for x, y, z in tri]
    face = {'POSITION': accessor(tri * 8, 'VEC3'), 'TEXCOORD_0': accessor([[.75, .375]] * 24, 'VEC2')}
    body = {'POSITION': accessor(tri * 6 + collar_tri * 12, 'VEC3'),
            'TEXCOORD_0': accessor([[.25, .875]] * 54, 'VEC2'),
            'TEXCOORD_1': accessor([[.25, .25]] * 18 + [[.25, 0]] * 36, 'VEC2')}
    gltf['meshes'] = [{'primitives': [dict(attributes=attrs, material=i)]} for i, attrs in enumerate((face, body))]
    parent = {'children': [1, 3, 4]}
    if transformed:
        parent.update(translation=[.7, .2, -.3], rotation=[0, 0, math.sqrt(.5), math.sqrt(.5)], scale=[2, 2, 2])
    gltf['nodes'] = [parent, {'translation': [0, 1.40, 0], 'children': [2]},
                     {'translation': [0, .08, 0]}, {'mesh': 0}, {'mesh': 1}]
    gltf['extensions'] = {'VRMC_vrm': {'humanoid': {'humanBones': {'neck': {'node': 1}, 'head': {'node': 2}}}}}
    gltf['buffers'][0]['byteLength'] = len(buf)
    NPR.save_glb(path, gltf, buf)


class NeckSamplingTest(unittest.TestCase):
    def audit(self, rgb, **options):
        with tempfile.TemporaryDirectory() as tmp:
            vrm = Path(tmp) / 'neck.vrm'
            fixture(vrm, rgb, **options)
            p = subprocess.run([sys.executable, str(AUDIT), str(vrm)], capture_output=True, text=True, encoding='utf-8',
                               env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
            self.assertIn('__G78_JSON__:', p.stdout, p.stderr)
            report = json.loads(p.stdout.rsplit('__G78_JSON__:', 1)[-1])
            return [e for e in report['issues'] if 'G7-' in e], p.stdout

    def test_world_axis_and_primary_uv_keep_collar_out_of_neck_sample(self):
        for transformed in (False, True):
            with self.subTest(transformed=transformed):
                errors, stdout = self.audit([245, 225, 208], transformed=transformed)
                self.assertEqual(errors, [])
                self.assertIn('6 neck triangles', stdout)

    def test_actual_skin_difference_still_fails_at_unchanged_threshold(self):
        errors, _ = self.audit([245, 225, 193])
        self.assertEqual(len(errors), 1)
        self.assertIn('G7-SkinMismatch', errors[0])
        errors, _ = self.audit([245, 225, 194])
        self.assertEqual(errors, [])

    def test_missing_semantic_skin_slot_is_not_a_pass(self):
        errors, _ = self.audit([245, 225, 208], skin_slot=False)
        self.assertEqual(len(errors), 1)
        self.assertIn('G7-MissingSamples', errors[0])
