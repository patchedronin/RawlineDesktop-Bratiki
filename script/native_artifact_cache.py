"""Кэш готовых транспортов: точные входы, архитектура и SHA-256 каждого файла."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

INPUTS = {
    "csqtt": ("script/build_csqtt.sh", "script/prepare_csqtt.py", "script/prepare_csqtt_compat.py"),
    "mrtt": ("script/build_mrtt.sh", "script/prepare_mrtt.py"),
    "slipstream": ("script/build_slipstream.sh",),
    "aivpn": ("script/build_aivpn.sh", "script/aivpn/patch_aivpn.py", "script/aivpn/rawline.rs"),
    "mrtt_v11": ("script/build_mrtt_v11.sh", "script/prepare_mrtt_v11.py"),
}
OUTPUTS = {
    "csqtt": ("csqtt-transport", "CSQTT-LICENSE", "CSQTT-SOURCE", "csqtt-source.tar.gz",
              "csqtt-compat", "CSQTT-Compat-LICENSE", "CSQTT-Compat-SOURCE", "csqtt-compat-source.tar.gz"),
    "mrtt": ("mrtt-transport", "MRTT-LICENSE", "MRTT-SOURCE", "mrtt-source.tar.gz"),
    "slipstream": ("slipstream-client", "Slipstream-LICENSE", "Slipstream-SOURCE", "slipstream-source.tar.gz"),
    "aivpn": ("aivpn-client", "AIVPN-LICENSE", "AIVPN-SOURCE", "aivpn-source.tar.gz"),
    "mrtt_v11": ("mrtt-v11-transport", "mdtt-client", "MRTT11-LICENSE", "MDTT-LICENSE",
                 "MRTT11-SOURCE", "mrtt-v11-source.tar.gz"),
}
BINARIES = {"csqtt-transport", "csqtt-compat", "mrtt-transport", "slipstream-client", "aivpn-client",
            "mrtt-v11-transport", "mdtt-client"}
REPOSITORIES = {
    "csqtt": "https://github.com/ttrroyy/MRTT.git",
    "mrtt": "https://github.com/ttrroyy/MRTT.git",
    "mrtt_v11": "https://github.com/ttrroyy/MRTT.git",
    "slipstream": "https://github.com/Mygod/slipstream-rust.git",
    "aivpn": "https://github.com/infosave2007/aivpn.git",
}


def windows_toolchain(environment):
    result = {name: environment.get(name, "").strip().rstrip("\\/")
              for name in ("VisualStudioVersion", "VCToolsVersion", "WindowsSDKVersion")}
    if not all(result.values()):
        raise RuntimeError("MSVC and Windows SDK must be selected before the native cache")
    return result


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(root, component, arch, runner_os, runner_arch, image, toolchain=None):
    if component not in INPUTS:
        raise ValueError("Unknown native component")
    allowed = {"Windows": {"x64", "arm64", "x86"}, "Linux": {"x86_64", "aarch64"},
               "macOS": {"x86_64", "arm64"}}
    if arch not in allowed.get(runner_os, set()):
        raise ValueError("Unsupported native platform or architecture")
    if component == "slipstream" and runner_os == "Windows" and arch == "x86":
        raise ValueError("SlipStream has no Windows x86 build")
    if component == "mrtt_v11" and (runner_os, arch) not in (("Windows", "x64"), ("Linux", "x86_64")):
        raise ValueError("Unsupported MRTT 1.1 desktop target")
    # Cache orchestration is not a compiler input. Change the schema when its
    # compatibility policy changes, rather than invalidating every transport
    # whenever a new cache component or diagnostic step is added.
    common = ("script/fetch_pinned_source.py",)
    paths = set(common + INPUTS[component])
    files = {}
    for name in sorted(paths):
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise RuntimeError("Missing or unsafe native build input: " + name)
        files[name] = file_hash(path)
    lock_path = root / "transport-sources.lock.json"
    if lock_path.is_symlink() or not lock_path.is_file():
        raise RuntimeError("Missing or unsafe source lock")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    compiler = {"go": "1.27.2"} if component == "mrtt_v11" else {"rust": "1.97.1"}
    if runner_os == "Windows":
        if not toolchain or not all(toolchain.get(name) for name in
                                    ("VisualStudioVersion", "VCToolsVersion", "WindowsSDKVersion")):
            raise RuntimeError("Windows native cache requires the selected compiler and SDK")
        compiler.update(toolchain)
    else:
        # Keep conservative image matching until those platforms have a
        # complete compiler/SDK fingerprint too.
        compiler["runnerImage"] = image
    value = {"schema": 2, "component": component, "arch": arch, "runnerOS": runner_os,
             "runnerArch": runner_arch, "toolchain": compiler, "inputs": files,
             "sourceLock": lock.get(REPOSITORIES[component])}
    digest = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    value["key"] = f"native-v2-{runner_os}-{arch}-{component}-{digest}"
    return value


def legacy_matches(root, previous, value, image):
    """Migrate only v1 caches whose source inputs and build environment we know."""
    if previous.get("schema") != 1 or value["component"] == "mrtt_v11":
        return False
    if any(previous.get(name) != value[name] for name in ("component", "arch", "runnerOS", "runnerArch")):
        return False
    old_image = previous.get("runnerImage", "")
    if old_image != image:
        # Both CI logs record the same MSVC/SDK. This narrow migration avoids
        # compiling the already-built Rust clients yet again. SlipStream also
        # depends on the image's vcpkg, so it still requires the exact old image.
        compiler = value["toolchain"]
        known_images = {"20261123.321.1", "20261129.326.1"}
        if (value["runnerOS"] != "Windows" or value["component"] == "slipstream"
                or old_image.rsplit(":", 1)[-1] not in known_images
                or compiler.get("VisualStudioVersion") != "18.0"
                or compiler.get("VCToolsVersion") != "14.52.37025"
                or compiler.get("WindowsSDKVersion") != "10.0.26100.0"):
            return False
    ignored = {"script/native_artifact_cache.py", ".github/actions/cached-native/action.yml"}
    expected = {name: file_hash(root / name) for name in (*INPUTS[value["component"]],
                "script/fetch_pinned_source.py", "transport-sources.lock.json")}
    actual = {name: digest for name, digest in previous.get("inputs", {}).items() if name not in ignored}
    return actual == expected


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


def restore(root, value, image=None):
    cache = root / ".ci-native" / value["component"]
    manifest = json.loads((cache / "manifest.json").read_text(encoding="utf-8"))
    names = output_names(value)
    previous = manifest.get("build", {})
    compatible = previous == value or (image is not None and legacy_matches(root, previous, value, image))
    if not compatible or set(manifest.get("files", {})) != set(names):
        raise RuntimeError("Cached transport belongs to different build inputs")
    checked_files(cache, names, manifest["files"])
    target = root / "csqtt-artifact"
    target.mkdir(exist_ok=True)
    for name in names:
        shutil.copy2(cache / name, target / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("identity", "seal", "restore"))
    parser.add_argument("--optional", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    image = os.environ.get("ImageOS", "") + ":" + os.environ.get("ImageVersion", "")
    toolchain = windows_toolchain(os.environ) if os.environ["RUNNER_OS"] == "Windows" else None
    if toolchain is not None and os.environ["NATIVE_COMPONENT"] == "slipstream":
        # The vcpkg checkout controls the OpenSSL build, independently of MSVC.
        vcpkg = os.environ.get("VCPKG_INSTALLATION_ROOT", "C:/vcpkg")
        toolchain["vcpkg"] = subprocess.check_output(["git", "-C", vcpkg, "rev-parse", "HEAD"], text=True).strip()
        toolchain["cmake"] = subprocess.check_output(["cmake", "--version"], text=True).splitlines()[0]
    value = identity(root, os.environ["NATIVE_COMPONENT"], os.environ["NATIVE_ARCH"],
                     os.environ["RUNNER_OS"], os.environ["RUNNER_ARCH"], image, toolchain)
    if args.command == "identity":
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("key=" + value["key"] + "\n")
        print("Exact native cache: " + value["key"])
    elif args.command == "seal":
        seal(root, value)
        print("Saved complete " + value["component"] + " outputs before the next build stage")
    else:
        try:
            restore(root, value, image)
        except (OSError, ValueError, RuntimeError) as error:
            if not args.optional:
                raise
            print("Cache unavailable or incompatible; build required: " + str(error))
            reused = False
        else:
            print("Reused verified " + value["component"] + "; compiler skipped")
            reused = True
        if args.optional:
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write("reused=" + str(reused).lower() + "\n")


if __name__ == "__main__":
    main()
