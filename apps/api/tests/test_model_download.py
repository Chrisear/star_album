"""Offline HTTPX downloader contracts: fake HfApi/client, temporary files only.

No real network, models, downloads, inference, background jobs, or huge allocations.
Large-file branches use a 33 MiB truncated zero prefix and only 4-8 fake body bytes.
"""
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
from io import StringIO
import inspect
import itertools
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, call, patch

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import benchmark_gemma as downloader

LARGE = 33 * 1024**2
REPO = 'google/offline-test-fixture'
REVISION = 'a' * 40


class Headers(dict):
    """HTTP headers are case-insensitive, as in httpx.Headers."""
    def __init__(self, values=None):
        super().__init__((key.lower(), value) for key, value in (values or {}).items())

    def get(self, key, default=None):
        return super().get(key.lower(), default)


class FakeHTTPError(RuntimeError):
    def __init__(self, response):
        super().__init__(f'fake HTTP {response.status_code}')
        self.response = response


class FakeResponse:
    def __init__(self, status=206, headers=None, chunks=(), failure_after_chunks=None):
        self.status_code = status
        self.headers = Headers(headers)
        self.chunks = chunks
        self.failure_after_chunks = failure_after_chunks
        self.raw_iterations = 0
        self.decoded_iterations = 0
        self.url = 'https://cdn.invalid/expired-signed-url'  # Must not be reused.

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise FakeHTTPError(self)

    def iter_raw(self):
        self.raw_iterations += 1
        yield from self.chunks
        if self.failure_after_chunks is not None:
            raise self.failure_after_chunks

    def iter_bytes(self):
        self.decoded_iterations += 1
        yield from self.chunks
        if self.failure_after_chunks is not None:
            raise self.failure_after_chunks


class FakeClient:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.lock = threading.Lock()

    def stream(self, method, url, **kwargs):
        if method != 'GET':
            raise AssertionError('Only GET is permitted; HEAD is forbidden')
        with self.lock:
            self.calls.append((method, url, kwargs))
            index = len(self.calls) - 1
        return self.handler(index, url, kwargs)

    def head(self, *args, **kwargs):
        raise AssertionError('HEAD is forbidden')


def hash_zero_prefix(prefix, tail=b''):
    digest = sha256()
    block = b'\0' * (64 * 1024)
    while prefix:
        length = min(prefix, len(block))
        digest.update(block[:length])
        prefix -= length
    digest.update(tail)
    return digest.hexdigest()


