from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts' / 'firmware_audit'))
import check_runtime


class RuntimeDependencyContextTests(unittest.TestCase):
    def audit(self, reachable, present=True, musl=True, other=False):
        interp = '/lib/ld-musl-aarch64.so.1' if musl else '/lib/ld-linux.so.1'
        files = ['usr/bin/main', interp[1:], 'usr/lib/private/partx0.so']
        if present:
            files.append('usr/lib/private/dep.so')
        if other:
            files.append('usr/bin/second')
        dirs = {str(parent).replace('\\', '/') for f in files for parent in Path(f).parents}
        entries = ([dict(path=f, type='file', mode=0o755) for f in files]
                   + [dict(path=p, type='directory', mode=0o755) for p in dirs if p != '.'])
        r = [dict(path='usr/bin/main', interpreter=interp,
                  search_paths=['/usr/lib/private'], needed=['partx0.so'] if reachable else []),
             dict(path='usr/lib/private/partx0.so', interpreter=None, needed=['dep.so'])]
        if present:
            r.append(dict(path='usr/lib/private/dep.so', interpreter=None, needed=[]))
        if other:
            r.append(dict(path='usr/bin/second', interpreter=interp, needed=['partx0.so'],
                          search_paths=[]))
        with patch.object(check_runtime, 'validate_inventory', return_value=entries):
            return check_runtime.audit_inventory({}, r)

    def test_musl_inherits_a_proven_callers_search_path(self):
        self.assertEqual(self.audit(True)['status'], 'pass')

    def test_unreached_plugin_with_present_provider_is_not_pass(self):
        self.assertEqual(self.audit(False)['status'], 'unverified')

    def test_missing_dependency_still_fails(self):
        self.assertEqual(self.audit(False, present=False)['status'], 'fail')
        self.assertEqual(self.audit(True, present=False)['status'], 'fail')

    def test_non_musl_parent_does_not_inherit_this_model(self):
        self.assertEqual(self.audit(True, musl=False)['status'], 'fail')

    def test_search_paths_not_shared_across_processes(self):
        self.assertEqual(self.audit(True, other=True)['status'], 'fail')
