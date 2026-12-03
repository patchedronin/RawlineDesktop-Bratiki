import json
from pathlib import Path
import tempfile
import unittest

from desktop_build_receipt import sha256, verify_downloads


class ReceiptTests(unittest.TestCase):
    def test_packaging_rejects_corrupt_archive_and_mismatched_compiled_version(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sha = 'a' * 40
            artifact = root / f'Rawline-{sha}-windows-amd64'
            artifact.mkdir()
            archive = artifact / 'artifacts.tgz'
            archive.write_bytes(b'test archive')
            receipt = {'schema': 1, 'sourceSha': sha, 'target': 'windows-amd64',
                       'version': '1.2.2.3', 'archiveSha256': sha256(archive)}
            (artifact / 'desktop-build-receipt.json').write_text(json.dumps(receipt))
            verify_downloads(root, sha, '1.2.2.3')
            with self.assertRaises(RuntimeError):
                verify_downloads(root, sha, '1.2.2.4')
            archive.write_bytes(b'corrupt')
            with self.assertRaises(RuntimeError):
                verify_downloads(root, sha, '1.2.2.3')

    def test_single_download_artifact_layout_is_supported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sha = 'b' * 40
            archive = root / 'artifacts.tgz'
            archive.write_bytes(b'test archive')
            receipt = {'schema': 1, 'sourceSha': sha, 'target': 'windows-amd64',
                       'version': '1.2.2.3', 'archiveSha256': sha256(archive)}
            (root / 'desktop-build-receipt.json').write_text(json.dumps(receipt))
            verify_downloads(root, sha, '1.2.2.3', ['windows-amd64'])
            with self.assertRaises(RuntimeError):
                verify_downloads(root, sha, '1.2.2.3', ['windows-arm64'])


if __name__ == '__main__':
    unittest.main()
