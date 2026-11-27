"""Exercise worker supervision only: no model import, download or actual process."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[3]
def load(name,filename):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/filename)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

gemma=load('gemma_lifecycle_test','benchmark_gemma.py')
siglip=load('siglip_lifecycle_test','benchmark_siglip.py')

class BenchmarkLifecycleTests(unittest.TestCase):
    def test_gemma_rejects_and_replaces_stale_success(self):
        with TemporaryDirectory() as temp:
            result=Path(temp)/'gemma-e2b-cpu.json'
            result.write_text('{"status":"ok","device":"CPU"}')
            os.utime(result,(1,1))
            process=Mock()
            process.wait.return_value=2
            with patch.object(gemma,'DEFAULT_RESULTS',Path(temp)),patch.object(sys,'argv',['benchmark_gemma.py','--devices','CPU']),patch.object(gemma.subprocess,'Popen',return_value=process):
                self.assertEqual(gemma.main(),1)
            fresh=json.loads(result.read_text())
            self.assertEqual(fresh['status'],'process_failed')
            self.assertEqual(fresh['returncode'],2)
            self.assertIn('stale',fresh['note'])

    @unittest.skipUnless(os.name=='nt','Windows redirector process tree')
    def test_gemma_timeout_kills_only_owned_worker_tree(self):
        with TemporaryDirectory() as temp:
            process=Mock(pid=54321)
            process.wait.side_effect=[subprocess.TimeoutExpired('fake-worker',1),1]
            with patch.object(gemma,'DEFAULT_RESULTS',Path(temp)),patch.object(sys,'argv',['benchmark_gemma.py','--devices','CPU','--timeout','1']),patch.object(gemma.subprocess,'Popen',return_value=process),patch.object(gemma.subprocess,'run') as kill:
                self.assertEqual(gemma.main(),1)
                argv=kill.call_args.args[0]
                self.assertEqual(argv[-4:],['/PID','54321','/T','/F'])
            self.assertEqual(json.loads((Path(temp)/'gemma-e2b-cpu.json').read_text())['status'],'timeout')

    @unittest.skipUnless(os.name=='nt','Windows redirector process tree')
    def test_siglip_timeout_kills_only_owned_worker_tree(self):
        with TemporaryDirectory() as temp:
            process=Mock(pid=54322)
            process.wait.side_effect=[subprocess.TimeoutExpired('fake-worker',1),1]
            with patch.object(siglip,'RESULTS',Path(temp)),patch.object(siglip.subprocess,'Popen',return_value=process),patch.object(siglip.subprocess,'run') as kill:
                result=siglip.child(['--worker','probe'],Path(temp)/'result.json',1)
                self.assertEqual(result['status'],'timeout')
                self.assertEqual(kill.call_args.args[0][-4:],['/PID','54322','/T','/F'])

if __name__=='__main__':
    unittest.main()
