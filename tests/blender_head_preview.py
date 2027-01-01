"""Run only in a factory-startup background Blender with --python-exit-code 1."""
import json
from pathlib import Path
import runpy
import sys
import tempfile

import bpy


def smoke(root):
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'multiview_batch.py'
    main = runpy.run_path(str(script))['main']
    load_image = main.__globals__['load_image_rgba_topdown']
    decoded = []

    def counted_load(path):
        decoded.append(path)
        return load_image(path)

    main.__globals__['load_image_rgba_topdown'] = counted_load
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1)
    bpy.context.object.name = 'Fixture'
    bpy.ops.wm.save_as_mainfile(filepath=str(root / 'source.blend'))
    job = root / 'job.json'
    data = dict(blend='source.blend', out_dir='test', head='Fixture', render_size=96, samples=1,
                preview_views=['left38', 'right38', 'left135', 'low'])
    job.write_text(json.dumps(data), encoding='utf-8')
    sys.argv = ['blender', '--', str(job)]
    main()
    folder = root / 'test'
    report = json.loads((folder / 'preview_report.json').read_text(encoding='utf-8'))
    assert report['preview_only'] and report['comparison'] is None
    assert report['yaw_degrees'] == dict(left38=38, right38=-38, left135=135, low=0)
    assert set(report['renders']) == set(data['preview_views'])
    assert not (folder / 'multiview_report.json').exists()
    assert not decoded
    for name in report['renders'].values():
        with Path(name).open('rb') as stream:
            assert stream.read(8) == b'\x89PNG\r\n\x1a\n'
    try:
        main()
    except ValueError as exc:
        assert 'empty directory' in str(exc)
    else:
        raise AssertionError('A preview must not overwrite prior evidence')
    del data['preview_views']
    data.update(out_dir='full', include_oblique=False, clay_front=False, board_tile=64,
                references=dict(zip(('front', 'left', 'right', 'back'), report['renders'].values())),
                profile_boxes={'left': {'reference': [.1, .1, .9, .9], 'model': [.1, .1, .9, .9]}})
    job.write_text(json.dumps(data), encoding='utf-8')
    main()
    report = json.loads((root / 'full' / 'multiview_report.json').read_text(encoding='utf-8'))
    assert not report['preview_only']
    assert len(decoded) == len(set(decoded)) == 8
    assert set(report['renders']) == set(data['references'])
    assert report['comparison']['views']['left']['profile_boxes'] == data['profile_boxes']['left']
    assert Path(report['comparison']['board']).is_file()
    bpy.ops.wm.read_factory_settings(use_empty=True)


if __name__ == '__main__':
    if not bpy.app.background or '--factory-startup' not in sys.argv:
        raise RuntimeError('Requires a separate --background --factory-startup Blender')
    with tempfile.TemporaryDirectory() as temp:
        smoke(Path(temp))
    print('HEAD_PREVIEW_SMOKE_OK')
