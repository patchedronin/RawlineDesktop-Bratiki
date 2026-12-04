from pathlib import Path
import json
import tempfile
import unittest

from native_artifact_cache import INPUTS, file_hash, identity, output_names, restore, seal, windows_toolchain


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
        (self.root / "transport-sources.lock.json").write_text(json.dumps({
            "https://github.com/ttrroyy/MRTT.git": {"revision": "pinned", "sha256": "digest"},
            "unrelated": {"revision": "other"},
        }))
        self.compiler = {"VisualStudioVersion": "18.0", "VCToolsVersion": "14.52.37025",
                         "WindowsSDKVersion": "10.0.26100.0"}

    def value(self, component="csqtt", arch="x64", os="Windows", image="windows-2025:1"):
        return identity(self.root, component, arch, os, "X64", image, self.compiler)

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

    def test_windows_image_rollout_keeps_cache_but_compiler_sdk_and_arch_changes_do_not(self):
        before = self.value()["key"]
        self.assertEqual(before, self.value(image="windows-2025:2")["key"])
        self.compiler["VCToolsVersion"] = "14.53"
        compiler_changed = self.value()["key"]
        self.compiler["WindowsSDKVersion"] = "10.0.30000.0"
        keys = {before, compiler_changed, self.value()["key"], self.value(arch="arm64")["key"]}
        self.assertEqual(len(keys), 4)
        self.assertNotEqual(self.value(os="Linux", arch="x86_64")["key"],
                            self.value(os="Linux", arch="x86_64", image="linux:2")["key"])

    def test_other_repository_lock_update_does_not_rebuild_unchanged_transport(self):
        before = self.value()["key"]
        path = self.root / "transport-sources.lock.json"
        lock = json.loads(path.read_text())
        lock["unrelated"]["revision"] = "new revision"
        path.write_text(json.dumps(lock))
        self.assertEqual(before, self.value()["key"])
        lock["https://github.com/ttrroyy/MRTT.git"]["revision"] = "new MRTT"
        path.write_text(json.dumps(lock))
        self.assertNotEqual(before, self.value()["key"])

    def test_cache_wrapper_change_does_not_recompile_transports(self):
        before = self.value()["key"]
        (self.root / "script/native_artifact_cache.py").write_text("new diagnostics")
        (self.root / ".github/actions/cached-native/action.yml").write_text("new component")
        self.assertEqual(before, self.value()["key"])

    def test_new_mrtt_and_mdtt_complete_set_survives_failure_and_detects_patch_change(self):
        value = self.value(component="mrtt_v11")
        self.stage(value)
        seal(self.root, value)
        for name in output_names(value):
            (self.root / "csqtt-artifact" / name).unlink()
        restore(self.root, value)
        for name in ("mrtt-v11-transport.exe", "mdtt-client.exe", "MDTT-LICENSE", "mrtt-v11-source.tar.gz"):
            self.assertTrue((self.root / "csqtt-artifact" / name).is_file())
        (self.root / "script/prepare_mrtt_v11.py").write_text("changed patch")
        self.assertNotEqual(value["key"], self.value(component="mrtt_v11")["key"])

    def test_missing_compiler_environment_is_rejected(self):
        with self.assertRaises(RuntimeError):
            windows_toolchain({})
        with self.assertRaises(RuntimeError):
            identity(self.root, "csqtt", "x64", "Windows", "X64", "image")
        with self.assertRaises(ValueError):
            self.value(component="mrtt_v11", arch="arm64")

    def legacy(self, value, image):
        paths = (*INPUTS[value["component"]], "script/native_artifact_cache.py",
                 ".github/actions/cached-native/action.yml", "script/fetch_pinned_source.py",
                 "transport-sources.lock.json")
        previous = {name: value[name] for name in ("component", "arch", "runnerOS", "runnerArch")}
        previous.update(schema=1, runnerImage=image, inputs={name: file_hash(self.root / name) for name in paths})
        manifest_path = self.root / ".ci-native" / value["component"] / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["build"] = previous
        manifest_path.write_text(json.dumps(manifest))

    def test_legacy_cache_migration_checks_sources_environment_and_checksums(self):
        value = self.value()
        self.stage(value)
        seal(self.root, value)
        self.legacy(value, "win25:20261123.321.1")
        restore(self.root, value, "win25:20261129.326.1")
        (self.root / "script/prepare_csqtt.py").write_text("new patch")
        with self.assertRaises(RuntimeError):
            restore(self.root, self.value(), "win25:20261129.326.1")

    def test_legacy_cache_unknown_image_and_changed_sdk_are_rejected(self):
        value = self.value()
        self.stage(value)
        seal(self.root, value)
        self.legacy(value, "unknown:3")
        with self.assertRaises(RuntimeError):
            restore(self.root, value, "win25:20261129.326.1")
        self.legacy(value, "win25:20261123.321.1")
        self.compiler["WindowsSDKVersion"] = "10.0.30000.0"
        with self.assertRaises(RuntimeError):
            restore(self.root, self.value(), "win25:20261129.326.1")

    def test_legacy_slipstream_requires_exact_image_due_to_vcpkg(self):
        value = self.value(component="slipstream")
        self.stage(value)
        seal(self.root, value)
        self.legacy(value, "win25:20261123.321.1")
        with self.assertRaises(RuntimeError):
            restore(self.root, value, "win25:20261129.326.1")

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
