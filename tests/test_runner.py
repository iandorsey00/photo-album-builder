"""Verify the browser test runner against the real builder and synthetic data."""

from pathlib import Path
import base64
import json
from io import BytesIO
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from runner import Demo, render
from generate_intake_forms import make_form, ROOT


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.demo = Demo(Path(self.directory.name))

    def test_default_and_contact_sheet_builds(self):
        self.assertIn('No build run yet.', render(self.demo))
        self.demo.build('classic', 'en')
        self.assertEqual(self.demo.build_result.returncode, 0, self.demo.build_result.stderr)
        self.assertEqual(len(re.findall(rb'/Type\s*/Page\b', self.demo.preview.read_bytes())), 5)
        self.assertIn('Classic · English', render(self.demo))
        self.demo.build('contact-sheet', 'en')
        self.assertEqual(self.demo.build_result.returncode, 0, self.demo.build_result.stderr)
        self.assertEqual(len(re.findall(rb'/Type\s*/Page\b', self.demo.preview.read_bytes())), 1)
        self.assertIn('Contact sheet · English', render(self.demo))
        self.assertIn('album-plan.grid.example.csv', self.demo.config)

    def test_unsupported_choices(self):
        with self.assertRaises(ValueError):
            self.demo.build('../other', 'en')
        with self.assertRaises(ValueError):
            self.demo.build('classic', 'other')
        self.assertFalse(self.demo.preview.exists())

    def test_generated_forms_are_current(self):
        for language, name in (('en', 'submit-photo.en.html'),
                               ('zh-Hans', 'submit-photo.zh-Hans.html'),
                               ('bilingual', 'submit-photo.html')):
            with self.subTest(language=language):
                source = (ROOT / 'intake' / name).read_text(encoding='utf-8')
                self.assertEqual(source, make_form(language))
                self.assertIn('multiple>', source)
                self.assertIn("addEventListener('drop'", source)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is optional for testing the browser ZIP exporter')
    def test_browser_zip_export_and_import(self):
        subprocess.run([shutil.which('node'), str(ROOT / 'tests/export_intake_zip.js'),
                        str(self.demo.root)], cwd=ROOT, check=True, timeout=30)
        for name, language in (('submit-photo.en.html', 'en'),
                               ('submit-photo.zh-Hans.html', 'zh-Hans'),
                               ('submit-photo.html', 'zh-Hans')):
            with self.subTest(form=name):
                path = self.demo.root / (name + '.zip')
                with ZipFile(path) as archive:
                    self.assertIsNone(archive.testzip())
                    manifest = json.loads(archive.read('manifest.json'))
                    self.assertEqual(manifest['version'], 3)
                    self.assertEqual(len(manifest['submissions']), 2)
                    for i, item in enumerate(manifest['submissions'], 1):
                        self.assertEqual(item['language'], language)
                        self.assertEqual(item['date_label'], f'2020-01-0{i}')
                        original = (self.demo.root / f'images/0{i}.png').read_bytes()
                        self.assertEqual(archive.read(item['photo_path']), original)
                self.demo.import_submission(path.read_bytes())
                self.assertEqual(self.demo.import_result.returncode, 0, self.demo.import_result.stderr)
        # The bilingual Chinese export duplicates the Chinese contribution.
        self.assertEqual(len(self.demo.intake_rows()), 4)
        self.assertIn('Skipped already imported', self.demo.import_result.stdout)

    def test_intake_import_review_and_duplicates(self):
        original = (self.demo.root / 'images/01.png').read_bytes()
        packet = {
            'version': 1,
            'language': 'en',
            'caption': 'A synthetic circle',
            'date_label': '2020-01-01',
            'location_label': 'Test location',
            'photo_base64': base64.b64encode(original).decode('ascii'),
        }
        english = json.dumps(packet).encode('utf-8')
        english_packet = dict(packet)
        packet.update(language='zh-Hans', caption='测试照片', location_label='测试地点')
        batch = {'version': 2, 'submissions': [english_packet, packet]}
        self.demo.import_submission(json.dumps(batch, ensure_ascii=False).encode('utf-8'))
        self.assertEqual(self.demo.import_result.returncode, 0, self.demo.import_result.stderr)
        self.demo.import_submission(english)
        self.assertIn('Skipped already imported', self.demo.import_result.stdout)
        rows = self.demo.intake_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual([row['include'] for row in rows], ['no', 'no'])
        self.assertEqual(rows[0]['caption'], 'A synthetic circle')
        self.assertEqual(rows[1]['caption_zh'], '测试照片')
        self.assertEqual((self.demo.root / rows[0]['relative_path']).read_bytes(), original)
        self.assertEqual(rows[0]['relative_path'], rows[1]['relative_path'])
        page = render(self.demo)
        self.assertIn('2 queued submission(s)', page)
        self.assertIn('测试照片', page)
        self.assertIn('Select all photos', page)
        self.assertIn('Publish selected photos', page)
        self.assertIn(f'/intake-photos/{rows[0]["submission_id"]}', page)
        self.assertTrue(self.demo.intake_thumbnail(rows[0]['submission_id']).startswith(b'\xff\xd8'))
        self.assertIsNone(self.demo.intake_thumbnail('unknown'))
        self.demo.import_submission(b'{}')
        self.assertNotEqual(self.demo.import_result.returncode, 0)
        self.assertEqual(self.demo.intake_rows(), rows)
        self.demo.review([rows[0]['submission_id']])
        self.assertEqual([row['include'] for row in self.demo.intake_rows()], ['yes', 'no'])
        with ZipFile(BytesIO(self.demo.intake_archive())) as archive:
            self.assertEqual(set(archive.namelist()), {'album-plan.csv', rows[0]['relative_path']})
            self.assertEqual(archive.read(rows[0]['relative_path']), original)
            self.assertIn(b'yes', archive.read('album-plan.csv'))
        self.demo.build('classic', 'en', intake=True)
        self.assertEqual(self.demo.intake_build_result.returncode, 0,
                         self.demo.intake_build_result.stderr)
        self.assertEqual(len(re.findall(rb'/Type\s*/Page\b', self.demo.preview.read_bytes())), 2)
        self.assertIn('Intake · Classic · English', render(self.demo))
        self.demo.review([])
        self.demo.build('classic', 'en', intake=True)
        self.assertNotEqual(self.demo.intake_build_result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
