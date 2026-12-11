import csv
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts'))
from album_style import CLASSIC, load_style, font_override


class StyleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.style_path = self.root / 'style.toml'

    def style(self, text):
        self.style_path.write_text(text, encoding='utf-8')
        return self.style_path

    def album(self, sections=('Family', 'Family', 'Other')):
        with (self.root / 'plan.csv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['order', 'relative_path', 'include', 'section', 'caption'])
            for index, section in enumerate(sections):
                name = f'photo-{index}.png'
                Image.new('RGB', (400, 300), 'blue').save(self.root / name)
                writer.writerow([index, name, 'yes', section, f'Photo {index + 1}'])

    def build(self, *options, output='album.pdf'):
        return subprocess.run([sys.executable, str(REPO / 'scripts/build_album.py'),
                               '--root', str(self.root), '--plan', 'plan.csv',
                               '--output', output, *options],
                              text=True, capture_output=True)

    def page_count(self, name='album.pdf'):
        return len(re.findall(rb'/Type\s*/Page\b', (self.root / name).read_bytes()))

    def test_classic_and_partial_style(self):
        classic = load_style()
        self.assertEqual(classic['footer']['numbering'], 'all_pages')
        self.assertEqual(classic, load_style(CLASSIC))
        path = self.style('[page]\nwidth=11\nbackground="#EEEEDD"\n[caption]\nsize=9.5\n')
        style = load_style(path, width=10)
        self.assertEqual(style['page']['width'], 10)
        self.assertEqual(style['page']['height'], 11)
        self.assertEqual(style['page']['background'], '#EEEEDD')
        self.assertEqual(style['caption']['size'], 9.5)
        self.assertEqual(style['header'], classic['header'])

    def test_font_paths_and_language(self):
        style = load_style(self.style('[caption]\nfont="fonts/latin.ttf"\n'
                                      'font_index=1\nfont_zh="fonts/chinese.ttc"\nfont_zh_index=2\n'))
        self.assertEqual(font_override(style['caption'], 'en'), (str((self.root / 'fonts/latin.ttf').resolve()), 1))
        self.assertEqual(font_override(style['caption'], 'zh-Hans'), (str((self.root / 'fonts/chinese.ttc').resolve()), 2))
        self.assertEqual(font_override(style['header'], 'zh-Hans'), None)

    def test_invalid_settings(self):
        cases = [
            ('[unknown]\nsize=12\n', 'Unknown style section'),
            ('[caption]\ncolour="#FFFFFF"\n', 'Unknown style setting'),
            ('[header]\ncolor="green"\n', 'six-digit hex'),
            ('[photo]\nrows=1.5\n', 'invalid value or type'),
            ('[page]\nwidth=4\nmargin=2\n', 'one-third'),
            ('[photo]\nrows=4\ncolumns=4\n', 'at most eight'),
            ('[caption]\nposition="left"\n', 'choose one of'),
        ]
        for text, message in cases:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, message):
                load_style(self.style(text))

    def test_default_album_page_count(self):
        self.album()
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        # Cover, two dividers, three photo pages.
        self.assertEqual(self.page_count(), 6)

    def test_album_configuration(self):
        self.album()
        config = self.root / 'album.toml'
        config.write_text('plan="plan.csv"\noutput="album-{timestamp}.pdf"\n'
                          'title="Example Album"\nvolume="Volume 02"\n',
                          encoding='utf-8')
        command = [sys.executable, str(REPO / 'scripts/build_album.py'),
                   '--config', str(config)]
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        outputs = list(self.root.glob('album-*.pdf'))
        self.assertEqual(len(outputs), 1)
        self.assertRegex(outputs[0].name, r'^album-\d{4}-\d{2}-\d{2}_\d{6}\.pdf$')
        self.assertEqual(self.page_count(outputs[0].name), 6)
        with config.open('a', encoding='utf-8') as stream:
            stream.write('language="zh-Hans"\n')
        result = subprocess.run(command + ['--output', 'override.pdf',
                                           '--language', 'en', '--title', 'Override title'],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.page_count('override.pdf'), 6)
        self.assertIn(b'/Title (Override title Volume 02)', (self.root / 'override.pdf').read_bytes())
        automatic = subprocess.run(
            [sys.executable, str(REPO / 'scripts/build_album.py'),
             '--output', 'automatic.pdf', '--language', 'en'], cwd=self.root, text=True, capture_output=True)
        self.assertEqual(automatic.returncode, 0, automatic.stderr)
        self.assertEqual(self.page_count('automatic.pdf'), 6)
        config.write_text('unknown="value"\n', encoding='utf-8')
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Unknown album configuration setting', result.stderr)

    def test_incomplete_plan_row_fails(self):
        self.album()
        with (self.root / 'plan.csv').open('a', encoding='utf-8') as stream:
            stream.write('99,incomplete.jpg')
        result = self.build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('incomplete or extra columns', result.stderr)
        self.assertFalse((self.root / 'album.pdf').exists())

    def test_grid_keeps_sections_together_and_crops_only_when_requested(self):
        self.album()
        path = self.style('[cover]\nvisible=false\n[divider]\nvisible=false\n'
                          '[photo]\ncolumns=2\nfit="cover"\n[caption]\nposition="top"\n'
                          '[page]\nbackground="#FFF0E1"\n')
        result = self.build('--style', str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        # First two photos share a page; the third starts a new section/page.
        self.assertEqual(self.page_count(), 2)

    def test_invalid_geometry_does_not_publish_partial_pdf(self):
        self.album()
        path = self.style('[photo]\nrows=4\nmin_size=500\n')
        result = self.build('--style', str(path))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('too little space', result.stderr)
        self.assertFalse((self.root / 'album.pdf').exists())

    def test_optional_elements(self):
        self.album(('Family',))
        path = self.style('[cover]\nvisible=false\n[divider]\nvisible=false\n'
                          '[header]\nvisible=false\n[section]\nvisible=false\n'
                          '[caption]\nvisible=false\n[footer]\nvisible=false\nrule_visible=false\n')
        result = self.build('--style', str(path), '--width', '6', '--height', '6')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.page_count(), 1)
        self.assertIn(b'/MediaBox [ 0 0 432 432 ]', (self.root / 'album.pdf').read_bytes())


if __name__ == '__main__':
    unittest.main()
