import csv
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / 'scripts'))
from upgrade_album import inventory, snapshot_album, verify_snapshot, restore_snapshot, upgrade, install_release
from pab import current_id


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.album = self.root / 'Family album'
        self.album.mkdir()
        (self.album / 'empty folder').mkdir()
        Image.new('RGB', (320, 240), 'blue').save(self.album / 'photo.jpg')
        with (self.album / 'album-plan.csv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['order', 'relative_path', 'include', 'caption'])
            writer.writerow([10, 'photo.jpg', 'yes', 'Old format'])
        (self.album / 'old.pdf').write_bytes(b'prior publication')
        (self.album / 'style.toml').write_text('[caption]\nsize=10\n', encoding='utf-8')
        self.backups = self.root / 'backups'
        self.install = self.root / 'PAB'

    def run_launcher(self, *arguments):
        return subprocess.run([sys.executable, str(self.install / 'pab.py'), *arguments],
                              text=True, capture_output=True)

    def test_backup_verify_restore_and_tamper_detection(self):
        original = inventory(self.album)
        result = snapshot_album(self.album, self.backups)
        self.assertEqual(inventory(result / 'album'), original)
        verify_snapshot(result)
        restored = self.root / 'restored copy'
        restore_snapshot(result, restored)
        self.assertEqual(inventory(restored), original)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            restore_snapshot(result, restored)
        (result / 'album' / 'old.pdf').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'verification failed'):
            verify_snapshot(result)
        self.assertEqual(inventory(self.album), original)

    def test_cannot_back_up_or_install_inside_album(self):
        with self.assertRaisesRegex(ValueError, 'non-overlapping'):
            snapshot_album(self.album, self.album / 'backups')
        with self.assertRaisesRegex(ValueError, 'non-overlapping'):
            upgrade(self.album, self.backups, self.album / 'PAB', SOURCE, sys.executable)
        self.assertFalse((self.album / 'PAB').exists())

    def test_symlinks_are_not_followed(self):
        try:
            (self.album / 'external').symlink_to(self.root / 'nonexistent')
        except (OSError, NotImplementedError):
            self.skipTest('Symlinks unavailable')
        backup = snapshot_album(self.album, self.backups)
        self.assertEqual(inventory(backup / 'album'), inventory(self.album))
        self.assertTrue((backup / 'album' / 'external').is_symlink())

    def test_upgrade_build_and_rollback(self):
        original = inventory(self.album)
        first_backup, first = upgrade(self.album, self.backups, self.install, SOURCE, sys.executable)
        self.assertEqual(current_id(self.install), first)
        self.assertEqual(inventory(first_backup / 'album'), original)
        second_backup, second = upgrade(self.album, self.backups, self.install, SOURCE, sys.executable)
        self.assertNotEqual(first, second)
        self.assertEqual(current_id(self.install), second)
        self.assertEqual(inventory(self.album), original)
        self.assertEqual(inventory(second_backup / 'album'), original)
        self.assertTrue((self.install / 'versions' / first / 'ready.json').is_file())
        version = self.run_launcher('version')
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertIn(second, version.stdout)
        output = self.root / 'new.pdf'
        result = self.run_launcher('build', '--root', str(self.album), '--plan', 'album-plan.csv',
                                   '--style', 'style.toml', '--output', str(output))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(output.read_bytes().startswith(b'%PDF'))
        self.assertEqual(inventory(self.album), original)
        result = self.run_launcher('use', first)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(current_id(self.install), first)

    def test_failed_install_keeps_old_version_and_backup(self):
        _, first = upgrade(self.album, self.backups, self.install, SOURCE, sys.executable)
        before = inventory(self.album)
        with patch('upgrade_album.smoke_test', side_effect=ValueError('test failure')):
            with self.assertRaisesRegex(ValueError, 'test failure'):
                upgrade(self.album, self.backups, self.install, SOURCE, sys.executable)
        self.assertEqual(current_id(self.install), first)
        self.assertEqual(inventory(self.album), before)
        self.assertEqual(len(list(self.backups.glob('*/manifest.json'))), 2)
        self.assertEqual(len(list((self.install / 'versions').iterdir())), 1)

    def test_application_only_update_never_touches_album(self):
        original = inventory(self.album)
        first = install_release(self.install, SOURCE, sys.executable)
        second = install_release(self.install, SOURCE, sys.executable)
        self.assertNotEqual(first, second)
        self.assertEqual(current_id(self.install), second)
        self.assertEqual(inventory(self.album), original)
        self.assertFalse(self.backups.exists())
        with self.assertRaisesRegex(ValueError, 'dedicated to PAB'):
            install_release(self.album, SOURCE, sys.executable)
        self.assertEqual(inventory(self.album), original)

    def test_incomplete_backup_does_not_install(self):
        with patch('upgrade_album.shutil.copytree', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                upgrade(self.album, self.backups, self.install, SOURCE, sys.executable)
        self.assertFalse(self.install.exists())
        self.assertEqual(list(self.backups.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
