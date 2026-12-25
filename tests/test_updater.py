# -*- coding: utf-8 -*-
"""The update path must never break a working install.

These tests keep the three promises the shop depends on: a manifest is only trusted
when it is complete, a download is only used when its sha256 matches, and a failed
download leaves whatever was there before untouched.
"""
import hashlib
import json
import os
import ssl
import sys
import urllib.request
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import store
import updater


class VersionTest(unittest.TestCase):
    def test_numbers_not_words(self):
        self.assertTrue(updater.is_newer('1.10', '1.9'))
        self.assertTrue(updater.is_newer('2.0', '1.99'))
        self.assertFalse(updater.is_newer('1.2', '1.2'))
        self.assertFalse(updater.is_newer('1.2', '1.3'))

    def test_loose_spellings(self):
        self.assertTrue(updater.is_newer('v1.3', '1.2'))
        self.assertTrue(updater.is_newer('1.2.1', '1.2'))
        self.assertFalse(updater.is_newer('1.2.0', '1.2'))
        self.assertFalse(updater.is_newer('', '1.2'))


class ManifestTest(unittest.TestCase):
    def payload(self, **changes):
        data = dict(version='1.3', url='https://example.com/MultaqaLibrary.exe',
                    sha256='a' * 64, size=1000, notes='إصلاح الطباعة')
        data.update(changes)
        return json.dumps(data, ensure_ascii=False)

    def test_complete_manifest(self):
        release = updater.parse_manifest(self.payload())
        self.assertEqual(release['version'], '1.3')
        self.assertEqual(release['sha256'], 'a' * 64)
        self.assertEqual(release['notes'], 'إصلاح الطباعة')

    def test_refuses_incomplete_or_unsafe(self):
        for bad in (self.payload(version=''), self.payload(sha256='abc'),
                    self.payload(url='http://example.com/x.exe'),
                    self.payload(url=''), 'not json', '[]'):
            with self.assertRaises(updater.UpdateError):
                updater.parse_manifest(bad)


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / 'source.exe'
        self.source.write_bytes(b'MZ' + os.urandom(4096))
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()

    def release(self, digest=None):
        return dict(version='1.3', url=self.source.as_uri(), sha256=digest or self.digest, size=0)

    def test_verified_download_lands_whole(self):
        target = self.base / 'out' / 'MultaqaLibrary-1.3.exe'
        updater.download(self.release(), target)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), self.digest)
        self.assertEqual(list(target.parent.glob('*.part')), [])

    def test_wrong_hash_installs_nothing(self):
        target = self.base / 'out' / 'MultaqaLibrary-1.3.exe'
        with self.assertRaises(updater.UpdateError):
            updater.download(self.release('b' * 64), target)
        self.assertFalse(target.exists())
        self.assertEqual(list(target.parent.glob('*.part')), [])

    def test_failed_download_keeps_the_working_copy(self):
        target = self.base / 'out' / 'MultaqaLibrary-1.3.exe'
        target.parent.mkdir(parents=True)
        target.write_bytes(b'previous build')
        with self.assertRaises(updater.UpdateError):
            updater.download(self.release('c' * 64), target)
        self.assertEqual(target.read_bytes(), b'previous build')

    def test_broken_link_is_a_sentence(self):
        missing = dict(version='1.3', url=(self.base / 'nope.exe').as_uri(),
                       sha256=self.digest, size=0)
        with self.assertRaises(updater.UpdateError):
            updater.download(missing, self.base / 'out.exe')

    def test_stage_reuses_a_verified_copy(self):
        with patch.object(updater.store, 'APP_HOME', self.base / 'home'):
            first = updater.stage(self.release())
            second = updater.stage(self.release())
        self.assertEqual(first, second)
        self.assertEqual(hashlib.sha256(first.read_bytes()).hexdigest(), self.digest)

    def test_progress_counts_up_to_a_hundred(self):
        seen = []
        updater.download(self.release(), self.base / 'p.exe', progress=seen.append)
        self.assertTrue(seen)
        self.assertTrue(all(0 <= pct <= 99 for pct in seen))


