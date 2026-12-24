# -*- coding: utf-8 -*-
"""The hand-off that replaces the running EXE must survive a Windows path with Arabic
in it, and must always leave a result the app can show on the next start."""
import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import updater


class HelperScriptTest(unittest.TestCase):
    def test_arabic_folder_reaches_the_helper_untouched(self):
        target = r'E:\محمد\Multaqa-Library-1.0\MultaqaLibrary.exe'
        script = updater.helper_script(target, r'C:\Temp\new.exe', 4242, False, '1.6')
        self.assertIn("$target = 'E:\\محمد\\Multaqa-Library-1.0\\MultaqaLibrary.exe'", script)
        self.assertIn('$appPid = 4242', script)
        self.assertIn('$relaunch = $false', script)
        # what actually travels on the command line is UTF-16 base64, so no codepage
        # and no quoting stands between the path and PowerShell
        encoded = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        self.assertEqual(base64.b64decode(encoded).decode('utf-16-le'), script)

    def test_a_quote_in_a_path_cannot_end_the_literal(self):
        script = updater.helper_script("E:\\it's\\app.exe", 'new.exe', 1, False, '1.6')
        self.assertIn("'E:\\it''s\\app.exe'", script)

    def test_relaunch_is_carried_as_a_boolean(self):
        script = updater.helper_script('a.exe', 'b.exe', 7, True, '1.6')
        self.assertIn('$relaunch = $true', script)


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        patcher = patch.object(updater, 'status_path', lambda: self.folder / 'apply.json')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_result_is_read_once_then_forgotten(self):
        updater.write_status(dict(state='failed', step='replace',
                                  message='ما قدرنا نبدّل الملف', version='1.6'))
        result = updater.take_apply_result()
        self.assertEqual(result['state'], 'failed')
        self.assertEqual(result['step'], 'replace')
        self.assertEqual(result['message'], 'ما قدرنا نبدّل الملف')
        self.assertIsNone(updater.take_apply_result())

    def test_nothing_to_report_is_not_an_error(self):
        self.assertIsNone(updater.take_apply_result())

    def test_a_broken_status_file_is_swallowed(self):
        (self.folder / 'apply.json').write_text('not json', encoding='utf-8')
        self.assertIsNone(updater.take_apply_result())
        self.assertFalse((self.folder / 'apply.json').exists())

    def test_apply_refuses_when_there_is_nothing_to_swap(self):
        self.assertFalse(updater.apply(self.folder / 'missing.exe', target=self.folder / 'gone.exe'))
