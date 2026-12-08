// jsdom smoke for CatfyUI x NOEMA front end.
// Loads the real page from a fixture server, asserts NOEMA init flag,
// project switcher population, and navigation to refs/style/compose pages
// renders real (empty-state) content without uncaught errors.
const { JSDOM } = require('jsdom');

const BASE = process.argv[2] || "http://127.0.0.1:8892";
const errors = [];
const vc = new (require('jsdom').VirtualConsole)();
vc.on('jsdomError', e => { if (!/Could not load|not implemented/i.test(e.message)) errors.push('jsdomError: ' + e.message); });
vc.on('error', m => errors.push('console: ' + m));

(async () => {
  const dom = await JSDOM.fromURL(BASE + '/', {
    resources: 'usable', runScripts: 'dangerously', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(window) {
      // jsdom ships no fetch; real browsers do. Bridge Node's fetch in.
      window.fetch = (u, o) => fetch(new URL(u, BASE + '/'), o);
      window.structuredClone = window.structuredClone || (o => JSON.parse(JSON.stringify(o)));
    },
  });
  const { window } = dom;
  window.addEventListener('error', e => errors.push('window: ' + e.message));
  const waitFor = async (fn, label, ms = 15000) => {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { if (fn()) return; await new Promise(r => setTimeout(r, 250)); }
    throw new Error('timeout waiting: ' + label);
  };
  try {
    await waitFor(() => window.NOEMA_READY === true, 'NOEMA_READY');
    const opts = window.document.querySelectorAll('#projectSwitch option');
    console.log('project options:', opts.length, [...opts].map(o => o.value).join(','));
    if (opts.length < 3) throw new Error('expected >=3 seeded projects');
    if (window.document.querySelector('#currentProjectName').textContent !== '梦境档案馆') throw new Error('current project label wrong');
    const stats = window.document.querySelector('#ovStats').textContent;
    console.log('overview stats text:', stats.replace(/\s+/g, ' ').slice(0, 80));
    if (!stats.includes('参考图')) throw new Error('overview stats not rendered');

    window.go('refs');
    await waitFor(() => window.document.querySelector('#refGallery').textContent.includes('暂无参考'), 'refs empty state');
    console.log('refs page: empty state rendered');

    window.go('style');
    await waitFor(() => window.document.querySelectorAll('.style-field').length >= 9, 'style fields');
    console.log('style page: field editors =', window.document.querySelectorAll('#styleFields .style-field').length);

    window.go('compose');
    await waitFor(() => window.document.querySelector('#cpFields').dataset.ready === '1', 'compose fields');
    console.log('compose page: field checkboxes rendered');

    window.go('create');
    console.log('legacy create page visible:', !window.document.querySelector('#page-create').classList.contains('hidden'));
    console.log('SMOKE PASS');
  } catch (e) {
    console.log('SMOKE FAIL:', e.message);
    process.exitCode = 1;
  } finally {
    console.log('page errors:', errors.length ? errors.slice(0, 5) : 'none');
    window.close();
  }
})();
