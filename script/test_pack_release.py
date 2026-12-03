from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class PackReleaseArtifactLayoutTests(unittest.TestCase):
    def setUp(self):
        self.bash = shutil.which('bash')
        if not self.bash:
            self.skipTest('bash is required to exercise the packaging artifact discovery')
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / 'download-artifact').mkdir()

    def discover(self, pattern):
        command = r'''find download-artifact -type f -name artifacts.tgz \
            -not -path '*-Common-*' \
            \( -path "download-artifact/artifacts.tgz" -o -path "*/Rawline-*-''' + pattern + r'''/artifacts.tgz" \) -print'''
        result = subprocess.run([self.bash, '-c', command], cwd=self.root, check=True,
                                capture_output=True, text=True)
        return result.stdout.splitlines()

    def test_single_artifact_downloaded_to_destination_root(self):
        (self.root / 'download-artifact/artifacts.tgz').touch()
        self.assertEqual(self.discover('windows-amd64'), ['download-artifact/artifacts.tgz'])

    def test_multi_artifact_downloaded_to_named_directory(self):
        artifact = self.root / 'download-artifact/Rawline-aabb-windows-amd64'
        artifact.mkdir()
        (artifact / 'artifacts.tgz').touch()
        self.assertEqual(self.discover('windows-amd64'),
                         ['download-artifact/Rawline-aabb-windows-amd64/artifacts.tgz'])

    def test_common_archives_are_excluded(self):
        artifact = self.root / 'download-artifact/Rawline-aabb-Common-windows-amd64'
        artifact.mkdir()
        (artifact / 'artifacts.tgz').touch()
        self.assertEqual(self.discover('windows-amd64'), [])


if __name__ == '__main__':
    unittest.main()