class FetchTest(unittest.TestCase):
    """The look for a new build has to survive a shop PC that is not his PC."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        patcher = patch.object(store, 'APP_HOME', self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        pause = patch.object(updater, 'RETRY_PAUSE', 0)
        pause.start()
        self.addCleanup(pause.stop)

    def manifest(self, version='1.13'):
        return json.dumps(dict(version=version, url='https://example.com/a.exe',
                               sha256='a' * 64, size=10)).encode('utf-8')

    def response(self, body):
        class Reply:
            status = 200

            def read(self, size=None):
                return body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False
        return Reply()

    def log(self):
        path = updater.log_path()
        return path.read_text(encoding='utf-8') if path.exists() else ''

    def test_a_slow_first_answer_is_asked_again(self):
        calls = []

        class Fake:
            def open(self, request, timeout=None):
                calls.append(timeout)
                if len(calls) == 1:
                    raise URLError('timed out')
                return self_reply

        self_reply = self.response(self.manifest())
        with patch.object(updater, 'opener', return_value=Fake()):
            release = updater.fetch('https://example.com/update.json')
        self.assertEqual(release['version'], '1.13')
        self.assertEqual(len(calls), 2)
        self.assertIn('timed out', self.log())

    def test_the_wait_is_long_enough_to_be_a_wait(self):
        seen = []

        class Fake:
            def open(self, request, timeout=None):
                seen.append(timeout)
                return reply

        reply = self.response(self.manifest())
        with patch.object(updater, 'opener', return_value=Fake()):
            updater.fetch('https://example.com/update.json')
        self.assertGreaterEqual(seen[0], 30)

    def test_a_refused_certificate_says_so_in_arabic(self):
        class Fake:
            def open(self, request, timeout=None):
                raise URLError(ssl.SSLCertVerificationError('certificate verify failed'))

        with patch.object(updater, 'opener', return_value=Fake()):
            with self.assertRaises(updater.UpdateError) as caught:
                updater.fetch('https://example.com/update.json')
        self.assertIn('شهادة الأمان', str(caught.exception))
        self.assertIn('SSLCertVerificationError', self.log())

    def test_a_missing_name_says_dns(self):
        class Fake:
            def open(self, request, timeout=None):
                raise URLError('[Errno -2] Name or service not known')

        with patch.object(updater, 'opener', return_value=Fake()):
            with self.assertRaises(updater.UpdateError) as caught:
                updater.fetch('https://example.com/update.json')
        self.assertIn('DNS', str(caught.exception))

    def test_a_refusing_proxy_says_proxy(self):
        class Fake:
            def open(self, request, timeout=None):
                raise URLError('Tunnel connection failed: 407 Proxy Authentication Required')

        with patch.object(updater, 'opener', return_value=Fake()):
            with self.assertRaises(updater.UpdateError) as caught:
                updater.fetch('https://example.com/update.json')
        self.assertIn('proxy', str(caught.exception))

    def test_the_log_names_the_exception_and_the_proxy(self):
        class Fake:
            def open(self, request, timeout=None):
                raise URLError('connection reset by peer')

        with patch.object(updater, 'opener', return_value=Fake()), \
                patch.object(updater, 'system_proxies',
                             return_value={'https': 'http://10.0.0.1:8080'}):
            with self.assertRaises(updater.UpdateError):
                updater.fetch('https://example.com/update.json')
        text = self.log()
        self.assertIn('URLError', text)
        self.assertIn('10.0.0.1:8080', text)
        self.assertIn('attempt 1', text)
        self.assertIn('attempt 2', text)

    def test_the_machine_proxy_is_what_the_opener_uses(self):
        with patch.object(urllib.request, 'getproxies',
                          return_value={'https': 'http://10.0.0.1:8080', 'no': ''}):
            self.assertEqual(updater.system_proxies(), {'https': 'http://10.0.0.1:8080'})

    def test_a_certificate_the_suite_signed_says_which_fix(self):
        """Kaspersky re-signs TLS with its own root: the sentence must not blame the clock."""
        inner = ssl.SSLCertVerificationError(1, 'certificate verify failed: unable to get local issuer certificate')
        inner.verify_message = 'unable to get local issuer certificate'
        sentence = updater.connection_sentence(URLError(inner))
        self.assertIn('شهادة الأمان', sentence)
        self.assertIn('موثوقة', sentence)
        self.assertNotIn('ساعة', sentence)

    def test_an_expired_certificate_blames_the_clock(self):
        inner = ssl.SSLCertVerificationError(1, 'certificate verify failed: certificate has expired')
        inner.verify_message = 'certificate has expired'
        sentence = updater.connection_sentence(URLError(inner))
        self.assertIn('ساعة الحاسبة', sentence)
        self.assertIn('التاريخ والوقت', sentence)

    def test_a_renamed_certificate_blames_what_sits_in_the_middle(self):
        inner = ssl.SSLCertVerificationError(1, 'certificate verify failed: Hostname mismatch')
        inner.verify_message = 'Hostname mismatch, certificate is not valid for github.com'
        self.assertIn('وسيط', updater.connection_sentence(URLError(inner)))

    def test_verification_is_never_switched_off(self):
        context = updater.ssl_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_the_machine_store_is_read_beside_the_user_one(self):
        if os.name != 'nt':
            self.assertEqual(updater.machine_root_certificates(), [])
            self.assertEqual(updater.user_root_certificates(), [])

    def test_a_registry_certificate_blob_becomes_pem(self):
        der = b'\x30\x03\x02\x01\x01'
        blob = b'\x00' * 12 + der
        pem = updater.blob_as_pem(blob)
        self.assertTrue(pem.startswith('-----BEGIN CERTIFICATE-----'))
        self.assertIn('MAMCAQE=', pem.replace('\n', ''))
        self.assertEqual(updater.blob_as_pem(b'not a certificate'), '')


class InstallTest(unittest.TestCase):
    def test_running_exe_is_none_from_source(self):
        self.assertIsNone(updater.running_exe())


class SettingTest(unittest.TestCase):
    def test_update_url_survives_beside_rate_and_theme(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = store.Catalog(Path(tmp) / 'data')
            rate, theme, books = catalog.load()
            catalog.set_setting('update_url', 'https://example.com/update.json')
            self.assertEqual(catalog.get_setting('update_url'), 'https://example.com/update.json')
            self.assertEqual(catalog.get_setting('missing', 'fallback'), 'fallback')
            # the pair the rest of the app reads is untouched
            self.assertEqual(catalog.load(), (rate, theme, books))


if __name__ == '__main__':
    unittest.main()
