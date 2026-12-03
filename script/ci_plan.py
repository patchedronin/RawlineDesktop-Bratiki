"""Проверить параметры до компиляции и выбрать полный или Windows x64 прогон."""
import json
import os
import re

GO = [
    {"cross_os": target, "cross_arch": arch, "go_version": "1.27.2", "runner": runner}
    for target, arch, runner in (
        ("windows", "amd64", "ubuntu-22.04"), ("windows", "arm64", "ubuntu-22.04"),
        ("linux", "amd64", "ubuntu-22.04"), ("linux", "arm64", "ubuntu-22.04"),
        ("darwin", "amd64", "macos-15-intel"), ("darwin", "arm64", "macos-15-intel"),
        ("darwinlegacy", "amd64", "macos-15-intel"),
        ("windowslegacy", "amd64", "macos-15-intel"), ("windowslegacy", "386", "macos-15-intel"),
    )
]
CPP = [
    {"platform": runner, "qt_version": qt, "target": arch, "dest_suffix": dest,
     "common": common, "launcher": launcher}
    for runner, qt, arch, dest, common, launcher in (
        ("windows-latest", "6.12.0", "x64", "windows-amd64", "windows-amd64", "sccache"),
        ("windows-11-arm", "6.12.0", "arm64", "windows-arm64", "windows-arm64", ""),
        ("ubuntu-22.04", "6.12.0", "x86_64", "linux-amd64", "linux-amd64", "ccache"),
        ("ubuntu-22.04", "6.2.0", "x86_64", "linux-amd64-system-qt", "linux-amd64", "ccache"),
        ("ubuntu-24.04-arm", "6.12.0", "aarch64", "linux-arm64", "linux-arm64", "ccache"),
        ("ubuntu-22.04-arm", "6.2.0", "aarch64", "linux-arm64-system-qt", "linux-arm64", "ccache"),
        ("macos-15-intel", "6.12.0", "x86_64", "darwin-amd64", "darwin-amd64", "ccache"),
        ("macos-15-intel", "6.12.0", "arm64", "darwin-arm64", "darwin-arm64", "ccache"),
        ("macos-15-intel", "6.4.3", "x86_64", "darwinlegacy-amd64", "darwinlegacy-amd64", "ccache"),
        ("windows-latest", "6.2.13", "x64", "windowslegacy-amd64", "windowslegacy-amd64", "sccache"),
        ("windows-2022", "6.2.13", "x86", "windowslegacy-386", "windowslegacy-386", "sccache"),
    )
]
PACK = [
    {"target": "windows", "runner": "windows-latest", "artifacts": "windows*"},
    {"target": "linux-amd64", "runner": "ubuntu-latest", "artifacts": "linux-amd64*", "tools": "rpm"},
    {"target": "linux-arm64", "runner": "ubuntu-latest", "artifacts": "linux-arm64*", "tools": "rpm"},
    {"target": "macos", "runner": "ubuntu-latest", "artifacts": "darwin*"},
    {"target": "debug", "runner": "ubuntu-latest", "artifacts": "*"},
]


def plan(scope, version, publish="", common="", cpp="", pack="", desktop=""):
    if scope not in ("full", "windows-amd64"):
        raise ValueError("Select full or windows-amd64")
    if not re.fullmatch(r"\d+(?:\.\d+){1,3}(?:-(?:alpha|beta|rc)\.\d+)?", version):
        raise ValueError("Invalid build version")
    if publish not in ("", "r", "p"):
        raise ValueError("Publish must be empty, r, or p")
    for value in (common, cpp, pack, desktop):
        if value and not re.fullmatch(r"[0-9]+", value):
            raise ValueError("Artifact run IDs must be numeric")
    if scope != "full" and (publish or common or cpp or pack or desktop):
        raise ValueError("Publication and cross-run recovery require build_scope=full")
    if desktop and (common or cpp or pack):
        raise ValueError("desktop_run_id is independent; leave other resume IDs empty")
    if cpp and pack:
        raise ValueError("Select either cpp_run_id or pack_run_id")
    if (cpp or pack) and not common:
        raise ValueError("Legacy cpp/pack recovery requires its verified common_run_id")
    if scope == "windows-amd64":
        go = GO[:1]
        cpp_matrix = CPP[:1]
        packages = [{"target": "windows-amd64", "runner": "windows-latest", "artifacts": "windows-amd64"}]
        tests = ["windows-latest"]
    else:
        go = GO
        cpp_matrix = [row for row in CPP if row["dest_suffix"] == "darwin-arm64"] if cpp else CPP
        packages = PACK[3:] if pack else PACK
        tests = ["ubuntu-latest", "windows-latest", "macos-15-intel"]
    return {"scope": scope, "go_matrix": {"include": go}, "cpp_matrix": {"include": cpp_matrix},
            "pack_matrix": {"include": packages}, "test_oses": tests}


def main():
    result = plan(os.environ.get("CI_BUILD_SCOPE", "windows-amd64"), os.environ["CI_VERSION"],
                  os.environ.get("CI_PUBLISH", ""), os.environ.get("CI_COMMON_RUN", ""),
                  os.environ.get("CI_CPP_RUN", ""), os.environ.get("CI_PACK_RUN", ""),
                  os.environ.get("CI_DESKTOP_RUN", ""))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for key, value in result.items():
            output.write(key + "=" + (value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))) + "\n")
    print(f"Build plan: {result['scope']}; {len(result['go_matrix']['include'])} Go, "
          f"{len(result['cpp_matrix']['include'])} GUI, {len(result['pack_matrix']['include'])} packaging jobs")


if __name__ == "__main__":
    main()
