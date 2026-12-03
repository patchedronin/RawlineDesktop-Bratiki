"""Кэш готовых транспортов: точные входы, архитектура и SHA-256 каждого файла."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil

INPUTS = {
    "csqtt": ("script/build_csqtt.sh", "script/prepare_csqtt.py", "script/prepare_csqtt_compat.py"),
    "mrtt": ("script/build_mrtt.sh", "script/prepare_mrtt.py"),
    "slipstream": ("script/build_slipstream.sh",),
    "aivpn": ("script/build_aivpn.sh", "script/aivpn/patch_aivpn.py", "script/aivpn/rawline.rs"),
}
OUTPUTS = {
    "csqtt": ("csqtt-transport", "CSQTT-LICENSE", "CSQTT-SOURCE", "csqtt-source.tar.gz",
              "csqtt-compat", "CSQTT-Compat-LICENSE", "CSQTT-Compat-SOURCE", "csqtt-compat-source.tar.gz"),
    "mrtt": ("mrtt-transport", "MRTT-LICENSE", "MRTT-SOURCE", "mrtt-source.tar.gz"),
    "slipstream": ("slipstream-client", "Slipstream-LICENSE", "Slipstream-SOURCE", "slipstream-source.tar.gz"),
    "aivpn": ("aivpn-client", "AIVPN-LICENSE", "AIVPN-SOURCE", "aivpn-source.tar.gz"),
}
BINARIES = {"csqtt-transport", "csqtt-compat", "mrtt-transport", "slipstream-client", "aivpn-client"}


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(root, component, arch, runner_os, runner_arch, image):
    if component not in INPUTS:
        raise ValueError("Unknown native component")
    allowed = {"Windows": {"x64", "arm64", "x86"}, "Linux": {"x86_64", "aarch64"},
               "macOS": {"x86_64", "arm64"}}
    if arch not in allowed.get(runner_os, set()):
        raise ValueError("Unsupported native platform or architecture")
    if component == "slipstream" and runner_os == "Windows" and arch == "x86":
        raise ValueError("SlipStream has no Windows x86 build")
    common = ("script/native_artifact_cache.py", ".github/actions/cached-native/action.yml",
              "script/fetch_pinned_source.py", "transport-sources.lock.json")
    paths = set(common + INPUTS[component])
    files = {}
    for name in sorted(paths):
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise RuntimeError("Missing or unsafe native build input: " + name)
        files[name] = file_hash(path)
    value = {"schema": 1, "component": component, "arch": arch, "runnerOS": runner_os,
             "runnerArch": runner_arch, "runnerImage": image, "inputs": files}
    digest = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    value["key"] = f"native-v1-{runner_os}-{arch}-{component}-{digest}"
    return value


def output_names(value):
    return tuple(name + ".exe" if value["runnerOS"] == "Windows" and name in BINARIES else name
                 for name in OUTPUTS[value["component"]])


def checked_files(directory, names, metadata=None):
    result = {}
    for name in names:
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size <= 0:
            raise RuntimeError("Missing or unsafe native artifact: " + name)
        entry = {"size": path.stat().st_size, "sha256": file_hash(path)}
        if metadata is not None and metadata.get(name) != entry:
            raise RuntimeError("Native artifact checksum mismatch: " + name)
        result[name] = entry
    return result


def seal(root, value):
    names = output_names(value)
    source = root / "csqtt-artifact"
    entries = checked_files(source, names)
    cache = root / ".ci-native" / value["component"]
    cache.mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.copy2(source / name, cache / name)
    (cache / "manifest.json").write_text(json.dumps({"build": value, "files": entries}, indent=2) + "\n",
                                        encoding="utf-8")


def restore(root, value):
    cache = root / ".ci-native" / value["component"]
    manifest = json.loads((cache / "manifest.json").read_text(encoding="utf-8"))
    names = output_names(value)
    if manifest.get("build") != value or set(manifest.get("files", {})) != set(names):
        raise RuntimeError("Cached transport belongs to different build inputs")
    checked_files(cache, names, manifest["files"])
    target = root / "csqtt-artifact"
    target.mkdir(exist_ok=True)
    for name in names:
        shutil.copy2(cache / name, target / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("identity", "seal", "restore"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    value = identity(root, os.environ["NATIVE_COMPONENT"], os.environ["NATIVE_ARCH"],
                     os.environ["RUNNER_OS"], os.environ["RUNNER_ARCH"],
                     os.environ.get("ImageOS", "") + ":" + os.environ.get("ImageVersion", ""))
    if args.command == "identity":
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("key=" + value["key"] + "\n")
        print("Exact native cache: " + value["key"])
    elif args.command == "seal":
        seal(root, value)
        print("Saved complete " + value["component"] + " outputs before the next build stage")
    else:
        restore(root, value)
        print("Reused verified " + value["component"] + "; compiler skipped")


if __name__ == "__main__":
    main()
