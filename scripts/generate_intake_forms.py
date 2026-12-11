"""Generate the three self-contained, offline contribution forms."""

from html import escape
import argparse
import json
from pathlib import Path

from import_submissions import MAX_BATCH_PHOTOS, MAX_BATCH_PHOTO_BYTES, MAX_PHOTO_BYTES


ROOT = Path(__file__).resolve().parents[1]
COPY = {
    'en': {
        'title': 'Contribute photos',
        'intro': 'Add photos to the album and tell us what you remember. Leave unknown details blank.',
        'drop': 'Drag and drop photos here',
        'choose': 'Choose photos',
        'hint': 'JPEG or PNG · up to 25 MB per photo, 90 MB per batch, 100 photos',
        'description': 'Description',
        'date': 'Date, if known',
        'date_hint': 'e.g. 1985, 1985-06, 1985-06-17, or circa 1985',
        'location': 'Location, if known',
        'remove': 'Remove photo',
        'privacy': 'Please contribute photos you have permission to share. This page works offline and creates a ZIP with the original photos and their metadata.',
        'save': 'Save submission ZIP',
        'skipped': 'Some files were skipped. Choose nonempty JPEG or PNG photos within the size and batch limits.',
        'success': 'Submission ZIP saved. Send it privately to the album organizer.',
        'error': 'Could not save the submission. Please try again.',
        'selected': 'Photos selected',
    },
    'zh-Hans': {
        'title': '提交照片',
        'intro': '欢迎为相册提供照片。请填写您记得的信息，不清楚的内容可以留空。',
        'drop': '将照片拖放到此处',
        'choose': '选择照片',
        'hint': 'JPEG 或 PNG · 每张不超过 25 MB，每批不超过 90 MB，最多 100 张',
        'description': '照片说明',
        'date': '拍摄日期（如知道）',
        'date_hint': '例如：1985、1985-06、1985-06-17 或约1985年',
        'location': '拍摄地点（如知道）',
        'remove': '移除照片',
        'privacy': '请仅提交您有权分享的照片。本页可离线使用，会生成包含原始照片和相关信息的 ZIP 文件。',
        'save': '保存提交 ZIP 文件',
        'skipped': '部分文件已跳过。请选择符合大小和批次数量限制的非空 JPEG 或 PNG 照片。',
        'success': '提交 ZIP 文件已保存。请私下发送给相册整理者。',
        'error': '无法保存提交文件，请重试。',
        'selected': '已选择的照片',
    },
}

