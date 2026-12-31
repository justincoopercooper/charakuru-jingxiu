import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'bake_anime_npr_vrm.py'
SPEC = importlib.util.spec_from_file_location('npr', SCRIPT)
NPR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(NPR)


class PackOnlyTest(unittest.TestCase):
    def test_pack_only_preserves_asset_and_omits_unconfirmed_materials(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst, sdf, semantic = (Path(tmp) / p for p in ('in.vrm', 'out.vrm', 'sdf.png', 'semantic.png'))
            image = NPR.encode_png_bytes(NPR.np.full((16, 16, 3), [220, 158, 40], dtype='u1'))
            sdf.write_bytes(image)
            semantic.write_bytes(image)
            material = {'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}},
                        'extensions': {'VRMC_materials_mtoon': {'shadingShiftFactor': 0.1}}}
            roles = ['VRM_Face8K_MToon', 'VRM_Body_MToon', 'VRM_Hair_MToon', 'VRM_Globe.L_MToon']
            g = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(image)}],
                 'bufferViews': [{'buffer': 0, 'byteLength': len(image)}],
                 'images': [{'name': 'Albedo', 'bufferView': 0, 'mimeType': 'image/png'}],
                 'materials': [dict(material, name=r) for r in roles], 'textures': [{'source': 0}],
                 'extras': {'animeNprMasks': {'version': 1, 'bodyMaskImageIndex': 0}, 'other': 42}}
            NPR.save_glb(src, g, bytearray(image))
            before, old_bin = NPR.load_glb(src)
            for flags in ([], ['--body-mask', str(semantic)]):
                with self.subTest(flags=flags):
                    subprocess.run([sys.executable, str(SCRIPT), '--in', str(src), '--out', str(dst),
                                    '--pack-only', '--sdf', str(sdf), '--mask-size', '16', '--verify', *flags],
                                   check=True, capture_output=True, text=True)
                    after, new_bin = NPR.load_glb(dst)
                    for key in ('materials', 'textures'):
                        self.assertEqual(before[key], after[key])
                    self.assertEqual(before['images'], after['images'][:1])
                    self.assertEqual(old_bin[:len(image)], new_bin[:len(image)])
                    self.assertIn('animeFaceSdf', after['extras'])
                    self.assertEqual(42, after['extras']['other'])
                    masks = after['extras']['animeNprMasks']
                    self.assertIn('hairMaskImageIndex', masks)
                    if not flags:
                        self.assertNotIn('bodyMaskImageIndex', masks)
                    else:
                        body = after['images'][masks['bodyMaskImageIndex']]
                        view = after['bufferViews'][body['bufferView']]
                        start = view.get('byteOffset', 0)
                        self.assertEqual(image, new_bin[start:start + view['byteLength']])


if __name__ == '__main__':
    unittest.main()
