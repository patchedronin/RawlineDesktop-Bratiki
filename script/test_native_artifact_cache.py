from pathlib import Path
import tempfile
import unittest

from native_artifact_cache import INPUTS, identity, output_names, restore, seal


class NativeCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        paths = {"script/native_artifact_cache.py", ".github/actions/cached-native/action.yml",
                 "script/fetch_pinned_source.py", "transport-sources.lock.json"}
        for items in INPUTS.values():
            paths.update(items)
        for name in paths:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(name)

    def value(self, component="csqtt", arch="x64", os="Windows", image="windows-2025:1"):
        return identity(self.root, component, arch, os, "X64", image)

    def stage(self, value):
        folder = self.root / "csqtt-artifact"
        folder.mkdir(exist_ok=True)
        for name in output_names(value):
            (folder / name).write_bytes(("test content " + name).encode())

    def test_completed_outputs_survive_later_job_failure(self):
        value = self.value()
        self.stage(value)
        seal(self.root, value)
        for name in output_names(value):
            (self.root / "csqtt-artifact" / name).unlink()
        restore(self.root, value)
        self.assertTrue((self.root / "csqtt-artifact/csqtt-transport.exe").is_file())

    def test_cache_key_tracks_compiler_image_arch_and_component(self):
        keys = {self.value()["key"], self.value(image="windows-2025:2")["key"],
                self.value(arch="arm64")["key"], self.value(component="mrtt")["key"]}
        self.assertEqual(len(keys), 4)

    def test_gui_change_keeps_native_key_but_patched_transport_invalidates_it(self):
        before = self.value()["key"]
        (self.root / "gui.cpp").write_text("GUI fix")
        self.assertEqual(before, self.value()["key"])
        (self.root / "script/prepare_csqtt.py").write_text("changed transport patch")
        self.assertNotEqual(before, self.value()["key"])

    def test_other_transport_changes_do_not_invalidate_csqtt(self):
        before = self.value()["key"]
        (self.root / "script/build_aivpn.sh").write_text("changed")
        self.assertEqual(before, self.value()["key"])

    def test_partial_corrupt_and_wrong_arch_caches_are_rejected_before_copy(self):
        value = self.value()
        self.stage(value)
        seal(self.root, value)
        for name in output_names(value):
            (self.root / "csqtt-artifact" / name).unlink()
        with self.assertRaises(RuntimeError):
            restore(self.root, self.value(arch="arm64"))
        cache = self.root / ".ci-native/csqtt/csqtt-transport.exe"
        cache.write_bytes(b"corrupt")
        with self.assertRaises(RuntimeError):
            restore(self.root, value)
        self.assertEqual(list((self.root / "csqtt-artifact").iterdir()), [])
        cache.unlink()
        with self.assertRaises(RuntimeError):
            restore(self.root, value)

    def test_incomplete_build_cannot_be_saved(self):
        value = self.value()
        self.stage(value)
        (self.root / "csqtt-artifact/CSQTT-LICENSE").unlink()
        with self.assertRaises(RuntimeError):
            seal(self.root, value)

    def test_unknown_platform_and_missing_inputs_fail(self):
        with self.assertRaises(ValueError):
            self.value(arch="other")
        (self.root / "script/prepare_csqtt.py").unlink()
        with self.assertRaises(RuntimeError):
            self.value()


if __name__ == "__main__":
    unittest.main()