TEMPLATE = """<!doctype html>
<html lang="@@LANG@@">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>@@TITLE@@</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; background: #f4f1eb; color: #282d29; font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 880px; margin: 2rem auto; padding: 2rem; background: white; border-radius: 14px; }
h1 { font-size: 1.9rem; margin: 0; }
p { margin: .7rem 0 1.2rem; }
label { display: block; font-weight: 600; margin-top: .7rem; }
small { display: block; color: #52605a; font-weight: 400; }
input, textarea, select, button { font: inherit; }
input:not([type=file]), textarea, select { width: 100%; padding: .65rem; border: 1px solid #aeb9b2; border-radius: 6px; margin-top: .3rem; }
input[type=file] { max-width: 100%; margin-top: .65rem; }
textarea { min-height: 90px; resize: vertical; }
button { background: #315c4d; color: white; border: 0; border-radius: 6px; padding: .75rem 1.25rem; cursor: pointer; font-weight: 650; }
button:disabled { opacity: .6; cursor: default; }
.drop-zone { border: 2px dashed #aeb9b2; border-radius: 10px; text-align: center; padding: 1.5rem; background: #f8faf8; }
.drop-zone.dragging { border-color: #315c4d; background: #e5eee8; }
.cards { display: grid; gap: 1rem; margin: 1.25rem 0; }
article { padding: 1rem; border: 1px solid #d8dfd9; border-radius: 9px; display: grid; grid-template-columns: 160px 1fr; gap: 1rem; }
.photo { min-width: 0; }
.photo img { width: 100%; max-height: 180px; object-fit: contain; border-radius: 5px; background: #f4f1eb; }
.filename { overflow-wrap: anywhere; font-size: .85rem; margin: .5rem 0; }
.remove { background: transparent; color: #315c4d; border: 1px solid #aeb9b2; font-size: .85rem; padding: .4rem .7rem; }
#status { white-space: pre-line; color: #315c4d; }
#count { font-weight: 600; }
@media (max-width: 680px) { main { margin: 0; padding: 1.25rem; border-radius: 0; } article { grid-template-columns: 1fr; } .photo img { max-height: 220px; } }
</style>
</head>
<body>
<main>
<h1>@@TITLE@@</h1>
<p>@@INTRO@@</p>
<form id="submission">
@@LANGUAGE_CONTROL@@
<div class="drop-zone" id="drop-zone">
<strong>@@DROP@@</strong>
<small>@@HINT@@</small>
<label for="photo">@@CHOOSE@@</label>
<input type="file" id="photo" accept=".jpg,.jpeg,.png,image/jpeg,image/png" multiple>
</div>
<p id="count" aria-live="polite"></p>
<div class="cards" id="cards"></div>
<template id="photo-card">
<article>
<div class="photo"><img alt=""><p class="filename"></p><button class="remove" type="button">@@REMOVE@@</button></div>
<div>
<label>@@DATE@@ <small>@@DATE_HINT@@</small><input class="date" type="text" maxlength="200"></label>
<label>@@LOCATION@@ <input class="location" type="text" maxlength="300"></label>
<label>@@DESCRIPTION@@ <textarea class="caption" maxlength="1500"></textarea></label>
</div>
</article>
</template>
<p><small>@@PRIVACY@@</small></p>
<button id="download" type="submit" disabled>@@SAVE@@</button>
<p id="status" role="status" aria-live="polite"></p>
</form>
</main>
<script>
const text = @@MESSAGES@@;
const get = id => document.getElementById(id);
const items = [];
const maxPhotoBytes = @@MAX_PHOTO_BYTES@@;
const maxTotalBytes = @@MAX_BATCH_PHOTO_BYTES@@;
const maxPhotos = @@MAX_PHOTOS@@;
let busy = false;
function updateCount() {
  get('count').textContent = text.selected + ': ' + items.length;
  get('download').disabled = busy || items.length === 0;
}
function addFiles(files) {
  if (busy) return;
  let skipped = false;
  let total = items.reduce((sum, item) => sum + item.file.size, 0);
  for (const file of files) {
    if (!/\\.(jpe?g|png)$/i.test(file.name) || !file.size || file.size > maxPhotoBytes ||
        items.length >= maxPhotos || total + file.size > maxTotalBytes) {
      skipped = true;
      continue;
    }
    const card = get('photo-card').content.firstElementChild.cloneNode(true);
    const preview = URL.createObjectURL(file);
    card.querySelector('img').src = preview;
    card.querySelector('img').alt = file.name;
    card.querySelector('.filename').textContent = file.name;
    const item = {file, card, preview};
    card.querySelector('.remove').addEventListener('click', () => {
      if (busy) return;
      items.splice(items.indexOf(item), 1);
      URL.revokeObjectURL(preview);
      card.remove();
      updateCount();
    });
    get('cards').appendChild(card);
    items.push(item);
    total += file.size;
  }
  get('status').textContent = skipped ? text.skipped : '';
  updateCount();
}
get('photo').addEventListener('change', event => {
  addFiles(event.currentTarget.files);
  event.currentTarget.value = '';
});
const zone = get('drop-zone');
zone.addEventListener('dragover', event => { event.preventDefault(); zone.classList.add('dragging'); });
zone.addEventListener('dragleave', () => zone.classList.remove('dragging'));
zone.addEventListener('drop', event => {
  event.preventDefault();
  zone.classList.remove('dragging');
  addFiles(event.dataTransfer.files);
});
// Standard stored ZIP entries preserve already-compressed JPEG/PNG bytes.
// All archives are small enough for 32-bit ZIP offsets, and filenames use UTF-8.
const crcTable = Uint32Array.from({length: 256}, (_, index) => {
  let crc = index;
  for (let bit = 0; bit < 8; bit++) crc = (crc & 1) ? (0xedb88320 ^ (crc >>> 1)) : (crc >>> 1);
  return crc >>> 0;
});
function crc32(bytes) {
  let crc = 0xffffffff;
  for (const byte of bytes) crc = crcTable[(crc ^ byte) & 255] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}
function makeZip(entries) {
  const encoder = new TextEncoder();
  const parts = [], directory = [];
  let offset = 0, directorySize = 0;
  for (const {name, data} of entries) {
    const filename = encoder.encode(name);
    const checksum = crc32(data);
    const local = new Uint8Array(30 + filename.length);
    const l = new DataView(local.buffer);
    l.setUint32(0, 0x04034b50, true);
    l.setUint16(4, 20, true);
    l.setUint16(6, 0x0800, true);
    l.setUint16(12, 0x0021, true);
    l.setUint32(14, checksum, true);
    l.setUint32(18, data.length, true);
    l.setUint32(22, data.length, true);
    l.setUint16(26, filename.length, true);
    local.set(filename, 30);
    const central = new Uint8Array(46 + filename.length);
    const c = new DataView(central.buffer);
    c.setUint32(0, 0x02014b50, true);
    c.setUint16(4, 20, true);
    c.setUint16(6, 20, true);
    c.setUint16(8, 0x0800, true);
    c.setUint16(14, 0x0021, true);
    c.setUint32(16, checksum, true);
    c.setUint32(20, data.length, true);
    c.setUint32(24, data.length, true);
    c.setUint16(28, filename.length, true);
    c.setUint32(42, offset, true);
    central.set(filename, 46);
    parts.push(local, data);
    directory.push(central);
    offset += local.length + data.length;
    directorySize += central.length;
  }
  const end = new Uint8Array(22);
  const e = new DataView(end.buffer);
  e.setUint32(0, 0x06054b50, true);
  e.setUint16(8, entries.length, true);
  e.setUint16(10, entries.length, true);
  e.setUint32(12, directorySize, true);
  e.setUint32(16, offset, true);
  return new Blob([...parts, ...directory, end], {type: 'application/zip'});
}
get('submission').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy || !items.length) return;
  busy = true;
  updateCount();
  try {
    const language = @@LANGUAGE_VALUE@@;
    // Capture the metadata and selected files before asynchronous image reads.
    const selected = items.map(({file, card}) => ({
      file,
      caption: card.querySelector('.caption').value.trim(),
      date_label: card.querySelector('.date').value.trim(),
      location_label: card.querySelector('.location').value.trim()
    }));
    const submissions = [], entries = [];
    for (const {file, caption, date_label, location_label} of selected) {
      const extension = file.name.match(/\\.(jpe?g|png)$/i)[0].toLowerCase();
      const stem = file.name.slice(0, -extension.length).replace(/[^\\p{L}\\p{N}._-]/gu, '_').slice(0, 100) || 'photo';
      const photoPath = 'photos/' + String(submissions.length + 1).padStart(3, '0') + '-' + stem + extension;
      submissions.push({version: 1, language, caption, date_label, location_label,
                        photo_name: file.name, photo_path: photoPath});
      entries.push({name: photoPath, data: new Uint8Array(await file.arrayBuffer())});
    }
    entries.unshift({name: 'manifest.json', data: new TextEncoder().encode(JSON.stringify({version: 3, submissions}))});
    const blob = makeZip(entries);
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    const name = submissions.length === 1 ? selected[0].file.name.replace(/\\.[^.]+$/, '') : 'photo-album-batch-' + Date.now();
    link.download = name + '.album-submission.zip';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    get('status').textContent = text.success;
  } catch (error) {
    get('status').textContent = text.error;
  } finally {
    busy = false;
    updateCount();
  }
});
updateCount();
</script>
</body>
</html>
"""


