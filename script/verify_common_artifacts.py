"""Allow GUI rebuilds to reuse tested, unchanged Go artifacts from this repository."""
import json
import io
import os
import re
import subprocess
import time
import urllib.request
import zipfile
from pathlib import Path

from desktop_build_receipt import validate as validate_desktop_receipt


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def job_section(workflow, name):
    match = re.search(rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", workflow)
    if not match:
        raise RuntimeError("Missing workflow job: " + name)
    # Display names and resume conditions do not alter commands or build inputs.
    return "\n".join(line for line in match[1].splitlines() if not line.startswith(("    if: ", "    name: ")))


CPP_REUSE_SUFFIXES = ("windows-amd64", "windows-arm64", "windowslegacy-amd64", "windowslegacy-386",
                      "linux-amd64", "linux-amd64-system-qt", "linux-arm64", "linux-arm64-system-qt",
                      "darwin-amd64", "darwinlegacy-amd64")
CI_ONLY_FILES = {".github/workflows/build.yml", ".github/workflows/publish-verified.yml",
                 "script/verify_common_artifacts.py", "script/test_verify_common_artifacts.py", "script/release_notes.py"}
DESKTOP_SUFFIXES = (*CPP_REUSE_SUFFIXES, "darwin-arm64")
PACKAGING_ONLY_FILES = CI_ONLY_FILES | {
    "script/pack_release.sh", "script/desktop_build_receipt.py", "script/pack_debian.sh",
    "script/pack_rpm.sh", "script/prepare_arch_release.py",
    "script/test_arch_package.sh", "script/test_windows_upgrade.ps1", "script/test_windows_installer.ps1",
    "script/windows_installer.iss", "script/test_ci_plan.py", "script/test_build_workflow.py",
    "docs/BUILD_PIPELINE.md", "docs/architecture/adr-0001-resumable-ci.md", "README.md",
}


def verify_desktop_artifacts(sha, jobs, artifacts, changed, version, receipts):
    if set(changed) - PACKAGING_ONLY_FILES:
        raise RuntimeError("Desktop build inputs changed; rebuild before packaging")
    reused_common = any(j["name"] == "verify-common" and j["conclusion"] == "success" for j in jobs)
    if not reused_common:
        for prefix, count in (("build-go (", 9), (("test-qwdtt (", "qWDTT and CSQTT tests ("), 3), ("lint", 1)):
            matched = [j for j in jobs if j["name"].startswith(prefix)]
            if len(matched) != count or any(j["conclusion"] != "success" for j in matched):
                raise RuntimeError("Source must be a tested full desktop build: " + str(prefix))
    expected = {"Rawline-" + sha + "-" + suffix for suffix in DESKTOP_SUFFIXES}
    binaries = [a for a in artifacts if a["name"].startswith("Rawline-" + sha + "-")
                and "-Common-" not in a["name"]]
    if len(binaries) != len(expected) or {a["name"] for a in binaries} != expected:
        raise RuntimeError("All 11 desktop build artifacts are required")
    if any(a.get("expired") or a.get("size_in_bytes", 0) <= 0 for a in binaries):
        raise RuntimeError("A desktop build artifact expired or is empty")
    for suffix in DESKTOP_SUFFIXES:
        matched = [j for j in jobs if j["name"].startswith("build-cpp (")
                   and j["name"].split(", ")[3:4] == [suffix]]
        if len(matched) != 1 or matched[0]["conclusion"] != "success":
            raise RuntimeError("Desktop build did not complete successfully: " + suffix)
        if suffix not in receipts:
            raise RuntimeError("Build has no recovery receipt; use a build from the updated workflow")
        validate_desktop_receipt(receipts[suffix], sha, version, suffix)


def read_desktop_receipts(sha, artifacts):
    class WithoutCrossOriginCredentials(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, request, fp, code, msg, headers, newurl):
            redirected = super().redirect_request(request, fp, code, msg, headers, newurl)
            if not newurl.startswith("https://api.github.com/"):
                redirected.remove_header("Authorization")
            return redirected
    opener = urllib.request.build_opener(WithoutCrossOriginCredentials())
    result = {}
    for suffix in DESKTOP_SUFFIXES:
        name = "Desktop-receipt-" + sha + "-" + suffix
        matches = [a for a in artifacts if a["name"] == name and not a["expired"]]
        if len(matches) != 1 or not 0 < matches[0]["size_in_bytes"] < 65536:
            raise RuntimeError("Build receipt unavailable: " + suffix)
        request = urllib.request.Request(matches[0]["archive_download_url"], headers={
            "Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json"})
        with opener.open(request, timeout=30) as response:
            data = response.read(65537)
        if len(data) > 65536:
            raise RuntimeError("Oversized build receipt")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.namelist() != ["desktop-build-receipt.json"] or archive.infolist()[0].file_size > 8192:
                raise RuntimeError("Unexpected build receipt files")
            result[suffix] = json.loads(archive.read("desktop-build-receipt.json"))
    return result


def verify_cpp_artifacts(sha, jobs, artifacts, changed, suffixes=CPP_REUSE_SUFFIXES):
    if set(changed) - CI_ONLY_FILES:
        raise RuntimeError("Application sources changed; rebuild desktop artifacts")
    if not any(job["name"] == "verify-common" and job["conclusion"] == "success" for job in jobs):
        raise RuntimeError("The source GUI build must have verified its common artifacts")
    expected = {"Rawline-" + sha + "-" + suffix for suffix in suffixes}
    if {artifact["name"] for artifact in artifacts if artifact["name"].startswith("Rawline-" + sha + "-")} != expected:
        raise RuntimeError("Source desktop artifact set does not match the requested builds")
    for suffix in suffixes:
        matching = [job for job in jobs if job["name"].startswith("build-cpp (") and job["name"].split(", ")[3:4] == [suffix]]
        if len(matching) != 1 or matching[0]["conclusion"] != "success":
            raise RuntimeError("Desktop build did not pass: " + suffix)
        matching = [artifact for artifact in artifacts if artifact["name"] == "Rawline-" + sha + "-" + suffix]
        if len(matching) != 1 or matching[0]["expired"] or matching[0]["size_in_bytes"] <= 0:
            raise RuntimeError("Desktop artifact unavailable: " + suffix)


def verify_pack_artifacts(sha, jobs, artifacts, changed):
    verify_cpp_artifacts(sha, jobs, artifacts, changed, ("darwin-arm64",))
    targets = ("windows", "linux-amd64", "linux-arm64")
    expected = {"Pack-" + sha + "-" + target for target in targets}
    packages = [artifact for artifact in artifacts if artifact["name"].startswith("Pack-" + sha + "-")]
    if len(packages) != len(expected) or {artifact["name"] for artifact in packages} != expected or any(artifact["expired"] or artifact["size_in_bytes"] <= 0 for artifact in packages):
        raise RuntimeError("The three successful Windows/Linux packages must be available")
    for target in targets:
        matching = [job for job in jobs if job["name"] == "Pack " + target]
        if len(matching) != 1 or matching[0]["conclusion"] != "success":
            raise RuntimeError("Package did not pass: " + target)


def verify_release_artifacts(sha, jobs, artifacts, changed):
    if set(changed) - CI_ONLY_FILES:
        raise RuntimeError("Application sources differ from the tested release packages")
    required = {"Pack windows", "Pack linux-amd64", "Pack linux-arm64", "Pack macos", "Pack debug",
                "Verify portable Windows upgrade", "Pack and verify Arch Linux x86_64"}
    pack_resume = any(job["name"] == "verify-pack" and job["conclusion"] == "success" for job in jobs)
    if pack_resume:
        required -= {"Pack windows", "Pack linux-amd64", "Pack linux-arm64"}
    for name in required:
        matching = [job for job in jobs if job["name"] == name]
        if len(matching) != 1 or matching[0]["conclusion"] != "success":
            raise RuntimeError("Release check did not pass: " + name)
    cpp = [job for job in jobs if job["name"].startswith("build-cpp (")]
    desktop_resume = any(job["name"] == "verify-desktop" and job["conclusion"] == "success" for job in jobs)
    cpp_executed = [job for job in cpp if job["conclusion"] != "skipped"]
    if (not cpp_executed and not pack_resume and not desktop_resume) or any(job["conclusion"] != "success" for job in cpp_executed):
        raise RuntimeError("Desktop build did not pass")
    for job in jobs:
        if job["name"] == "Verify Windows interface tour" and job["conclusion"] not in ("success", "skipped"):
            raise RuntimeError("Windows interface verification failed")
    if any(job["conclusion"] not in ("success", "skipped") and job["name"] != "Publish Release" for job in jobs):
        raise RuntimeError("A prerequisite failed")
    deployment = [artifact for artifact in artifacts if artifact["name"] == "Deployment-" + sha]
    if len(deployment) != 1 or deployment[0]["expired"] or deployment[0]["size_in_bytes"] <= 0:
        raise RuntimeError("Verified deployment artifact is unavailable")


def main():
    cpp_mode = bool(os.environ.get("CPP_RUN_ID"))
    release_mode = bool(os.environ.get("RELEASE_RUN_ID"))
    pack_mode = bool(os.environ.get("PACK_RUN_ID"))
    desktop_mode = bool(os.environ.get("DESKTOP_RUN_ID"))
    run_id = os.environ["DESKTOP_RUN_ID"] if desktop_mode else (os.environ["RELEASE_RUN_ID"] if release_mode else (os.environ["PACK_RUN_ID"] if pack_mode else (os.environ["CPP_RUN_ID"] if cpp_mode else os.environ["COMMON_RUN_ID"])))
    if not run_id.isdigit():
        raise RuntimeError("Common artifact run ID must be numeric")
    repo = os.environ["GITHUB_REPOSITORY"]

    def api(path):
        request = urllib.request.Request(
            "https://api.github.com/repos/" + repo + path,
            headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                     "Accept": "application/vnd.github+json", "User-Agent": "Rawline-build-validation"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    run = api("/actions/runs/" + run_id)
    if run.get("event") != "workflow_dispatch" or run.get("head_repository", {}).get("full_name") != repo:
        raise RuntimeError("Artifacts must come from a release build dispatched in this repository")
    if release_mode:
        for _ in range(12):
            if run["status"] == "completed":
                break
            time.sleep(5)
            run = api("/actions/runs/" + run_id)
    if run["path"] != ".github/workflows/build.yml" or run["status"] != "completed":
        raise RuntimeError("Select a completed Rawline release build")
    jobs = api("/actions/runs/" + run_id + "/jobs?per_page=100")["jobs"]
    if cpp_mode or release_mode or pack_mode or desktop_mode:
        sha = run["head_sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise RuntimeError("Invalid source commit")
        subprocess.run(["git", "fetch", "origin", sha, "--depth=1"], check=True)
        changed = git("diff", "--name-only", sha, "HEAD").splitlines()
        artifacts = api("/actions/runs/" + run_id + "/artifacts?per_page=100")["artifacts"]
        if desktop_mode:
            receipts = read_desktop_receipts(sha, artifacts)
            verify_desktop_artifacts(sha, jobs, artifacts, changed, os.environ["BUILD_VERSION"], receipts)
        elif release_mode:
            verify_release_artifacts(sha, jobs, artifacts, changed)
        elif pack_mode:
            verify_pack_artifacts(sha, jobs, artifacts, changed)
        else:
            verify_cpp_artifacts(sha, jobs, artifacts, changed)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            key = "desktop_sha=" if desktop_mode else ("release_sha=" if release_mode else ("pack_sha=" if pack_mode else "cpp_sha="))
            output.write(key + sha + "\n")
        print("Verified all 11 desktop builds; no compilers will run" if desktop_mode else ("Verified release packages" if release_mode else ("Verified successful packages and macOS ARM binary; repacking macOS/debug only" if pack_mode else "Verified 10 unchanged desktop artifacts; rebuilding macOS ARM64 only")))
        return
    for prefix, count in (("build-go (", 9), (("test-qwdtt (", "qWDTT and CSQTT tests ("), 3), ("build-android", 1)):
        required = [job for job in jobs if job["name"].startswith(prefix)]
        if len(required) != count or any(job["conclusion"] != "success" for job in required):
            raise RuntimeError("Required source build checks did not pass: " + str(prefix))
    sha = run["head_sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("Invalid source commit")
    subprocess.run(["git", "fetch", "origin", sha, "--depth=1"], check=True)
    changed = git("diff", "--name-only", sha, "HEAD").splitlines()
    protected = ("core/", "qwdtt/", "sstp/", "freeturn/", "updater/", "3rdparty/", "script/openflux/", "script/openfluxkey/", "script/olcrtc/", "script/dnstun/", "script/masterdns/", "script/s3bypass/")
    exact = {"script/build_go.sh", "script/build_freeturn.sh", "script/build_openflux.sh", "script/build_olcrtc.sh", "script/build_dnstunnels.sh", "script/build_wdttplus.sh", "script/tune_wdttplus_netstack.py", "script/fetch_pinned_source.py", "transport-sources.lock.json", ".gitmodules", ".gitattributes", ".github/workflows/qwdtt-tests.yml"}
    if any(path.startswith(protected) or path in exact for path in changed):
        raise RuntimeError("Go sources or build inputs changed; rebuild them first")
    if "version.json" in changed:
        # The application version is a Qt build input; Go binaries contain their dependency versions only.
        previous = json.loads(git("show", sha + ":version.json"))
        current = json.loads(Path("version.json").read_text(encoding="utf-8"))
        for metadata in (previous, current):
            version = metadata.pop("version", None)
            if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+){1,3}(?:-(?:alpha|beta|rc)\.\d+)?", version):
                raise RuntimeError("Invalid application version")
        if previous != current:
            raise RuntimeError("Upstream version metadata changed; rebuild first")
    old = git("show", sha + ":.github/workflows/build.yml")
    new = Path(".github/workflows/build.yml").read_text(encoding="utf-8")
    for name in ("test-qwdtt", "build-go", "build-android"):
        if job_section(old, name) != job_section(new, name):
            raise RuntimeError("Go build/test workflow changed: " + name)
    artifacts = api("/actions/runs/" + run_id + "/artifacts?per_page=100")["artifacts"]
    common = [artifact for artifact in artifacts if artifact["name"].startswith("Rawline-" + sha + "-Common-")]
    if len(common) != 9 or any(artifact["expired"] or artifact["size_in_bytes"] <= 0 for artifact in common):
        raise RuntimeError("Complete Go artifact set is not available")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write("common_sha=" + sha + "\n")
    print("Verified 9 Go artifacts and 13 prerequisite checks at " + sha)


if __name__ == "__main__":
    main()
