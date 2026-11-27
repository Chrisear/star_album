"""Windows entry contract tests with copied scripts and fake workers: NEVER infer/download."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[3]


@unittest.skipUnless(os.name == 'nt', 'Windows entry points')
class ProjectEntryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.scripts = self.root / 'scripts'
        self.scripts.mkdir()
        shutil.copyfile(ROOT / 'project.bat', self.root / 'project.bat')
        shutil.copyfile(ROOT / 'scripts/project.ps1', self.scripts / 'project.ps1')
        (self.scripts / 'python-runtime.ps1').write_text(
            'function Resolve-BootstrapPython { param([string]$PythonExe) return $PythonExe }\n'
            'function Get-ProjectPython { param([string]$Root,[string]$PythonExe) return $PythonExe }\n',
            encoding='utf-8')
        self.capture = self.root / 'capture.json'
        self.sample_config = self.root / 'data/benchmarks/growth-sample-library/library.config.json'
        self.custom = self.root / 'chosen index config.json'
        self.custom.write_text('{}', encoding='utf-8')
        # This process script is a fake. It cannot import/invoke the real worker.
        fake = ('import json,sys\nfrom pathlib import Path\n'
                'Path(__file__).resolve().parents[1].joinpath("capture.json").write_text(json.dumps(sys.argv[1:]))\n'
                'raise SystemExit(4)\n')
        (self.scripts / 'process_sample_library.py').write_text(fake, encoding='utf-8')
        (self.scripts / 'export-library.py').write_text(fake.replace('SystemExit(4)', 'SystemExit(0)'), encoding='utf-8')
        self.child('start-local.ps1', 'param([string]$LibraryConfig,[string]$PythonExe,[switch]$NoBrowser,[switch]$SmokeTest,[switch]$KeepRunning,[switch]$InstallDependencies)',
                   '@{config=$LibraryConfig; noBrowser=[bool]$NoBrowser; smoke=[bool]$SmokeTest; keep=[bool]$KeepRunning}')
        self.child('process-library.ps1', 'param([string]$Command,[string]$Config,[string]$PythonExe,[switch]$Offline,[int]$Limit)',
                   '@{command=$Command; config=$Config; limit=$Limit}')

    def child(self, name, parameters, result):
        (self.scripts / name).write_text(parameters + '\n' + result +
            " | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 (Join-Path $PSScriptRoot '../capture.json')\nexit 0\n", encoding='utf-8')

    def invoke(self, action, *args, expected=0):
        result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                                 str(self.scripts / 'project.ps1'), '-Command', action,
                                 '-PythonExe', sys.executable, *map(str, args)],
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def captured(self):
        return json.loads(self.capture.read_text(encoding='utf-8-sig'))

    def ready_sample(self):
        self.sample_config.parent.mkdir(parents=True, exist_ok=True)
        self.sample_config.write_text(json.dumps(dict(source_id='public-fixture', data_dir='./prepared',
                                                     source_root='OFFLINE-DO-NOT-READ')), encoding='utf-8')
        data = self.sample_config.parent / 'prepared'
        data.mkdir(exist_ok=True)
        (data / 'library.sqlite3').write_bytes(b'fixture-existence-only')

    def test_only_preview_and_parameter_forwarding(self):
        self.invoke('preview', '-NoBrowser', '-SmokeTest')
        self.assertEqual(self.captured(), dict(config='', noBrowser=True, smoke=True, keep=False))
        self.invoke('preview', '-Config', self.custom, '-KeepRunning')
        self.assertEqual(self.captured()['config'], str(self.custom))
        self.assertTrue(self.captured()['keep'])
        for removed in ('demo', 'samples', 'start'):
            self.invoke(removed, expected=1)
        help_text = self.invoke('help').stdout
        self.assertIn('preview', help_text)
        self.assertNotIn('Preview built-in', help_text)

    def test_double_click_entry_runs_preview_without_menu(self):
        result = subprocess.run(['cmd.exe', '/d', '/c', 'project.bat'], cwd=self.root,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.capture.is_file(), result.stdout + result.stderr)
        self.assertEqual(self.captured(), dict(config='', noBrowser=False, smoke=False, keep=False))

    def test_process_calls_only_fake_new_worker_and_preserves_exit_code(self):
        self.invoke('process', '-Config', self.custom, '-Device', 'GPU', '-Batch', '4', '-Limit', '12', expected=4)
        self.assertEqual(self.captured(), ['--device', 'GPU', '--config', str(self.custom), '--batch', '4', '--limit', '12'])
        # Safe default is tested against the fake copied worker, not the real model.
        self.invoke('process', expected=4)
        self.assertEqual(self.captured(), ['--device', 'AUTO'])
        self.invoke('process', '-Config', self.root / 'absent.json', expected=3)
        self.invoke('process', '-Batch', '-1', expected=2)
        self.invoke('process', '-Offline', expected=2)
        self.invoke('preview', '-Device', 'CPU', expected=2)

    def test_status_and_export_default_to_ready_sample_and_never_initialize(self):
        self.invoke('status', expected=3)
        self.invoke('library-export', '-IncludePrivateData', expected=3)
        self.assertFalse(self.sample_config.parent.exists())
        self.ready_sample()
        self.invoke('status')
        self.assertEqual(self.captured()['config'], str(self.sample_config))
        self.invoke('status', '-Config', self.custom)
        self.assertEqual(self.captured()['config'], str(self.custom))
        self.invoke('library-export', expected=2)
        self.invoke('library-export', '-IncludePrivateData')
        self.assertEqual(self.captured(), ['--include-private-data', '--config', str(self.sample_config)])
        for retired in ('ai-setup', 'model-download', 'demo', 'samples', 'start'):
            self.invoke(retired, expected=1)
        self.invoke('index', expected=3)

    def configure(self, config=None, sample_photos=False):
        text = (ROOT / 'scripts/start-local.ps1').read_text(encoding='utf-8')
        function = text[text.index('function Configure-LocalAlbum {'):text.index('function Test-ArchivePreview(')]
        root = str(self.root).replace("'", "''")
        selected = str(config or '').replace("'", "''")
        script = (f"$ErrorActionPreference='Stop'\n$Root='{root}'\n$RunDir=Join-Path $Root '.local-run/test-run'\n"
                  f"$LibraryConfig='{selected}'\n$Demo=$false\n$SamplePhotos=${str(sample_photos).lower()}\n"
                  "$env:PHOTO_LIBRARY_CONFIG='PRIVATE-SENTINEL-DO-NOT-READ'\n"
                  "function Fail([string]$Message) { throw $Message }\n" + function +
                  "\nConfigure-LocalAlbum\n@{sample=[bool]$SamplePhotos; demo=[bool]$Demo; config=$env:PHOTO_LIBRARY_CONFIG; "
                  "archive=$env:ALBUM_ARCHIVE_DIR; growth=$env:ALBUM_GROWTH_DB} | ConvertTo-Json -Compress\n")
        harness = self.root / 'configure-fixture.ps1'
        harness.write_text(script, encoding='utf-8-sig')
        result = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(harness)],
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_preview_selection_does_not_touch_originals_or_inherited_private_config(self):
        empty = self.configure()
        self.assertTrue(empty['demo'])
        self.assertFalse(empty['sample'])
        self.assertIsNone(empty['config'])
        self.assertIn('album-demo', empty['growth'])
        archive = self.root / '.local-run/album-growth-samples/archive/album.sqlite3'
        archive.parent.mkdir(parents=True)
        archive.touch()
        cached = self.configure()
        self.assertTrue(cached['sample'])
        self.assertFalse(cached['demo'])
        self.assertIsNone(cached['config'])
        self.assertIn('album-growth-samples', cached['growth'])
        self.ready_sample()
        ready = self.configure()
        self.assertFalse(ready['sample'])
        self.assertEqual(ready['config'], str(self.sample_config))
        self.assertIn('album-processed-growth', ready['growth'])
        self.assertIn('legacy-only-no-archive', ready['archive'])
        forced = self.configure(sample_photos=True)
        self.assertTrue(forced['sample'])
        self.assertIsNone(forced['config'])
        explicit = self.root / 'other fixture.json'
        (self.root / 'other-prepared').mkdir()
        (self.root / 'other-prepared/library.sqlite3').write_bytes(b'fixture')
        explicit.write_text(json.dumps(dict(source_id='other', data_dir='./other-prepared',
                                           source_root='OFFLINE-DO-NOT-READ')), encoding='utf-8')
        chosen = self.configure(explicit)
        self.assertEqual(chosen['config'], str(explicit))
        self.assertEqual(Path(chosen['growth']), self.root / 'data/growth.sqlite3')


if __name__ == '__main__':
    unittest.main()
