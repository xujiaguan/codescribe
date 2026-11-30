# Compatible with Python 2.7 and runnable without CODESYS.
from __future__ import print_function

import os
import shutil
import sys
import tempfile
import threading
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
sys.modules.setdefault("scriptengine", types.ModuleType("scriptengine"))

import import_export

try:
    from System.IO import FileAccess, FileMode, FileShare, FileStream
except ImportError:
    FileStream = None


XML = (
    u'<ExportFile>\n  <Single Name="Timestamp" Type="long">123456789</Single>\n'
    u'  <Single Name="Id" Type="long">42</Single>\n'
    u'  <Single Name="Text" Type="string">\u4e2d\u6587</Single>\n</ExportFile>\n'
)
XML = XML.encode("utf-8")


class NativeObject:
    def __init__(self):
        self.exports = []
        self.textual_declaration = types.ModuleType("test_declaration")
        self.textual_declaration.text = u"VAR_GLOBAL\n    Counter : INT;\nEND_VAR\n"

    def get_name(self):
        return "Constants"

    def export_native(self, path, recursive=False):
        self.exports.append((path, recursive))
        with open(path, "wb") as f:
            f.write(XML)


def open_for_update(path, mode):
    if sys.version_info[0] >= 3:
        return open(path, mode, encoding="utf-8", newline="")
    return open(path, mode)


class NativeExportTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="codescribe-native-test-")
        self.path = os.path.join(self.folder, "Constants.gvl.xml")
        self.obj = NativeObject()
        self.original_time = import_export.time
        self.original_to_unicode = import_export.to_unicode
        if sys.version_info[0] >= 3:
            import_export.to_unicode = lambda value: value
        self.delays = []
        import_export.time = types.ModuleType("test_time")
        import_export.time.sleep = self.delays.append

    def tearDown(self):
        import_export.time = self.original_time
        import_export.to_unicode = self.original_to_unicode
        if "open" in import_export.__dict__:
            del import_export.open
        shutil.rmtree(self.folder)

    def fail_opens(self, error, failures):
        self.open_calls = []

        def try_open(path, mode):
            self.open_calls.append((path, mode))
            if len(self.open_calls) <= failures:
                raise error
            return open_for_update(path, mode)

        import_export.open = try_open

    def test_transient_ironpython_lock(self):
        self.fail_opens(IOError(32, "sharing violation"), 2)
        import_export.write_native(self.obj, self.path, recursive=True)
        self.assertEqual(self.delays, [0.1, 0.2])
        self.assertEqual(self.obj.exports, [(self.path, True)])
        with open(self.path, "rb") as f:
            self.assertEqual(f.read().replace(b"\r\n", b"\n"), XML.replace(b">123456789</Single>", b">0</Single>"))

    def test_cpython_windows_error(self):
        error = IOError(13, "sharing violation")
        error.winerror = 32
        self.fail_opens(error, 1)
        import_export.write_native(self.obj, self.path)
        self.assertEqual(self.delays, [0.1])

    def test_persistent_lock_is_bounded_and_preserves_xml(self):
        self.fail_opens(IOError(32, "sharing violation"), 100)
        import_export.write_native(self.obj, self.path)
        self.assertEqual(len(self.open_calls), 6)
        self.assertAlmostEqual(sum(self.delays), 3.1)
        self.assertEqual(len(self.obj.exports), 1)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), XML)

    def test_persistent_lock_still_exports_gvl_declaration(self):
        self.fail_opens(IOError(32, "sharing violation"), 100)
        import_export.export_gvl(self.obj, None, self.folder, None)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), XML)
        with open(os.path.join(self.folder, "Constants.gvl.st"), "rb") as f:
            self.assertEqual(f.read(), self.obj.textual_declaration.text.encode("utf-8"))

    def test_native_export_errors_are_not_suppressed(self):
        def fail_export(path, recursive=False):
            raise IOError(32, "native export itself failed")

        self.obj.export_native = fail_export
        with self.assertRaises(IOError):
            import_export.write_native(self.obj, self.path)
        self.assertEqual(self.delays, [])
        self.assertFalse(os.path.exists(self.path))

    def test_unrelated_errors_are_not_retried(self):
        for code in (2, 13):
            self.fail_opens(IOError(code, "not a sharing violation"), 100)
            with self.assertRaises(IOError):
                import_export.write_native(self.obj, self.path)
            self.assertEqual(len(self.open_calls), 1)
            self.assertEqual(self.delays, [])

    @unittest.skipIf(FileStream is None, "Requires IronPython and .NET")
    def test_actual_persistent_windows_lock_still_exports_gvl(self):
        original_export = self.obj.export_native
        streams = []

        def export_with_lock(path, recursive=False):
            original_export(path, recursive)
            streams.append(FileStream(path, FileMode.Open, FileAccess.ReadWrite, getattr(FileShare, "None")))

        self.obj.export_native = export_with_lock
        try:
            import_export.export_gvl(self.obj, None, self.folder, None)
            with open(os.path.join(self.folder, "Constants.gvl.st"), "rb") as f:
                self.assertEqual(f.read(), self.obj.textual_declaration.text.encode("utf-8"))
        finally:
            for stream in streams:
                stream.Dispose()
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), XML)

    @unittest.skipIf(FileStream is None, "Requires IronPython and .NET")
    def test_actual_windows_lock_released_after_export(self):
        import_export.time = self.original_time
        original_export = self.obj.export_native
        resources = []
        observed_errors = []

        def export_with_lock(path, recursive=False):
            original_export(path, recursive)
            stream = FileStream(path, FileMode.Open, FileAccess.ReadWrite, getattr(FileShare, "None"))
            timer = threading.Timer(0.25, stream.Dispose)
            resources.append((stream, timer))
            timer.start()

        def observe_open(path, mode):
            try:
                return open(path, mode)
            except IOError as e:
                observed_errors.append(e.errno)
                raise

        self.obj.export_native = export_with_lock
        import_export.open = observe_open
        try:
            import_export.write_native(self.obj, self.path)
            self.assertTrue(observed_errors)
            self.assertEqual(observed_errors[0], 32)
            with open(self.path, "rb") as f:
                self.assertEqual(f.read().replace(b"\r\n", b"\n"), XML.replace(b">123456789</Single>", b">0</Single>"))
        finally:
            for stream, timer in resources:
                timer.cancel()
                timer.join()
                stream.Dispose()


if __name__ == "__main__":
    unittest.main()
