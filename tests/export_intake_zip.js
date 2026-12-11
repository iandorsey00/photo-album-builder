// Execute the standalone intake form's real drop and submission event handlers.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const {Blob} = require('node:buffer');

async function exportForm(form, language, directory) {
  const html = fs.readFileSync(form, 'utf8');
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const cards = [], handlers = new Map();
  let exported, downloadName;
  function element() {
    return {
      value: '', textContent: '', disabled: false,
      addEventListener(name, handler) { handlers.set(this.id + ':' + name, handler); },
      classList: {add() {}, remove() {}}
    };
  }
  function card() {
    const nodes = Object.fromEntries(['img', '.filename', '.remove', '.caption', '.date', '.location']
      .map(key => [key, element()]));
    return {querySelector: key => nodes[key], remove() {}};
  }
  const nodes = Object.fromEntries(['photo', 'cards', 'photo-card', 'count', 'download',
    'status', 'drop-zone', 'submission', 'language']
    .map(id => [id, Object.assign(element(), {id})]));
  nodes.language.value = language;
  nodes['photo-card'].content = {firstElementChild: {cloneNode: card}};
  nodes.cards.appendChild = item => cards.push(item);
  const files = ['01.png', '02.png'].map((original, index) => {
    const data = fs.readFileSync(path.join(directory, 'images', original));
    return {
      name: (language === 'en' ? 'Synthetic photo ' : '测试照片 ') + (index + 1) + '.png',
      size: data.length, arrayBuffer: async () => Uint8Array.from(data).buffer
    };
  });
  const document = {
    getElementById: id => nodes[id],
    createElement: () => ({click() { downloadName = this.download; }, remove() {}}),
    body: {appendChild() {}}
  };
  vm.runInNewContext(script, {
    document, TextEncoder, Blob, setTimeout() {},
    URL: {createObjectURL(value) { if (value instanceof Blob) exported = value; return 'blob:example'; },
          revokeObjectURL() {}}
  });
  handlers.get('drop-zone:drop')({preventDefault() {}, dataTransfer: {files}});
  assert.equal(cards.length, 2);
  for (let i = 0; i < cards.length; i++) {
    cards[i].querySelector('.caption').value = language === 'en' ? 'Synthetic photo ' + (i + 1) : '测试照片 ' + (i + 1);
    cards[i].querySelector('.date').value = '2020-01-0' + (i + 1);
    cards[i].querySelector('.location').value = language === 'en' ? 'Test location' : '测试地点';
  }
  await handlers.get('submission:submit')({preventDefault() {}});
  assert(exported);
  assert(downloadName.endsWith('.album-submission.zip'));
  fs.writeFileSync(path.join(directory, path.basename(form) + '.zip'), Buffer.from(await exported.arrayBuffer()));
}

const directory = process.argv[2];
(async () => {
  for (const [form, language] of [['submit-photo.en.html', 'en'],
    ['submit-photo.zh-Hans.html', 'zh-Hans'], ['submit-photo.html', 'zh-Hans']]) {
    await exportForm(path.join('intake', form), language, directory);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