def make_form(language):
    if language == 'bilingual':
        labels = {key: value + ' / ' + COPY['zh-Hans'][key] for key, value in COPY['en'].items()}
        language_control = ('<label for="language">Language of your answers / 填写语言</label>'
                            '<select id="language"><option value="en">English</option>'
                            '<option value="zh-Hans">简体中文</option></select>')
        language_value = "get('language').value"
        html_language = 'en'
    else:
        labels = COPY[language]
        language_control = ''
        language_value = json.dumps(language)
        html_language = language
    replacements = {key.upper(): escape(value) for key, value in labels.items()}
    replacements.update(
        LANG=html_language, LANGUAGE_CONTROL=language_control, LANGUAGE_VALUE=language_value,
        MESSAGES=json.dumps({key: labels[key] for key in ('skipped', 'success', 'error', 'selected')},
                            ensure_ascii=False),
        MAX_PHOTO_BYTES=str(MAX_PHOTO_BYTES), MAX_PHOTOS=str(MAX_BATCH_PHOTOS),
        MAX_BATCH_PHOTO_BYTES=str(MAX_BATCH_PHOTO_BYTES),
    )
    result = TEMPLATE
    for key, value in replacements.items():
        result = result.replace('@@' + key + '@@', value)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verify checked-in forms match the generator')
    args = parser.parse_args()
    for language, filename in [('en', 'submit-photo.en.html'), ('zh-Hans', 'submit-photo.zh-Hans.html'),
                               ('bilingual', 'submit-photo.html')]:
        path = ROOT / 'intake' / filename
        result = make_form(language)
        if args.check:
            if path.read_text(encoding='utf-8') != result:
                parser.exit(1, f'Generated form is out of date: {filename}\n')
        else:
            path.write_text(result, encoding='utf-8')


if __name__ == '__main__':
    main()
