"""Fit registered front-contour correspondences on a read-only Pass 1 scan.

The control JSON contains ``contour`` entries with a scan ``vertex`` index and
``target_px`` in the scan's top-down front projection, plus
``anchors`` mapping left_eye/right_eye/nose/mouth (and optional additional
features) to nonempty lists of scan vertex indices. Targets must already have
been registered to this projection; this tool cannot establish camera parity.
Scan metadata must provide ``pupils_px`` (2x2), ``mouth_center_px`` (2), and
``ipd_px`` (scalar), all in that same projection. ``image_size`` is optional
for legacy 4096px scans. No landmarks are inferred from missing evidence.

The per-vertex support .npy has weights in [0, 1]. Supply a feathered semantic
face mask: 1 at contour controls; 0 on protected feature regions, hair, neck,
and other excluded geometry. Anchor indices must have exactly zero support.
The thin-plate field is C1, not C2 at its centers; mesh and mask sampling do
not guarantee continuous surface smoothness. The output is a candidate, not
a visual pass or a global self-intersection check.

The optional delta is relative to the scan's source pose, not necessarily
the Blender Basis key. Pass 1 consumes the source/corrected scan pair to
verify the neutral vertex order and compose the correction with existing keys.
"""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.interpolate import RBFInterpolator


FEATURES = ('left_eye', 'right_eye', 'nose', 'mouth')
DEFAULT_GUARDS = {'max_displacement_ipd': 0.08, 'min_edge_ratio': 0.5, 'max_edge_ratio': 2,
                  'min_area_ratio': 0.25}


def project(co, camera, pitch, size):
    x, y, z = co.astype(np.float64).T
    center = (size - 1) / 2
    return np.c_[center + (x - camera[0]) / pitch, center - (z - camera[2]) / pitch, -1000 * y]


def solve_field(centers, values, query):
    if np.linalg.matrix_rank(np.c_[np.ones(len(centers)), centers]) != 3:
        raise ValueError('RBF controls need non-collinear projected locations')
    fit = RBFInterpolator(centers, values, kernel='thin_plate_spline', degree=1, smoothing=0)
    if not np.allclose(fit(centers), values, rtol=0, atol=1e-8):
        raise ValueError('RBF failed to interpolate controls; remove near-duplicates')
    return fit(query)


def landmark_metadata(pupils, mouth, size):
    pupils, mouth = np.asarray(pupils, dtype=float), np.asarray(mouth, dtype=float)
    if (pupils.shape != (2, 2) or mouth.shape != (2,) or not np.isfinite(pupils).all()
            or not np.isfinite(mouth).all() or np.any((pupils < 0) | (pupils > size - 1))
            or np.any((mouth < 0) | (mouth > size - 1))):
        raise ValueError('Invalid registered pupil or mouth landmark')
    ipd = np.linalg.norm(pupils[1] - pupils[0])
    if not ipd > 0:
        raise ValueError('Pupils must have positive IPD')
    return {'pupils_px': pupils, 'mouth_center_px': mouth, 'ipd_px': ipd}


def mesh_guards(co, corrected, faces, moved, limits):
    affected = moved[faces].any(axis=1)
    before, after = (arr[faces[affected]].astype(float) for arr in (co, corrected))
    if not len(before):
        return {'affected_triangles': 0, 'min_edge_ratio': 1.0, 'max_edge_ratio': 1.0,
                'min_area_ratio': 1.0}
    e0, e1 = (tri[:, [1, 2, 0]] - tri for tri in (before, after))
    n0, n1 = (np.cross(edge[:, 0], -edge[:, 2]) for edge in (e0, e1))
    a0, a1 = (np.linalg.norm(normals, axis=1) for normals in (n0, n1))
    if (a0 == 0).any() or np.any(np.einsum('ij,ij->i', n0, n1) <= 0):
        raise ValueError('Deformation touches a degenerate, collapsed, or reversed triangle')
    area_ratio = float((a1 / a0).min())
    if area_ratio < limits['min_area_ratio']:
        raise ValueError(f'Deformation shrinks a triangle below the area limit (ratio {area_ratio:.3f})')
    ratio = np.linalg.norm(e1, axis=2) / np.linalg.norm(e0, axis=2)
    minimum, maximum = float(ratio.min()), float(ratio.max())
    if minimum < limits['min_edge_ratio'] or maximum > limits['max_edge_ratio']:
        raise ValueError(f'Deformation exceeds triangle edge limits (ratios {minimum:.3f} to {maximum:.3f})')
    return {'affected_triangles': int(affected.sum()), 'min_edge_ratio': minimum,
            'max_edge_ratio': maximum, 'min_area_ratio': area_ratio}


