# -*- coding: utf-8 -*-
"""The hand-off: the running EXE never touches its own folder, it starts the newest
build it can find and leaves. These tests keep that promise and its guards."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import store
import updater


class VersionFolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        patcher = patch.object(store, 'APP_HOME', self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, version, size=16):
        exe = self.home / 'versions' / version / 'MultaqaLibrary.exe'
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b'x' * size)
        return exe

    def test_the_download_lands_in_its_own_folder(self):
        target = updater.staged_exe('1.10')
        self.assertEqual(target.parent.name, '1.10')
        self.assertEqual(target.name, 'MultaqaLibrary.exe')
        self.assertEqual(target.parent.parent.name, 'versions')

    def test_builds_are_listed_newest_first(self):
        self.build('1.9')
        self.build('1.10')
        self.build('1.8')
        names = [name for name, _ in updater.installed_versions()]
        self.assertEqual(names, ['1.10', '1.9', '1.8'])

    def test_only_a_strictly_newer_build_is_offered(self):
        self.build('1.9')
        self.assertIsNone(updater.newest_staged('1.9'))
        self.assertIsNone(updater.newest_staged('1.10'))
        self.build('1.10')
        found = updater.newest_staged('1.9')
        self.assertIsNotNone(found)
        self.assertEqual(found[0], '1.10')

    def test_an_empty_folder_offers_nothing(self):
        self.assertIsNone(updater.newest_staged('1.9'))

    def test_pruning_keeps_the_newest_and_the_running_one(self):
        self.build('1.7')
        self.build('1.8')
        self.build('1.9')
        self.build('1.10')
        running = self.home / 'versions' / '1.7' / 'MultaqaLibrary.exe'
        updater.prune_versions(keep=2, running=running)
        left = sorted(name for name, _ in updater.installed_versions())
        self.assertEqual(left, ['1.10', '1.7', '1.9'])

    def test_running_from_source_never_hands_off(self):
        self.build('1.10')
        with patch.object(updater, 'running_exe', return_value=None):
            self.assertFalse(updater.handoff_if_newer('1.9'))

    def test_a_hand_off_never_hops_twice(self):
        self.build('1.10')
        with patch.object(updater, 'running_exe', return_value=Path('/tmp/app.exe')):
            self.assertFalse(updater.handoff_if_newer('1.9', ['app', '--handoff=1.8']))

    def test_the_new_build_is_started_with_the_version_it_came_from(self):
        exe = self.build('1.10')
        calls = []

        class Fake:
            def __init__(self, args, **kwargs):
                calls.append(args)

        with patch.object(updater, 'running_exe', return_value=Path('/tmp/app.exe')), \
                patch.object(updater.subprocess, 'Popen', Fake):
            self.assertTrue(updater.handoff_if_newer('1.9', ['app']))
        self.assertEqual(calls[0][0], str(exe))
        self.assertEqual(calls[0][1], '--handoff=1.9')

    def test_a_real_hand_off_starts_a_real_process(self):
        """Not a mock: the build is a real executable and it really runs."""
        exe = self.home / 'versions' / '1.10' / 'MultaqaLibrary.exe'
        exe.parent.mkdir(parents=True, exist_ok=True)
        marker = self.home / 'ran.txt'
        # it stays up past the guard, the way a real window does
        exe.write_text('#!/bin/sh\nsleep 2\nprintf "%s" "$@" > "%s"\n' % ('%s', marker))
        exe.chmod(0o755)
        with patch.object(updater, 'running_exe', return_value=Path('/tmp/app.exe')):
            self.assertTrue(updater.handoff_if_newer('1.9', ['app']))
        for _ in range(80):
            if marker.exists() and marker.read_text():
                break
            time.sleep(0.05)
        self.assertEqual(marker.read_text(), '--handoff=1.9')

    def test_a_build_that_dies_at_once_keeps_the_current_one_running(self):
        """A blocked or broken EXE must not leave him with nothing on screen."""
        exe = self.home / 'versions' / '1.10' / 'MultaqaLibrary.exe'
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text('#!/bin/sh\nexit 1\n')
        exe.chmod(0o755)
        with patch.object(updater, 'running_exe', return_value=Path('/tmp/app.exe')):
            self.assertFalse(updater.handoff_if_newer('1.9', ['app']))
        self.assertIn('1.10', updater.LAST_ERROR)
        self.assertIn('update.log', str(updater.log_path()))

    def test_a_build_that_will_not_start_at_all_is_reported_too(self):
        exe = self.home / 'versions' / '1.10' / 'MultaqaLibrary.exe'
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b'not an executable')

        def refuse(args, **kwargs):
            raise OSError(13, 'blocked by the system')

        with patch.object(updater, 'running_exe', return_value=Path('/tmp/app.exe')), \
                patch.object(updater.subprocess, 'Popen', refuse):
            self.assertFalse(updater.handoff_if_newer('1.9', ['app']))
        self.assertIn('1.10', updater.LAST_ERROR)

    def test_every_check_leaves_its_answer_in_the_log(self):
        updater.note('check: manifest 1.12 / running 1.10')
        self.assertIn('manifest 1.12', updater.log_path().read_text(encoding='utf-8'))
