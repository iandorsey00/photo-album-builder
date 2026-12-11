import base64
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_album import caption_date_prefix, caption_text, load_plan, localized_rows, wrap_line
from import_submissions import import_packets


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.plan = self.root / 'plan.csv'
        self.image = self.root / 'photo.png'
        Image.new('RGB', (10, 10), 'red').save(self.image)

    def packet(self, filename, **overrides):
        values = dict(version=1, language='en', caption='Family trip',
                      date_label='1985-06', location_label='Beijing',
                      photo_base64=base64.b64encode(self.image.read_bytes()).decode())
        values.update(overrides)
        path = self.root / filename
        path.write_text(json.dumps(values), encoding='utf-8')
        return path

    def read_rows(self):
        with self.plan.open(encoding='utf-8-sig', newline='') as f:
            return list(csv.DictReader(f))

    def test_import_review_duplicates_and_languages(self):
        en = self.packet('en.album-submission.json')
        zh = self.packet('zh.album-submission.json', language='zh-Hans', caption='全家旅行',
                         date_label='约1985年', location_label='北京')
        import_packets(self.root, self.plan, [en, zh, en])
        rows = self.read_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual([r['include'] for r in rows], ['no', 'no'])
        self.assertEqual([r['order'] for r in rows], ['10', '20'])
        self.assertEqual(rows[0]['caption'], 'Family trip')
        self.assertEqual(rows[1]['caption_zh'], '全家旅行')
        self.assertEqual(rows[0]['relative_path'], rows[1]['relative_path'])
        self.assertEqual((self.root / rows[0]['relative_path']).read_bytes(), self.image.read_bytes())
        import_packets(self.root, self.plan, [en])
        self.assertEqual(self.read_rows(), rows)
        with self.assertRaisesRegex(ValueError, 'No selected photographs'):
            load_plan(self.root, self.plan)
        rows[0].update(include='yes', caption_zh='家庭旅行', location_label_zh='北京')
        rows[1].update(include='yes', caption='Family trip', location_label='Beijing')
        with self.plan.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
        selected = load_plan(self.root, self.plan)
        self.assertEqual([r['date_label'] for r in localized_rows(selected, 'zh-Hans')],
                         ['1985年6月', '约1985年'])
        self.assertEqual([r['date_label'] for r in localized_rows(selected, 'en')],
                         ['1985-06', 'Circa 1985'])

    def test_missing_translation_and_optional_fields(self):
        row = {'_line': 2, 'section': 'Family', 'caption': 'A picnic', 'date_label': '2000 circa'}
        self.assertEqual(localized_rows([row], 'en')[0]['caption'], 'A picnic')
        with self.assertRaisesRegex(ValueError, 'caption_zh'):
            localized_rows([row], 'zh-Hans')
        self.assertEqual(localized_rows([row], 'zh-Hans', True)[0]['date_label'], '约2000年')
        self.assertEqual(localized_rows([{'_line': 2}], 'zh-Hans')[0]['caption'], '')

    def test_legacy_plan_and_untrusted_text(self):
        self.plan.write_text('order,relative_path,include,custom\n5,photo.png,yes,keep\n',
                             encoding='utf-8')
        path = self.packet('packet.album-submission.json', caption='=1+1')
        import_packets(self.root, self.plan, [path])
        old, new = self.read_rows()
        self.assertEqual(old['custom'], 'keep')
        self.assertEqual(new['order'], '15')
        self.assertEqual(new['caption'], "'=1+1")

    def test_reject_invalid_photo(self):
        path = self.packet('bad.album-submission.json', photo_base64='not an image')
        with self.assertRaises(ValueError):
            import_packets(self.root, self.plan, [path])
        self.assertFalse(self.plan.exists())

    def test_batch_validates_all_photos_before_importing(self):
        valid = json.loads(self.packet('valid.album-submission.json').read_text())
        invalid = dict(valid, photo_base64='invalid')
        batch = self.root / 'batch.album-submission.json'
        batch.write_text(json.dumps({'version': 2, 'submissions': [valid, invalid]}),
                         encoding='utf-8')
        with self.assertRaises(ValueError):
            import_packets(self.root, self.plan, [batch])
        self.assertFalse(self.plan.exists())
        self.assertFalse((self.root / 'images/submissions').exists())
        batch.write_text(json.dumps({'version': 2, 'submissions': [
            valid, dict(valid, caption='Another description')]}), encoding='utf-8')
        import_packets(self.root, self.plan, [batch, batch])
        rows = self.read_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual([r['include'] for r in rows], ['no', 'no'])
        self.assertEqual(rows[1]['caption'], 'Another description')

    def test_zip_preserves_images_and_legacy_deduplication(self):
        legacy = self.packet('legacy.album-submission.json')
        item = json.loads(legacy.read_text())
        item.pop('photo_base64')
        item['photo_path'] = 'photos/001.png'
        archive = self.root / 'photos.album-submission.zip'
        with ZipFile(archive, 'w') as bundle:
            bundle.writestr('manifest.json', json.dumps({'version': 3, 'submissions': [item]}))
            bundle.writestr(item['photo_path'], self.image.read_bytes())
        import_packets(self.root, self.plan, [archive, legacy])
        rows = self.read_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['include'], 'no')
        self.assertEqual((self.root / rows[0]['relative_path']).read_bytes(), self.image.read_bytes())

    def test_zip_requires_every_declared_photo(self):
        archive = self.root / 'incomplete.album-submission.zip'
        item = {'version': 1, 'language': 'en', 'photo_path': 'photos/001.png'}
        with ZipFile(archive, 'w') as bundle:
            bundle.writestr('manifest.json', json.dumps({'version': 3, 'submissions': [item]}))
        with self.assertRaises(ValueError):
            import_packets(self.root, self.plan, [archive])
        self.assertFalse(self.plan.exists())

    def test_load_plan_resolves_album_root_alias(self):
        self.plan.write_text('order,relative_path,include\n10,photo.png,yes\n', encoding='utf-8')
        alias = self.root / 'album-alias'
        try:
            alias.symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('Directory symlinks unavailable')
        rows = load_plan(alias, self.plan)
        self.assertEqual(rows[0]['_source'], self.image.resolve())

    def test_caption_date_emphasis(self):
        row = {'date_label': '1985-06', 'time_label': '14:30',
               'location_label': 'Park', 'caption': 'Picnic'}
        self.assertEqual(caption_date_prefix(row, 'en'), '1985-06 14:30.')
        self.assertEqual(caption_text(row, 'en'), '1985-06 14:30. Park. Picnic.')
        self.assertEqual(caption_date_prefix({'location_label': 'Park'}, 'en'), '')
        self.assertEqual(caption_date_prefix({'date_label': '1985年'}, 'zh-Hans'), '1985年。')
        lines = wrap_line('wide words again', len, 9,
                          measure_at=lambda text, offset: len(text) + max(0, min(len(text), 4-offset)))
        self.assertEqual(lines, ['wide', 'words', 'again'])

    def test_cjk_wrapping(self):
        text = '我们的全家福，摄于北京。'
        lines = wrap_line(text, len, 5)
        self.assertEqual(''.join(lines), text)
        self.assertTrue(all(len(line) <= 5 for line in lines))
        self.assertTrue(all(line[0] not in '，。' for line in lines))
        self.assertEqual(wrap_line('Four small words here', len, 12), ['Four small', 'words here'])


if __name__ == '__main__':
    unittest.main()