def file_hash(path):
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(64 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def entry(name, size, expected):
    return SimpleNamespace(rfilename=name, size=size, lfs=SimpleNamespace(sha256=expected))


class ModelDownloadTests(unittest.TestCase):
    @contextmanager
    def fake_api(self, entries):
        fake = ModuleType('huggingface_hub')
        api = SimpleNamespace(model_info=Mock(return_value=SimpleNamespace(sha=REVISION, siblings=entries)))
        fake.HfApi = Mock(return_value=api)
        with patch.dict(sys.modules, {'huggingface_hub': fake}), patch.dict(os.environ), \
             patch.object(downloader.time, 'sleep') as sleep, redirect_stdout(StringIO()):
            yield api, sleep

    def arguments(self, root):
        return SimpleNamespace(repo=REPO, revision=REVISION, model=root, safetensors_only=True)

    def prefix(self, root, length, *, name='model.safetensors'):
        path = root / (name + '.part0')
        with path.open('wb') as stream:
            stream.truncate(length)
        return path

    def response(self, start, end, *, chunks, total=LARGE, **kwargs):
        return FakeResponse(headers={'Content-Range': f'bytes {start}-{end}/{total}', 'Content-Encoding': 'identity'}, chunks=chunks, **kwargs)

    def assert_no_success_manifest(self, root):
        self.assertFalse((root / 'benchmark-model-manifest.json').exists())

    def test_complete_cached_lfs_file_needs_metadata_but_no_get_or_head(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'model.safetensors'
            with target.open('wb') as stream:
                stream.truncate(LARGE)
            expected = hash_zero_prefix(LARGE)
            client = FakeClient(lambda *args: self.fail('Cached file must not trigger GET'))
            with self.fake_api([entry(target.name, LARGE, expected)]) as (api, sleep):
                downloader._download_https(self.arguments(root), client)
            api.model_info.assert_called_once_with(REPO, revision=REVISION, files_metadata=True)
            self.assertEqual(client.calls, [])
            sleep.assert_not_called()
            manifest = json.loads((root / 'benchmark-model-manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['revision'], REVISION)
            self.assertEqual(manifest['files'][0]['sha256'], expected)
            self.assertEqual(manifest['files'][0]['bytes'], LARGE)

    def test_large_partial_range_resumes_at_exact_byte_and_publishes_after_hash(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = LARGE - 4
            part = self.prefix(root, prefix)
            expected = hash_zero_prefix(prefix, b'DONE')
            response = self.response(prefix, LARGE - 1, chunks=[b'DONE'])
            def handler(index, url, kwargs):
                self.assertEqual(kwargs['headers']['Range'], f'bytes={prefix}-{LARGE - 1}')
                self.assertFalse((root / 'model.safetensors').exists())
                return response
            client = FakeClient(handler)
            with self.fake_api([entry('model.safetensors', LARGE, expected)]):
                downloader._download_https(self.arguments(root), client)
            target = root / 'model.safetensors'
            self.assertEqual(target.stat().st_size, LARGE)
            self.assertEqual(file_hash(target), expected)
            self.assertEqual(response.raw_iterations, 1)
            self.assertEqual(response.decoded_iterations, 0)
            self.assertEqual(len(client.calls), 1)
            self.assertFalse(part.exists())
            self.assertFalse(target.with_suffix('.safetensors.partial').exists())
            self.assertTrue((root / 'benchmark-model-manifest.json').is_file())

    def test_bad_status_range_total_or_encoding_never_consumes_body_or_changes_prefix(self):
        cases = (
            (200, {'Content-Range': f'bytes {LARGE - 4}-{LARGE - 1}/{LARGE}'}),
            (206, {'Content-Range': f'bytes 0-{LARGE - 1}/{LARGE}'}),
            (206, {'Content-Range': f'bytes {LARGE - 4}-{LARGE - 1}/{LARGE + 1}'}),
            (206, {'Content-Range': f'bytes {LARGE - 4}-{LARGE - 1}/{LARGE}', 'Content-Encoding': 'gzip'}),
        )
        for status, headers in cases:
            with self.subTest(status=status, headers=headers), TemporaryDirectory() as tmp:
                root = Path(tmp)
                prefix = LARGE - 4
                part = self.prefix(root, prefix)
                before = file_hash(part)
                target = root / 'model.safetensors'
                target.write_bytes(b'old-target-must-not-be-replaced')
                responses = []
                def handler(*args):
                    response = FakeResponse(status, headers, [b'EVIL'])
                    responses.append(response)
                    return response
                client = FakeClient(handler)
                with self.fake_api([entry(target.name, LARGE, hash_zero_prefix(prefix, b'GOOD'))]) as (_, sleep):
                    with self.assertRaises(ValueError):
                        downloader._download_https(self.arguments(root), client)
                self.assertEqual(len(client.calls), 8)
                self.assertEqual(sleep.call_count, 7)
                self.assertTrue(all(response.raw_iterations == 0 for response in responses))
                self.assertEqual(part.stat().st_size, prefix)
                self.assertEqual(file_hash(part), before)
                self.assertEqual(target.read_bytes(), b'old-target-must-not-be-replaced')
                self.assert_no_success_manifest(root)

    def test_large_lfs_hash_mismatch_does_not_publish_target_or_remove_parts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = LARGE - 4
            part = self.prefix(root, prefix)
            target = root / 'model.safetensors'
            target.write_bytes(b'old-safe-target')
            client = FakeClient(lambda *args: self.response(prefix, LARGE - 1, chunks=[b'EVIL']))
            with self.fake_api([entry(target.name, LARGE, hash_zero_prefix(prefix, b'GOOD'))]):
                with self.assertRaisesRegex(ValueError, 'LFS SHA256 mismatch'):
                    downloader._download_https(self.arguments(root), client)
            self.assertEqual(target.read_bytes(), b'old-safe-target')
            self.assertEqual(part.stat().st_size, LARGE)
            self.assertTrue(target.with_suffix('.safetensors.partial').is_file())
            self.assert_no_success_manifest(root)
            # A repeated failure must remain fail-closed too. Do not require the
            # current bad-part retention/retry policy; recovery may be improved.
            client.calls.clear()
            with self.fake_api([entry(target.name, LARGE, hash_zero_prefix(prefix, b'GOOD'))]):
                with self.assertRaisesRegex(ValueError, 'LFS SHA256 mismatch'):
                    downloader._download_https(self.arguments(root), client)
            self.assert_no_success_manifest(root)

    def test_small_lfs_hash_mismatch_preserves_old_target_and_no_manifest(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'model.safetensors'
            target.write_bytes(b'old-safe-target')
            client = FakeClient(lambda *args: FakeResponse(status=200, chunks=[b'EVIL']))
            with self.fake_api([entry(target.name, 4, sha256(b'GOOD').hexdigest())]) as (_, sleep):
                with self.assertRaisesRegex(ValueError, 'LFS SHA256 mismatch'):
                    downloader._download_https(self.arguments(root), client)
            self.assertEqual(len(client.calls), 4)
            self.assertEqual(sleep.call_args_list, [call(2), call(4), call(6)])
            self.assertEqual(target.read_bytes(), b'old-safe-target')
            self.assert_no_success_manifest(root)

    def test_every_retry_uses_fresh_fixed_revision_resolve_get_and_retry_after_cap(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = LARGE - 4
            self.prefix(root, prefix)
            responses = [FakeResponse(429, {'Retry-After': '999'}), FakeResponse(403, {'Retry-After': '7'}),
                         self.response(prefix, LARGE - 1, chunks=[b'DONE'])]
            client = FakeClient(lambda index, *args: responses[index])
            with self.fake_api([entry('model.safetensors', LARGE, hash_zero_prefix(prefix, b'DONE'))]) as (_, sleep), \
                 patch.object(downloader.time, 'time_ns', side_effect=itertools.count(100)):
                downloader._download_https(self.arguments(root), client)
            self.assertEqual(sleep.call_args_list, [call(120), call(7)])
            urls = [url for method, url, kwargs in client.calls]
            expected_prefix = f'https://huggingface.co/{REPO}/resolve/{REVISION}/model.safetensors?download=true&cachebust='
            self.assertEqual(urls, [expected_prefix + str(value) for value in (100, 101, 102)])
            self.assertTrue(all(method == 'GET' for method, _, _ in client.calls))
            self.assertTrue(all('cdn.invalid' not in url for url in urls))

    def test_stream_error_retains_new_raw_bytes_and_next_attempt_resumes_after_them(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = LARGE - 8
            part = self.prefix(root, prefix)
            starts = []
            def handler(index, url, kwargs):
                starts.append(kwargs['headers']['Range'])
                if index == 0:
                    return self.response(prefix, LARGE - 1, chunks=[b'ABCD'], failure_after_chunks=ConnectionError('fake lost connection'))
                with part.open('rb') as stream:
                    stream.seek(prefix)
                    self.assertEqual(stream.read(), b'ABCD')
                return self.response(prefix + 4, LARGE - 1, chunks=[b'EFGH'])
            client = FakeClient(handler)
            with self.fake_api([entry('model.safetensors', LARGE, hash_zero_prefix(prefix, b'ABCDEFGH'))]) as (_, sleep):
                downloader._download_https(self.arguments(root), client)
            self.assertEqual(starts, [f'bytes={prefix}-{LARGE - 1}', f'bytes={prefix + 4}-{LARGE - 1}'])
            sleep.assert_called_once_with(2)
            self.assertEqual(file_hash(root / 'model.safetensors'), hash_zero_prefix(prefix, b'ABCDEFGH'))

    def test_attempt_budget_240_seconds_keeps_bytes_and_resumes_without_real_wait(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = LARGE - 8
            self.prefix(root, prefix)
            responses = [self.response(prefix, LARGE - 1, chunks=[b'ABCD']), self.response(prefix + 4, LARGE - 1, chunks=[b'EFGH'])]
            client = FakeClient(lambda index, *args: responses[index])
            with self.fake_api([entry('model.safetensors', LARGE, hash_zero_prefix(prefix, b'ABCDEFGH'))]) as (_, sleep), \
                 patch.object(downloader.time, 'monotonic', side_effect=[0, 241, 250, 251]):
                downloader._download_https(self.arguments(root), client)
            self.assertEqual([kwargs['headers']['Range'] for _, _, kwargs in client.calls],
                             [f'bytes={prefix}-{LARGE - 1}', f'bytes={prefix + 4}-{LARGE - 1}'])
            sleep.assert_called_once_with(2)

    def test_overlong_raw_body_never_publishes_target_or_success_manifest(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prefix = LARGE - 4
            part = self.prefix(root, prefix)
            client = FakeClient(lambda *args: self.response(prefix, LARGE - 1, chunks=[b'TOO-LONG']))
            with self.fake_api([entry('model.safetensors', LARGE, hash_zero_prefix(prefix, b'GOOD'))]):
                with self.assertRaises(ValueError):
                    downloader._download_https(self.arguments(root), client)
            self.assertLessEqual(len(client.calls), 8)
            # Assert publication safety, not the current oversized-cache bug;
            # do not make a future fail-before-write fix violate this test.
            self.assertFalse((root / 'model.safetensors').exists())
            self.assert_no_success_manifest(root)

    def test_first_completed_fatal_range_cancels_queued_and_sets_stop_event(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            submitted = []
            futures = []
            pool = Mock()
            def submit(function, spec):
                future = Mock()
                if spec[0] == 2:
                    future.result.side_effect = ValueError('fatal range 2')
                submitted.append((function, spec))
                futures.append(future)
                return future
            pool.submit.side_effect = submit
            client = FakeClient(lambda *args: self.fail('Queued work must not access network'))
            with self.fake_api([entry('model.safetensors', 5 * 64 * 1024**2, '1' * 64)]), \
                 patch('concurrent.futures.ThreadPoolExecutor', return_value=pool), \
                 patch('concurrent.futures.as_completed', side_effect=lambda mapping: [list(mapping)[2]]):
                with self.assertRaisesRegex(ValueError, 'fatal range 2'):
                    downloader._download_https(self.arguments(root), client)
            self.assertEqual(len(submitted), 5)
            self.assertTrue(all(future.cancel.call_count == 1 for future in futures))
            pool.shutdown.assert_called_once_with(wait=True, cancel_futures=True)
            stopped = inspect.getclosurevars(submitted[0][0]).nonlocals['stopped']
            self.assertTrue(stopped.is_set())
            with self.assertRaisesRegex(RuntimeError, 'Download stopped'):
                submitted[-1][0](submitted[-1][1])
            self.assertEqual(client.calls, [])
            self.assert_no_success_manifest(root)

    def test_partial_success_does_not_write_manifest_after_later_file_fails(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = b'{"fixture":true}'
            files = [entry('config.json', len(good), sha256(good).hexdigest()),
                     entry('model.safetensors', 4, sha256(b'GOOD').hexdigest())]
            client = FakeClient(lambda index, url, kwargs: FakeResponse(status=200, chunks=[good if url.endswith('config.json') else b'EVIL']))
            with self.fake_api(files):
                with self.assertRaisesRegex(ValueError, 'LFS SHA256 mismatch'):
                    downloader._download_https(self.arguments(root), client)
            self.assertEqual((root / 'config.json').read_bytes(), good)
            self.assertFalse((root / 'model.safetensors').exists())
            self.assert_no_success_manifest(root)

    def test_httpx_wrapper_preserves_proxy_defaults_tls_identity_and_timeouts(self):
        fake_httpx = ModuleType('httpx')
        timeout = object()
        fake_httpx.Timeout = Mock(return_value=timeout)
        context = MagicMock()
        client = object()
        context.__enter__.return_value = client
        fake_httpx.Client = Mock(return_value=context)
        fake_certifi = ModuleType('certifi')
        fake_certifi.where = Mock(return_value='fake-local-certificate.pem')
        tls = object()
        with TemporaryDirectory() as tmp, patch.dict(sys.modules, {'httpx': fake_httpx, 'certifi': fake_certifi}), \
             patch('ssl.create_default_context', return_value=tls) as create_tls, \
             patch.object(downloader, '_download_https') as implementation:
            args = self.arguments(Path(tmp))
            downloader.download(args)
            implementation.assert_called_once_with(args, client)
        create_tls.assert_called_once_with(cafile='fake-local-certificate.pem')
        fake_httpx.Timeout.assert_called_once_with(30, connect=20)
        kwargs = fake_httpx.Client.call_args.kwargs
        self.assertIs(kwargs['verify'], tls)
        self.assertIs(kwargs['timeout'], timeout)
        self.assertTrue(kwargs['follow_redirects'])
        self.assertEqual(kwargs['headers'], {'Accept-Encoding': 'identity'})
        self.assertIsNot(kwargs.get('trust_env'), False)
        self.assertNotIn('proxy', kwargs)  # Do not bypass the existing configured route.

    def test_failed_rerun_does_not_rewrite_old_manifest_as_fresh_success(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / 'benchmark-model-manifest.json'
            prior = b'{"revision":"old-run","files":[]}'
            marker.write_bytes(prior)
            before = marker.stat().st_mtime_ns
            client = FakeClient(lambda *args: FakeResponse(status=200, chunks=[b'EVIL']))
            with self.fake_api([entry('model.safetensors', 4, sha256(b'GOOD').hexdigest())]):
                with self.assertRaisesRegex(ValueError, 'LFS SHA256 mismatch'):
                    downloader._download_https(self.arguments(root), client)
            self.assertEqual(marker.read_bytes(), prior)
            self.assertEqual(marker.stat().st_mtime_ns, before)
            self.assertFalse((root / 'model.safetensors').exists())

    def test_repository_path_escape_is_rejected_before_any_get(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'inside'
            client = FakeClient(lambda *args: self.fail('Escaping repository path must not reach GET'))
            with self.fake_api([entry('../outside.safetensors', 4, sha256(b'GOOD').hexdigest())]):
                with self.assertRaisesRegex(ValueError, 'Unsafe repository path'):
                    downloader._download_https(self.arguments(root), client)
            self.assertFalse((Path(tmp) / 'outside.safetensors').exists())
            self.assertEqual(client.calls, [])
            self.assert_no_success_manifest(root)


if __name__ == '__main__':
    unittest.main()
