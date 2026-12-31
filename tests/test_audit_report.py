import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_npr_pack_only import NPR


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


class AuditReportTest(unittest.TestCase):
    def test_preview_exit_never_reports_release_pass(self):
        src = (SCRIPTS / 'audit_vrm_full_gates.mjs').read_text(encoding='utf-8')
        tail = src[src.index('// GATES 7–8:'):]
        for issues, warnings, expected in [([], [], 0), ([], ['review'], 1)]:
            harness = ('const quick=["02"], stopFrame=142;'
                       f'const issues={json.dumps(issues)}, warnings={json.dumps(warnings)};')
            p = subprocess.run(['node', '--input-type=module', '-e', harness + tail],
                               capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(p.returncode, expected, p.stderr)
            self.assertIn('PREVIEW ONLY: 02 through frame 142', p.stdout)
            self.assertNotIn('ALL 8', p.stdout)

    def test_invalid_preview_args_are_rejected_before_asset_lookup(self):
        audit = SCRIPTS / 'audit_vrm_full_gates.mjs'
        stage = SCRIPTS / 'capture_charakuru_stage.mjs'
        for args, message in [([audit, 'missing.vrm', '--quick=99'], 'Use --quick'),
                              ([stage, 'missing.vrm', 'out', '--focus=02:35', '--verify-expressions'], 'Usage:')]:
            with self.subTest(args=args):
                p = subprocess.run(['node', *map(str, args)], capture_output=True, text=True, encoding='utf-8')
                self.assertEqual(p.returncode, 1)
                self.assertIn(message, p.stderr)
                self.assertNotIn('ENOENT', p.stderr)

    def test_gate_exit_blocks_missing_duplicate_reports_and_warnings(self):
        src = (SCRIPTS / 'audit_vrm_full_gates.mjs').read_text(encoding='utf-8')
        marker = '__G78_JSON__:'
        clean = marker + '{"issues":[],"warnings":[]}'
        warned = marker + '{"issues":[],"warnings":["review"]}'
        for stdout, expected in [('', 1), (clean + '\n' + clean, 1), (warned, 1), (clean, 0)]:
            with self.subTest(stdout=stdout):
                result = json.dumps({'stdout': stdout, 'status': 0})
                harness = ('import path from "node:path"; import {fileURLToPath} from "node:url";'
                           'const issues=[],warnings=[],existsSync=()=>true,vrmPath="sample";'
                           f'const spawnSync=()=>({result});')
                p = subprocess.run(['node', '--input-type=module', '-e', harness + src[src.index('const texAuditPy ='):]],
                                   capture_output=True, text=True, encoding='utf-8')
                self.assertEqual(p.returncode, expected, p.stderr)
                self.assertIn('AUDIT FAILED' if expected else 'ALL 8', p.stdout)

    def test_missing_neck_evidence_blocks_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'empty.vrm'
            NPR.save_glb(src, {'asset': {'version': '2.0'}, 'buffers': [{}]}, bytearray(4))
            p = subprocess.run([sys.executable, str(SCRIPTS/'audit_vrm_textures.py'), str(src)],
                               capture_output=True, text=True)
            data = json.loads(p.stdout.split('__G78_JSON__:')[-1])
            self.assertEqual(p.returncode, 1)
            self.assertTrue(any('G7-Missing' in e for e in data['issues']))
            self.assertTrue(any('G8-Missing' in e for e in data['issues']))

    def test_invalid_or_missing_subprocess_report_blocks_pass(self):
        src = (SCRIPTS / 'audit_vrm_full_gates.mjs').read_text(encoding='utf-8')
        start = src.index('const texAuditPy =')
        end = src.index("console.log('\\n===", start)
        for status, payload, expected in [(0, '', 1), (1, '', 1), (0, '{', 1), (0, '{}', 1),
                                           (1, '{"issues":[],"warnings":[]}', 1),
                                           (0, '{"issues":[],"warnings":[]}', 0),
                                           (1, '{"issues":["G7"],"warnings":[]}', 1)]:
            with self.subTest(status=status, payload=payload):
                result = json.dumps({'stdout': '__G78_JSON__:'+payload, 'status': status})
                harness = ('import path from "node:path"; import {fileURLToPath} from "node:url";'
                           'const issues=[],warnings=[],existsSync=()=>true,vrmPath="sample";'
                           f'const spawnSync=()=>({result});')
                p = subprocess.run(['node', '--input-type=module', '-e', harness + src[start:end] +
                                    'console.log(issues.length)'], capture_output=True, text=True, check=True)
                self.assertEqual(int(p.stdout.strip().splitlines()[-1]), expected)
