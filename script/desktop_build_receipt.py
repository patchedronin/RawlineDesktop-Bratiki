"""Связать готовый архив с исходным коммитом, версией и платформой сборки."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def validate(receipt, source_sha, version, target):
    if (receipt.get("schema") != 1 or receipt.get("sourceSha") != source_sha
            or receipt.get("version") != version or receipt.get("target") != target
            or not re.fullmatch(r"[a-f0-9]{64}", receipt.get("archiveSha256", ""))):
        raise RuntimeError("Desktop build receipt does not match source/version/platform: " + target)


def verify_downloads(folder, source_sha, version):
    archives = [p for p in folder.glob("Rawline-*/artifacts.tgz") if "-Common-" not in p.parent.name]
    if not archives:
        raise RuntimeError("No desktop build archives found")
    for archive in archives:
        prefix = "Rawline-" + source_sha + "-"
        if not archive.parent.name.startswith(prefix):
            raise RuntimeError("Unexpected desktop artifact source")
        target = archive.parent.name[len(prefix):]
        receipt = json.loads((archive.parent / "desktop-build-receipt.json").read_text(encoding="utf-8"))
        validate(receipt, source_sha, version, target)
        if sha256(archive) != receipt["archiveSha256"]:
            raise RuntimeError("Desktop archive checksum mismatch: " + target)
    print(f"Verified {len(archives)} complete desktop archives and compiled versions")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("write")
    verify = sub.add_parser("verify-downloads")
    verify.add_argument("folder", type=Path)
    verify.add_argument("--sha", required=True)
    verify.add_argument("--version", required=True)
    args = parser.parse_args()
    if args.command == "verify-downloads":
        verify_downloads(args.folder, args.sha, args.version)
    else:
        value = {"schema": 1, "sourceSha": os.environ["GITHUB_SHA"], "version": os.environ["INPUT_VERSION"],
                 "target": os.environ["DEST_SUFFIX"], "archiveSha256": sha256(Path("artifacts.tgz"))}
        validate(value, value["sourceSha"], value["version"], value["target"])
        Path("desktop-build-receipt.json").write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
