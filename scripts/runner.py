#!/usr/bin/env python3
"""Run PAB's disposable demo and test suite in a local browser workspace."""

import argparse
import csv
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.util import find_spec
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import parse_qs
import webbrowser
from zipfile import ZipFile, ZIP_STORED


REPO = Path(__file__).resolve().parents[1]
STYLES = {'classic': 'Classic', 'gallery': 'Gallery', 'contact-sheet': 'Contact sheet'}
LANGUAGES = {'en': 'English', 'zh-Hans': '简体中文'}
FORMS = {
    '/forms/en': 'submit-photo.en.html',
    '/forms/zh-Hans': 'submit-photo.zh-Hans.html',
    '/forms/bilingual': 'submit-photo.html',
}


def run_command(*arguments):
    return subprocess.run([sys.executable, *map(str, arguments)], cwd=REPO,
                          capture_output=True, text=True, encoding='utf-8',
                          errors='replace', check=False, timeout=300)


class Demo:
    """Keep all generated images, plans, configurations and PDFs in a temp folder."""

    def __init__(self, root):
        from import_submissions import MAX_BATCH_BYTES

        self.root = root
        self.max_packet_bytes = MAX_BATCH_BYTES
        self.token = secrets.token_urlsafe(32)
        self.style = 'classic'
        self.language = 'en'
        self.build_result = None
        self.test_result = None
        self.import_result = None
        self.intake_build_result = None
        self.preview_label = None
        self.preview_pages = []
        self.config = ''
        for name in ('album-plan.example.csv', 'album-plan.grid.example.csv'):
            shutil.copyfile(REPO / 'examples' / name, root / name)
        generated = run_command(REPO / 'examples/generate_sample_images.py', root / 'images')
        if generated.returncode:
            raise RuntimeError(generated.stderr or generated.stdout)

    @property
    def preview(self):
        return self.root / 'preview.pdf'

    def build(self, style, language, *, intake=False):
        if style not in STYLES or language not in LANGUAGES:
            raise ValueError('Choose a supported style and language.')
        self.style, self.language = style, language
        title = ('Intake Album' if language == 'en' else '照片投稿相册') if intake else (
            'Shapes and Patterns' if language == 'en' else '形状与图案')
        plan = self.intake_plan.name if intake else (
            'album-plan.grid.example.csv' if style == 'contact-sheet' else 'album-plan.example.csv')
        settings = {
            'title': title,
            'volume': 'Volume 01' if language == 'en' else '第一卷',
            'language': language,
            'plan': plan,
            'style': str(REPO / 'styles' / f'{style}.toml'),
            'output': 'preview.pdf',
        }
        self.config = ''.join(f'{key} = {json.dumps(value, ensure_ascii=False)}\n'
                              for key, value in settings.items())
        config = self.root / 'album.toml'
        config.write_text(self.config, encoding='utf-8')
        result = run_command(REPO / 'scripts/build_album.py', '--config', config, '--force')
        if intake:
            self.intake_build_result = result
        else:
            self.build_result = result
        if result.returncode == 0:
            prefix = 'Intake · ' if intake else ''
            self.preview_label = f'{prefix}{STYLES[style]} · {LANGUAGES[language]}'
            self.render_preview()

    def render_preview(self):
        """Offer page images if Poppler is available, otherwise use the PDF viewer."""
        for path in self.root.glob('page-*.png'):
            path.unlink(missing_ok=True)
        self.preview_pages = []
        renderer = shutil.which('pdftoppm')
        if not renderer:
            return
        try:
            result = subprocess.run(
                [renderer, '-scale-to', '900', '-png', str(self.preview), str(self.root / 'page')],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=30)
            if result.returncode == 0:
                self.preview_pages = sorted(self.root.glob('page-*.png'))
        except (OSError, subprocess.TimeoutExpired):
            pass

    def test(self):
        self.test_result = run_command('-m', 'unittest', 'discover', '-s', 'tests', '-v')

    @property
    def intake_plan(self):
        return self.root / 'intake-plan.csv'

    def import_submission(self, packet):
        if not 0 < len(packet) <= self.max_packet_bytes:
            raise ValueError('Invalid submission size.')
        with tempfile.TemporaryDirectory(prefix='intake-', dir=self.root) as directory:
            extension = 'zip' if packet.startswith(b'PK') else 'json'
            path = Path(directory) / f'test.album-submission.{extension}'
            path.write_bytes(packet)
            self.import_result = run_command(REPO / 'scripts/import_submissions.py',
                                             '--root', self.root, '--plan', self.intake_plan.name, path)

    def intake_rows(self):
        if not self.intake_plan.is_file():
            return []
        with self.intake_plan.open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))

    def intake_archive(self):
        rows = self.intake_rows()
        if not rows:
            raise ValueError('No imported photos.')
        output = BytesIO()
        root = self.root.resolve()
        with ZipFile(output, 'w', compression=ZIP_STORED) as archive:
            archive.write(self.intake_plan, 'album-plan.csv')
            for name in sorted({row['relative_path'] for row in rows}):
                path = (root / name).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    raise ValueError('Missing or invalid imported photo.')
                archive.write(path, name)
        return output.getvalue()

    def intake_thumbnail(self, submission_id):
        from PIL import Image, ImageOps

        row = next((row for row in self.intake_rows()
                    if row['submission_id'] == submission_id), None)
        if row is None:
            return None
        root = self.root.resolve()
        path = (root / row['relative_path']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return None
        output = BytesIO()
        with Image.open(path) as original:
            image = ImageOps.exif_transpose(original)
            image.thumbnail((240, 200))
            image.convert('RGB').save(output, format='JPEG', quality=85)
        return output.getvalue()

    def review(self, selected):
        rows = self.intake_rows()
        if not rows or not set(selected) <= {row['submission_id'] for row in rows}:
            raise ValueError('Invalid review selection.')
        selected = set(selected)
        for row in rows:
            row['include'] = 'yes' if row['submission_id'] in selected else 'no'
        fd, name = tempfile.mkstemp(prefix='.review-', suffix='.csv', dir=self.root)
        temporary = Path(name)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            os.replace(temporary, self.intake_plan)
        finally:
            temporary.unlink(missing_ok=True)


def options(values, selected):
    return ''.join(f'<option value="{escape(key)}"{" selected" if key == selected else ""}>'
                   f'{escape(label)}</option>' for key, label in values.items())


def result_panel(result, empty, *, collapse=False):
    if result is None:
        return f'<p class="muted">{escape(empty)}</p>'
    outcome = 'Passed' if result.returncode == 0 else f'Failed (exit {result.returncode})'
    color = 'success' if result.returncode == 0 else 'failure'
    log = escape((result.stdout + '\n' + result.stderr).strip())
    log_html = f'<pre>{log}</pre>'
    if collapse and result.returncode == 0:
        log_html = f'<details><summary>View details</summary>{log_html}</details>'
    return f'<p class="{color}">{outcome}</p>{log_html}'


def intake_panel(demo):
    rows = demo.intake_rows()
    if not rows:
        return '<p class="muted">No submissions have been queued for review.</p>'
    token = escape(demo.token)
    cells = []
    approved = sum(row['include'] == 'yes' for row in rows)
    for row in rows:
        values = [row['order'], row.get('date_label') or row.get('date_label_zh', ''),
                  row.get('location_label') or row.get('location_label_zh', ''),
                  row.get('caption') or row.get('caption_zh', '')]
        checked = ' checked' if row['include'] == 'yes' else ''
        submission_id = escape(row['submission_id'])
        checkbox = (f'<td><label class="approve"><input type="checkbox" name="selected" '
                    f'value="{submission_id}" aria-label="Approve photo {escape(row["order"])}"'
                    f'{checked}> Approve</label></td>')
        photo = (f'<td><img class="thumbnail" src="/intake-photos/{submission_id}" '
                 f'alt="Photo {escape(row["order"])}" loading="lazy"></td>')
        cells.append('<tr>' + photo + ''.join(f'<td>{escape(value or "")}</td>' for value in values) + checkbox + '</tr>')
    return (f'<p>{len(rows)} queued submission(s) · <a href="/intake-plan.csv" download>Download review CSV</a>'
            ' · <a href="/intake-review.zip" download>Download photos and review CSV (ZIP)</a></p>'
            '<p>Choose the photos you want in the PDF.</p>'
            f'<form method="post" action="/publish-intake" id="intake-review">'
            f'<input type="hidden" name="token" value="{token}">'
            '<input type="hidden" name="selection_present" value="1">'
            f'<p><label class="approve"><input type="checkbox" id="select-all" '
            f'{"checked" if approved == len(rows) else ""}> Select all photos</label></p>'
            f'<p id="approval-count" aria-live="polite">{approved} approved for a test PDF.</p>'
            '<div class="table-scroll"><table><thead><tr><th>Photo</th><th>Order</th><th>Date</th>'
            '<th>Location</th><th>Description</th><th>Include</th></tr></thead><tbody>'
            + ''.join(cells) + '</tbody></table></div>'
            f'<label for="intake-style">Intake PDF style</label><select id="intake-style" name="style">{options(STYLES, demo.style)}</select>'
            f'<label for="intake-language">Intake PDF language</label><select id="intake-language" name="language">{options(LANGUAGES, demo.language)}</select>'
            '<p class="muted">Approve photos with metadata in the selected edition language.</p>'
            f'<button type="submit" id="publish-intake-button"{"" if approved else " disabled"}>Publish selected photos</button>'
            '<button type="submit" class="secondary" formaction="/review">Save review without publishing</button></form>'
            + result_panel(demo.intake_build_result, 'No intake PDF built yet.'))


def render(demo):
    token = escape(demo.token)
    preview = '<p class="muted">Build an example to preview its PDF.</p>'
    if demo.preview_label and demo.preview.is_file():
        preview = (f'<p>{escape(demo.preview_label)} · <a href="/preview.pdf" target="_blank" '
                   'rel="noopener">Open PDF</a> · <a href="/preview.pdf" download>Download</a></p>')
        if demo.preview_pages:
            preview += '<div class="pages">' + ''.join(
                f'<figure><img src="/pages/{escape(path.name)}" alt="PDF page {index}">'
                f'<figcaption>Page {index}</figcaption></figure>'
                for index, path in enumerate(demo.preview_pages, 1)) + '</div>'
        else:
            preview += '<iframe title="Last successful album PDF" src="/preview.pdf"></iframe>'
    config = (f'<details><summary>Generated album.toml</summary><pre>{escape(demo.config)}</pre></details>'
              if demo.config else '')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PAB test runner</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: #f3f4f3; color: #1e2521; font: 16px/1.5 system-ui, sans-serif; }}
header {{ background: white; border-bottom: 1px solid #d8ddd9; padding: 1.5rem max(1.5rem, calc((100% - 1120px)/2)); }}
h1 {{ margin: 0; font-size: 1.7rem; }}
h2 {{ margin: 0 0 1rem; font-size: 1.2rem; }}
p {{ margin: .5rem 0 1rem; }}
main {{ max-width: 1168px; margin: auto; padding: 1.5rem; display: grid; grid-template-columns: 340px 1fr; gap: 1rem; align-items: start; }}
section {{ background: white; border: 1px solid #d8ddd9; border-radius: 8px; padding: 1.25rem; }}
.controls {{ display: grid; gap: 1rem; }}
.wide {{ grid-column: 1 / -1; }}
label {{ display: block; font-weight: 600; margin: .8rem 0 .3rem; }}
select, button {{ font: inherit; border: 1px solid #aab6af; border-radius: 5px; padding: .65rem; width: 100%; }}
button {{ margin-top: 1rem; color: #fff; background: #264f3e; border-color: #264f3e; cursor: pointer; font-weight: 600; }}
button:hover {{ background: #1c3b2e; }}
a {{ color: #1b5940; }}
.muted {{ color: #606a63; }}
.success {{ color: #17613c; font-weight: 700; }}
.failure {{ color: #a22624; font-weight: 700; }}
pre {{ white-space: pre-wrap; overflow-wrap: anywhere; max-height: 300px; overflow: auto; background: #f5f6f5; padding: .8rem; font: 12px/1.6 ui-monospace, monospace; }}
iframe {{ width: 100%; height: 620px; border: 1px solid #d8ddd9; border-radius: 4px; }}
.pages {{ max-height: 620px; overflow: auto; background: #e8ebe8; border-radius: 4px; padding: 1rem; }}
figure {{ margin: 0 0 1rem; }}
figure img {{ display: block; width: 100%; height: auto; background: white; }}
figcaption {{ text-align: center; color: #606a63; font-size: .85rem; padding: .3rem; }}
summary {{ cursor: pointer; }}
input[type=file] {{ max-width: 100%; }}
.table-scroll {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: .9rem; }}
th, td {{ text-align: left; padding: .6rem; border-bottom: 1px solid #d8ddd9; vertical-align: top; overflow-wrap: anywhere; }}
th {{ background: #f5f6f5; }}
.approve {{ margin: 0; white-space: nowrap; }}
.thumbnail {{ width: 104px; height: 76px; object-fit: contain; background: #f5f6f5; border-radius: 4px; }}
.secondary {{ background: white; border-color: #aab6af; color: #264f3e; }}
.secondary:hover {{ background: #eff3ef; }}
button:disabled {{ opacity: .55; cursor: default; }}
@media (max-width: 800px) {{ main {{ grid-template-columns: 1fr; padding: 1rem; }} iframe {{ height: 480px; }} }}
</style>
</head>
<body>
<header><h1>PAB test runner</h1><p class="muted">Photo Album Builder {escape((REPO / 'VERSION').read_text().strip())} · Disposable synthetic album</p></header>
<main>
<div class="controls">
<section>
<h2>Build an example</h2>
<form method="post" action="/build">
<input type="hidden" name="token" value="{token}">
<label for="style">Style</label>
<select id="style" name="style">{options(STYLES, demo.style)}</select>
<label for="language">Language</label>
<select id="language" name="language">{options(LANGUAGES, demo.language)}</select>
<button type="submit">Build PDF</button>
</form>
{result_panel(demo.build_result, 'No build run yet.')}
{config}
</section>
<section>
<h2>Contribution forms</h2>
<p><a href="/forms/en" target="_blank" rel="noopener">English</a> · <a href="/forms/zh-Hans" target="_blank" rel="noopener">简体中文</a> · <a href="/forms/bilingual" target="_blank" rel="noopener">Bilingual</a></p>
<p class="muted">Download a synthetic image to test a submission.</p>
<a href="/samples/01.png" download>Circle</a> · <a href="/samples/02.png" download>Stripes</a>
<form id="intake-form">
<label for="packet">Saved test submission ZIP or JSON</label>
<input id="packet" type="file" accept=".zip,.json,application/zip,application/json" required>
<button type="submit">Import submission</button>
<p id="import-status" class="muted" role="status"></p>
</form>
</section>
</div>
<section><h2>PDF preview</h2>{preview}</section>
<section class="wide" id="intake-results">
<h2>Intake review queue</h2>
<p class="muted">Imported test submissions use a separate temporary plan and enter review with include=no.</p>
{result_panel(demo.import_result, 'No import run yet.', collapse=True)}
{intake_panel(demo)}
</section>
<section class="wide">
<h2>Automated tests</h2>
<form method="post" action="/tests"><input type="hidden" name="token" value="{token}">
<button type="submit">Run test suite</button></form>
{result_panel(demo.test_result, 'No tests run yet.')}
</section>
</main>
<script>
const reviewForm = document.getElementById('intake-review');
if (reviewForm) {{
    const boxes = [...reviewForm.querySelectorAll('input[name=selected]')];
    const selectAll = document.getElementById('select-all');
    const count = document.getElementById('approval-count');
    const publish = document.getElementById('publish-intake-button');
    function updateSelection() {{
        const selected = boxes.filter(box => box.checked).length;
        count.textContent = selected + ' approved for a test PDF.';
        publish.disabled = selected === 0;
        selectAll.checked = selected === boxes.length;
        selectAll.indeterminate = selected > 0 && selected < boxes.length;
    }}
    selectAll.addEventListener('change', () => {{
        boxes.forEach(box => box.checked = selectAll.checked);
        updateSelection();
    }});
    boxes.forEach(box => box.addEventListener('change', updateSelection));
    updateSelection();
}}
document.getElementById('intake-form').addEventListener('submit', async event => {{
    event.preventDefault();
    const file = document.getElementById('packet').files[0];
    const status = document.getElementById('import-status');
    const button = event.currentTarget.querySelector('button');
    if (!file || file.size > {demo.max_packet_bytes}) {{
        status.textContent = 'Choose a valid submission ZIP or JSON file no larger than 128 MB.';
        return;
    }}
    button.disabled = true;
    status.textContent = 'Importing test submission…';
    try {{
        const response = await fetch('/import', {{
            method: 'POST',
            headers: {{'Content-Type': 'application/octet-stream', 'X-PAB-Token': '{token}'}},
            body: file
        }});
        if (!response.ok) throw new Error('Import request failed (' + response.status + ').');
        window.location.hash = 'intake-results';
        window.location.reload();
    }} catch (error) {{
        status.textContent = error.message;
        button.disabled = false;
    }}
}});
</script>
</body>
</html>"""


class RunnerServer(HTTPServer):
    def __init__(self, port, demo):
        super().__init__(('127.0.0.1', port), RunnerHandler)
        self.demo = demo


class RunnerHandler(BaseHTTPRequestHandler):
    def valid_host(self):
        port = self.server.server_port
        if self.headers.get('Host') not in (f'127.0.0.1:{port}', f'localhost:{port}'):
            self.send_error(403, 'This runner is available only on loopback.')
            return False
        return True

    def send_content(self, data, content_type):
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.valid_host():
            return
        demo = self.server.demo
        if self.path == '/':
            self.send_content(render(demo).encode('utf-8'), 'text/html; charset=utf-8')
        elif self.path == '/preview.pdf' and demo.preview.is_file():
            self.send_content(demo.preview.read_bytes(), 'application/pdf')
        elif self.path.startswith('/pages/'):
            page = next((p for p in demo.preview_pages if self.path == f'/pages/{p.name}'), None)
            if page:
                self.send_content(page.read_bytes(), 'image/png')
            else:
                self.send_error(404)
        elif self.path in FORMS:
            self.send_content((REPO / 'intake' / FORMS[self.path]).read_bytes(), 'text/html; charset=utf-8')
        elif self.path in ('/samples/01.png', '/samples/02.png'):
            self.send_content((demo.root / 'images' / Path(self.path).name).read_bytes(), 'image/png')
        elif self.path == '/intake-plan.csv' and demo.intake_plan.is_file():
            self.send_content(demo.intake_plan.read_bytes(), 'text/csv; charset=utf-8')
        elif self.path == '/intake-review.zip' and demo.intake_rows():
            self.send_content(demo.intake_archive(), 'application/zip')
        elif self.path.startswith('/intake-photos/'):
            thumbnail = demo.intake_thumbnail(self.path.removeprefix('/intake-photos/'))
            if thumbnail:
                self.send_content(thumbnail, 'image/jpeg')
            else:
                self.send_error(404)
        else:
            self.send_error(404)

    def post_import(self):
        demo = self.server.demo
        if not secrets.compare_digest(self.headers.get('X-PAB-Token', '').encode('utf-8'),
                                       demo.token.encode('utf-8')):
            self.send_error(403, 'Invalid form token.')
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= demo.max_packet_bytes or self.headers.get_content_type() not in (
                    'application/json', 'application/zip', 'application/octet-stream'):
                raise ValueError('Invalid submission.')
            packet = self.rfile.read(length)
            if len(packet) != length:
                raise ValueError('Incomplete submission.')
            demo.import_submission(packet)
        except ValueError:
            self.send_error(400, 'Invalid submission.')
            return
        except subprocess.TimeoutExpired:
            self.send_error(504, 'The operation exceeded five minutes.')
            return
        self.send_content(b'Import completed', 'text/plain; charset=utf-8')

    def do_POST(self):
        if not self.valid_host():
            return
        if self.path == '/import':
            self.post_import()
            return
        if self.path not in ('/build', '/tests', '/review', '/publish-intake'):
            self.send_error(404)
            return
        demo = self.server.demo
        try:
            length = int(self.headers.get('Content-Length', '0'))
            reviewing = self.path in ('/review', '/publish-intake')
            limit = 256 * 1024 if reviewing else 4096
            if not 0 < length <= limit or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                raise ValueError('Invalid form.')
            values = parse_qs(self.rfile.read(length).decode('utf-8'),
                              strict_parsing=True, max_num_fields=3000 if reviewing else 4)
            if not secrets.compare_digest(values.get('token', [''])[0].encode('utf-8'),
                                           demo.token.encode('utf-8')):
                self.send_error(403, 'Invalid form token.')
                return
            if self.path in ('/build', '/publish-intake'):
                if self.path == '/publish-intake' and 'selection_present' in values:
                    demo.review(values.get('selected', []))
                demo.build(values.get('style', [''])[0], values.get('language', [''])[0],
                           intake=self.path == '/publish-intake')
            elif self.path == '/review':
                demo.review(values.get('selected', []))
            else:
                demo.test()
        except (ValueError, UnicodeError):
            self.send_error(400, 'Invalid form selection.')
            return
        except subprocess.TimeoutExpired:
            self.send_error(504, 'The operation exceeded five minutes.')
            return
        self.send_response(303)
        intake_failure = (self.path == '/publish-intake' and demo.intake_build_result.returncode != 0)
        self.send_header('Location', '/#intake-results' if self.path == '/review' or intake_failure else '/')
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8766, help='Loopback port (default: 8766)')
    parser.add_argument('--open', action='store_true', help='Open the runner in your browser')
    args = parser.parse_args()
    required = ['PIL', 'reportlab']
    if sys.version_info < (3, 11):
        required.append('tomli')
    missing = [module for module in required if find_spec(module) is None]
    if missing:
        environment = REPO / '.venv'
        python = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        if python.is_file() and Path(sys.prefix).resolve() != environment.resolve():
            print('Using the repository Python environment (.venv).', flush=True)
            os.execv(str(python), [str(python), str(Path(__file__).resolve()), *sys.argv[1:]])
        parser.exit(1, f'Missing Python dependencies: {", ".join(missing)}. '
                    'Install requirements.txt in a virtual environment and use that Python.\n')
    try:
        with tempfile.TemporaryDirectory(prefix='pab-runner-') as directory:
            demo = Demo(Path(directory))
            with RunnerServer(args.port, demo) as server:
                url = f'http://127.0.0.1:{server.server_port}'
                print(f'PAB test runner: {url}\nPress Ctrl+C to stop.', flush=True)
                if args.open:
                    webbrowser.open(url)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    print('\nRunner stopped.')
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