def deform_scan(scan, controls, support):
    """Return candidate scan arrays and measured local deformation diagnostics."""
    co, faces, points, camera, pitch = (np.asarray(scan[k]) for k in ('co', 'f', 'p', 'c', 'pitch'))
    size = np.asarray(scan.get('image_size', 4096))
    if size.shape != () or size.dtype.kind not in 'iu' or size < 2:
        raise ValueError('Invalid square scan image_size')
    if not {'pupils_px', 'mouth_center_px', 'ipd_px'} <= scan.keys():
        raise ValueError('Scan is missing registered landmark metadata; annotate pupils and mouth first')
    landmarks = landmark_metadata(scan['pupils_px'], scan['mouth_center_px'], size)
    ipd = landmarks['ipd_px']
    if np.shape(scan['ipd_px']) != () or not np.isclose(scan['ipd_px'], ipd, atol=1e-6, rtol=1e-6):
        raise ValueError('Scan IPD does not match its pupils')
    if (co.ndim != 2 or co.shape[1] != 3 or not len(co) or co.dtype.kind != 'f'
            or points.shape != co.shape or points.dtype.kind != 'f' or camera.shape != (3,)
            or pitch.shape != () or not (0 < pitch < 1)
            or not all(np.isfinite(a).all() for a in (co, points, camera))):
        raise ValueError('Invalid scan projection arrays co/p/c/pitch')
    if (faces.ndim != 2 or faces.shape[1] != 3 or not len(faces) or faces.dtype.kind not in 'iu'
            or faces.min() < 0 or faces.max() >= len(co)):
        raise ValueError('Invalid scan triangle indices')
    if not np.allclose(project(co, camera, pitch, size), points, rtol=0, atol=0.001):
        raise ValueError('Scan p is inconsistent with co/c/pitch front projection')
    support = np.asarray(support, dtype=float)
    if support.shape != (len(co),) or not np.isfinite(support).all() or ((support < 0) | (support > 1)).any():
        raise ValueError('Support must contain one finite weight in [0, 1] per scan vertex')

    def vertex(i):
        if type(i) is not int or not 0 <= i < len(co):
            raise ValueError(f'Invalid scan vertex index: {i!r}')
        return i

    anchors = controls['anchors']
    if not isinstance(anchors, dict):
        raise ValueError('Anchors must map feature names to vertex indices')
    for feature in FEATURES:
        if feature not in anchors:
            raise ValueError(f'Missing protected feature anchors: {feature}')
    fixed = set()
    for feature, indices in anchors.items():
        if not isinstance(indices, list) or not indices:
            raise ValueError(f'Provide at least one protected vertex for {feature}')
        fixed.update(vertex(i) for i in indices)
    fixed = np.array(sorted(fixed), dtype=int)
    if (support[fixed] != 0).any():
        raise ValueError('Protected feature anchors require exactly zero support')

    contour = controls['contour']
    requested = np.array([vertex(item['vertex']) for item in contour], dtype=int)
    targets = np.array([item['target_px'] for item in contour], dtype=float)
    if (not len(requested) or targets.shape != (len(requested), 2) or not np.isfinite(targets).all()
            or ((targets < 0) | (targets > size - 1)).any()):
        raise ValueError('Provide targets within the registered scan projection')
    if len(np.unique(requested)) != len(requested) or np.intersect1d(requested, fixed).size:
        raise ValueError('Contour vertices must be unique and must not overlap feature anchors')
    if (support[requested] != 1).any():
        raise ValueError('Contour vertices require unit support to reach their targets')
    locked = np.unique(np.vstack((points[fixed, :2], landmarks['pupils_px'], landmarks['mouth_center_px'])), axis=0)
    centers = np.vstack((points[requested, :2], locked))
    if len(np.unique(centers, axis=0)) != len(centers):
        raise ValueError('Contour controls must not share a projected position with another control or landmark')
    if len(centers) > 256:
        raise ValueError('Use no more than 256 RBF controls; protect dense regions with zero support instead')

    limits = {**DEFAULT_GUARDS, **controls.get('guards', {})}
    if (limits.keys() != DEFAULT_GUARDS.keys() or not all(np.isfinite(v) and v > 0 for v in limits.values())
            or not limits['min_edge_ratio'] <= 1 <= limits['max_edge_ratio'] or limits['min_area_ratio'] > 1):
        raise ValueError('Invalid local deformation guard limits')
    values = np.vstack(((targets - points[requested, :2]) / ipd, np.zeros((len(locked), 2))))
    valid = support > 0
    origin = landmarks['pupils_px'].mean(axis=0)
    displacements = solve_field((centers - origin) / ipd, values, (points[valid, :2] - origin) / ipd)
    displacements *= support[valid, None] * (ipd * pitch)
    if not np.isfinite(displacements).all():
        raise ValueError('RBF produced nonfinite displacements')
    corrected = co.copy()
    corrected[valid, 0] += displacements[:, 0]
    corrected[valid, 2] -= displacements[:, 1]
    moved = (corrected != co).any(axis=1)
    max_ipd = float(np.linalg.norm(corrected.astype(float) - co, axis=1).max() / (ipd * pitch))
    if max_ipd > limits['max_displacement_ipd']:
        raise ValueError(f'RBF displacement {max_ipd:.4f} IPD exceeds the configured limit')
    geometry = mesh_guards(co, corrected, faces, moved, limits)
    new_points = points.copy()
    new_points[moved, :2] = project(corrected[moved], camera, pitch, size)[:, :2]
    residual = float(np.linalg.norm(new_points[requested, :2] - targets, axis=1).max())
    if residual > 0.001:
        raise ValueError(f'RBF control interpolation residual is too large: {residual:.6f}px')
    return {**scan, 'co': corrected, 'p': new_points}, {
        'moved_vertices': int(moved.sum()), 'protected_anchors': len(locked), 'max_displacement_ipd': max_ipd,
        'max_control_error_px': residual, **geometry,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--scan', type=Path, required=True, help='Read-only input scan.npz')
    parser.add_argument('--controls', type=Path, required=True, help='JSON contour correspondences and fixed anchors')
    parser.add_argument('--support', type=Path, required=True, help='One semantic support weight per vertex (.npy)')
    parser.add_argument('--out', type=Path, required=True, help='New corrected scan NPZ')
    parser.add_argument('--delta', type=Path, help='Optional new Nx3 source-neutral-relative delta .npy')
    parser.add_argument('--landmarks', type=Path, help='For legacy scans: JSON with registered pupils_px and mouth_center_px')
    args = parser.parse_args()
    try:
        outputs = [p.resolve() for p in (args.out, args.delta) if p is not None]
        if len(set(outputs)) != len(outputs) or any(p.exists() for p in outputs):
            raise ValueError('Outputs must be distinct new paths; existing files are never overwritten')
        with np.load(args.scan, allow_pickle=False) as archive:
            scan = dict(archive)
        if args.landmarks:
            if {'pupils_px', 'mouth_center_px', 'ipd_px'} & scan.keys():
                raise ValueError('Landmark metadata already exists in the scan')
            annotated = json.loads(args.landmarks.read_text(encoding='utf-8-sig'))
            scan.update(landmark_metadata(annotated['pupils_px'], annotated['mouth_center_px'], scan.get('image_size', 4096)))
        controls = json.loads(args.controls.read_text(encoding='utf-8-sig'))
        support = np.load(args.support, allow_pickle=False)
        result, report = deform_scan(scan, controls, support)
        with args.out.open('xb') as stream:
            np.savez(stream, **result)
        if args.delta:
            with args.delta.open('xb') as stream:
                np.save(stream, result['co'] - scan['co'], allow_pickle=False)
    except (OSError, KeyError, TypeError, ValueError, np.linalg.LinAlgError) as exc:
        parser.exit(2, f'face_rbf: {exc}\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
