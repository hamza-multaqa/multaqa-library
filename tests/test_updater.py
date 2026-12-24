# -*- coding: utf-8 -*-
"""The update path must never break a working install.

These tests keep the three promises the shop depends on: a manifest is only trusted
when it is complete, a download is only used when its sha256 matches, and a failed
download leaves whatever was there before untouched.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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


class SwapTest(unittest.TestCase):
    def test_script_is_plain_ascii(self):
        # cmd reads the batch file in the console codepage, so Arabic there would corrupt it
        updater.SWAP_BAT.encode('ascii')

    def test_apply_refuses_without_a_real_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / 'nothing.exe'
            self.assertFalse(updater.apply(missing, target=missing, relaunch=False))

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
