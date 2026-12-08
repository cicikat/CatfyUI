/* NOEMA creative-space front end (M01/M03/M04).
   Talks only to the server: /api/v1/* for domain data, legacy /api/* for the
   production workbench. localStorage holds ONLY the current-project UI
   preference; all business data lives in studio.sqlite via the API. */
const NOEMA_FIELDS = [['palette', '色板 / Palette'], ['core', '核心风格 / Core'], ['material', '材质 / Material'], ['light', '光影 / Light'], ['lens', '镜头 / Lens'], ['composition', '构图 / Composition'], ['motifs', '母题 / Motifs'], ['typography', '字体 / Typography'], ['negative', '禁用词 / Negative']];
const N = { projects: [], current: 'dream-archive', refs: [], components: [], styles: [], prompts: [], compiled: null };
window.NOEMA_READY = false;

async function v1(path, data) {
  const r = await fetch(path, data === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
  const v = await r.json();
  if (!r.ok) { const e = new Error(v.error || '请求失败'); e.code = v.code; throw e; }
  return v;
}
function nToast(msg, err) { if (typeof toast === 'function') toast(msg, !!err); }
function curProject() { return N.projects.find(p => p.slug === N.current) || N.projects[0]; }

async function noemaInit() {
  try {
    const out = await v1('/api/v1/projects');
    N.projects = out.projects;
    const saved = localStorage.getItem('noema-project');
    if (saved && N.projects.some(p => p.slug === saved)) N.current = saved;
    const sw = $('projectSwitch');
    sw.innerHTML = N.projects.map(p => `<option value="${esc(p.slug)}" ${p.slug === N.current ? 'selected' : ''}>${esc(p.name)}</option>`).join('');
    sw.onchange = () => { N.current = sw.value; localStorage.setItem('noema-project', N.current); syncProjectUI(); renderNoemaPage(currentPageName()); };
    syncProjectUI();
    await loadRefs();
    window.NOEMA_READY = true;
    renderOverview();
  } catch (e) { nToast('NOEMA 数据加载失败：' + e.message, true); }
}
function syncProjectUI() { const p = curProject(); if (p) { $('currentProjectName').textContent = p.name; const sw = $('projectSwitch'); if (sw) sw.value = p.slug; } }
function currentPageName() { const el = document.querySelector('.page:not(.hidden)'); return el ? el.id.replace('page-', '') : 'overview'; }

const _origGo = window.go;
window.go = function (name) { _origGo(name); renderNoemaPage(name); };
function renderNoemaPage(name) {
  if (name === 'overview') renderOverview();
  else if (name === 'refs') renderRefs();
  else if (name === 'style') renderStyle();
  else if (name === 'compose') renderCompose();
}

/* ---------------------------------------------------------------- overview */
async function loadRefs() {
  const out = await v1('/api/v1/references?project_id=' + encodeURIComponent(N.current));
  N.refs = out.references;
  const badge = $('refCount'); if (badge) badge.textContent = N.refs.length;
  return N.refs;
}
function refTile(r) {
  const media = r.file_id ? `<img src="/media/blob/${esc(r.file_id)}" alt="${esc(r.asset_title)}">` : `<div class="urlonly">URL 参考<br>${esc(r.source_url || '')}</div>`;
  const sw = (r.palette || []).filter(c => /^#[0-9a-f]{6}$/i.test(c)).slice(0, 4).map(c => `<i style="background:${esc(c)}"></i>`).join('');
  return `<button class="tile" data-ref="${esc(r.id)}"><div class="tile-img">${media}<span class="tag">${esc(r.category || '未分类')}</span></div><div class="tile-body"><b>${esc(r.asset_title)}</b><p>${esc(r.learn_what || '待标注学习点')}</p><div class="tile-foot"><span class="badge ${r.annotation_status === 'pending' ? 'pending' : ''}">${r.annotation_status === 'pending' ? '待标注' : '已确认'}</span><span class="swatches">${sw}</span></div></div></button>`;
}
function bindTiles(container) { container.querySelectorAll('[data-ref]').forEach(b => b.onclick = () => openRefDialog(b.dataset.ref)); }

async function renderOverview() {
  const p = curProject(); if (!p) return;
  $('ovTitle').textContent = p.name;
  $('ovBrief').textContent = p.brief || '从一张参考图，到一个可交付的创意世界。';
  let jobs = [];
  try { const st = await api('/api/state'); jobs = st.jobs.filter(j => (j.project_id || null) === p.id || (j.project_id || null) === p.slug); } catch (e) { /* overview stays useful offline */ }
  const styles = await v1('/api/v1/styles?project_id=' + encodeURIComponent(N.current)).catch(() => ({ styles: [] }));
  const prompts = await v1('/api/v1/prompts?project_id=' + encodeURIComponent(N.current)).catch(() => ({ prompts: [] }));
  const pending = N.refs.filter(r => r.annotation_status === 'pending').length;
  $('ovStats').innerHTML = [[N.refs.length, '参考图（待标注 ' + pending + '）'], [styles.styles.length, '风格圣经版本'], [prompts.prompts.length, '提示词版本'], [jobs.length, '本项目生成任务']].map(([n, t]) => `<div class="ov-stat"><b>${n}</b><span>${t}</span></div>`).join('');
  $('ovSteps').innerHTML = [['refs', '灵感收集', N.refs.length + ' 张参考'], ['style', '风格定义', styles.styles.length ? '当前 v' + styles.styles[styles.styles.length - 1].version_no : '尚未保存'], ['compose', '提示词编译', prompts.prompts.length + ' 条版本'], ['create', '生成工作台', 'H3 / Wan 原队列'], ['gallery', '资产与交付', jobs.filter(j => j.status === 'completed').length + ' 条已完成']].map(([pg, t, s]) => `<button class="step" data-go2="${pg}"><span class="n">→</span><b>${t}</b><small>${s}</small></button>`).join('');
  $('ovSteps').querySelectorAll('[data-go2]').forEach(b => b.onclick = () => go(b.dataset.go2));
  $('ovRefs').innerHTML = N.refs.length ? N.refs.slice(0, 4).map(refTile).join('') : '<div class="empty">暂无参考，去灵感档案添加第一张。</div>';
  bindTiles($('ovRefs'));
}

/* -------------------------------------------------------------------- refs */
async function renderRefs() {
  await loadRefs();
  const q = ($('refSearch').value || '').toLowerCase();
  const list = N.refs.filter(r => !q || [r.asset_title, r.learn_what, r.category, (r.tags || []).join(' ')].join(' ').toLowerCase().includes(q));
  const pending = N.refs.filter(r => r.annotation_status === 'pending').length;
  $('refSummary').textContent = `共 ${N.refs.length} 张 · 待标注 ${pending} · 已确认 ${N.refs.length - pending}`;
  $('refGallery').innerHTML = list.length ? list.map(refTile).join('') : '<div class="empty">暂无参考，上传一张图片开始积累。</div>';
  bindTiles($('refGallery'));
}
$('refSearch').addEventListener('input', () => renderRefs());
$('refUpload').onclick = () => {
  const input = document.createElement('input');
  input.type = 'file'; input.accept = 'image/png,image/jpeg,image/webp,image/bmp,image/gif';
  input.onchange = async () => {
    const f = input.files[0]; if (!f) return;
    try {
      const qs = new URLSearchParams({ name: f.name, project_id: N.current });
      const r = await fetch('/api/v1/references/upload?' + qs, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: f });
      const v = await r.json(); if (!r.ok) throw new Error(v.error || '上传失败');
      nToast(v.deduplicated ? '图片已存在（内容去重），已登记新参考' : '参考已上传，待标注学习点');
      await renderRefs();
    } catch (e) { nToast(e.message, true); }
  };
  input.click();
};
$('refUrlAdd').onclick = () => openRefDialog(null, true);

function refFormHTML(r, urlOnly) {
  const rights = [['unknown', '未知'], ['reference_only', '仅参考'], ['own', '自有'], ['licensed', '已授权'], ['public_domain', '公有领域']];
  return `${urlOnly ? '' : (r && r.file_id ? `<div class="tile-img" style="aspect-ratio:2.4;border-radius:8px;margin-bottom:14px"><img src="/media/blob/${esc(r.file_id)}"></div>` : '')}
  <label class="field"><span>参考名称</span><input id="rf-title" value="${esc(r ? r.asset_title : '')}"></label>
  ${urlOnly ? '<label class="field"><span>来源链接（必填）</span><input id="rf-source" value=""></label>' : `<label class="field"><span>来源链接</span><input id="rf-source" value="${esc(r ? r.source_url : '')}"></label>`}
  <label class="field"><span>我想从它学到什么（learn_what）</span><textarea id="rf-learn" rows="3">${esc(r ? r.learn_what : '')}</textarea></label>
  <div class="wide-split"><div>
  <label class="field"><span>分类</span><input id="rf-category" value="${esc(r ? r.category : '')}" placeholder="空间 / 光线 / 材质 / 镜头 / 构图 / 色彩"></label>
  <label class="field"><span>作者</span><input id="rf-creator" value="${esc(r ? r.creator : '')}"></label>
  <label class="field"><span>授权状态</span><select id="rf-rights">${rights.map(([v, t]) => `<option value="${v}" ${r && r.rights_status === v ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
  </div><div>
  <label class="field"><span>标签（逗号分隔）</span><input id="rf-tags" value="${esc(r ? (r.tags || []).join(', ') : '')}"></label>
  <label class="field"><span>色板 HEX（逗号分隔）</span><input id="rf-palette" value="${esc(r ? (r.palette || []).join(', ') : '')}"></label>
  <label class="field"><span>备注</span><input id="rf-notes" value="${esc(r ? r.notes : '')}"></label>
  </div></div>
  <div class="actions"><button class="primary" id="rf-save">保存参考</button>${r ? '<button class="secondary" id="rf-delete">删除</button>' : ''}</div>
  ${r ? `<div class="section-head"><h2>提炼审美组件</h2></div>
  <label class="field"><span>组件类型</span><select id="cf-kind">${NOEMA_FIELDS.map(([k, t]) => `<option value="${k}">${t}</option>`).join('')}</select></label>
  <label class="field"><span>组件名称</span><input id="cf-name" placeholder="如：粉雾漫射光"></label>
  <label class="field"><span>组件内容（提示词片段）</span><textarea id="cf-content" rows="2"></textarea></label>
  <button class="secondary" id="cf-create">提炼为公共组件</button>` : ''}`;
}
function openRefDialog(id, urlOnly = false) {
  const r = id ? N.refs.find(x => x.id === id) : null;
  $('refDialogTitle').textContent = r ? '参考详情' : (urlOnly ? '添加 URL 参考' : '添加参考');
  $('refDialogMeta').textContent = r ? `revision ${r.revision} · ${r.annotation_status === 'pending' ? '待标注' : '已确认'} · 授权 ${r.rights_status}` : '';
  $('refDialogBody').innerHTML = refFormHTML(r, urlOnly);
  $('refDialog').showModal();
  $('rf-save').onclick = async () => {
    try {
      const fields = { title: $('rf-title').value, source_url: $('rf-source').value, learn_what: $('rf-learn').value, category: $('rf-category').value, creator: $('rf-creator').value, rights_status: $('rf-rights').value, tags: $('rf-tags').value.split(',').map(s => s.trim()).filter(Boolean), palette: $('rf-palette').value.split(',').map(s => s.trim()).filter(Boolean), notes: $('rf-notes').value };
      if (r) { await v1('/api/v1/references/update', { id: r.id, revision: r.revision, fields }); nToast('参考已保存'); }
      else { await v1('/api/v1/references/url', { project_id: N.current, ...fields }); nToast('URL 参考已登记（无图片文件）'); }
      $('refDialog').close(); await renderRefs(); renderOverview();
    } catch (e) { nToast(e.code === 'revision_conflict' ? '版本冲突：请关闭后重新打开再保存' : e.message, true); }
  };
  const del = $('rf-delete');
  if (del) del.onclick = async () => { try { await v1('/api/v1/references/delete', { id: r.id }); $('refDialog').close(); await renderRefs(); nToast('参考已删除'); } catch (e) { nToast(e.message, true); } };
  const cf = $('cf-create');
  if (cf) cf.onclick = async () => {
    try {
      if (!$('cf-name').value.trim() || !$('cf-content').value.trim()) throw new Error('组件名称与内容必填');
      await v1('/api/v1/components', { kind: $('cf-kind').value, name: $('cf-name').value, content: $('cf-content').value, source_reference_ids: [r.id] });
      nToast('组件已提炼，可在风格圣经中跨项目引用');
    } catch (e) { nToast(e.message, true); }
  };
}
document.querySelectorAll('[data-close="refDialog"]').forEach(b => b.onclick = () => $('refDialog').close());

/* ------------------------------------------------------------------- style */
async function renderStyle() {
  const [compOut, styleOut] = await Promise.all([v1('/api/v1/components'), v1('/api/v1/styles?project_id=' + encodeURIComponent(N.current))]);
  N.components = compOut.components; N.styles = styleOut.styles;
  const cur = N.styles[N.styles.length - 1];
  const specOf = f => (cur && cur.fields[f]) || {};
  const srcOf = f => (cur && cur.field_sources[f]) || 'empty';
  $('styleFields').innerHTML = NOEMA_FIELDS.map(([f, label]) => {
    const spec = specOf(f);
    const comps = N.components.filter(c => c.kind === f);
    const selId = srcOf(f).startsWith('component:') ? srcOf(f).slice(10) : (spec.component_version_id || '');
    return `<div class="style-field"><h4>${label} <small>来源：${esc(srcOf(f))}</small></h4>
    <label class="field"><span>项目覆盖（填写则优先于组件）</span><textarea id="sf-v-${f}" rows="2">${esc(spec.value || '')}</textarea></label>
    <label class="field"><span>引用公共组件版本</span><select id="sf-c-${f}"><option value="">不引用</option>${comps.map(c => `<option value="${esc(c.current_version_id)}" ${selId === c.current_version_id ? 'selected' : ''}>${esc(c.name)} · v${c.current_version ? c.current_version.version_no : '?'}</option>`).join('')}</select></label>
    <label><input type="checkbox" id="sf-x-${f}" ${srcOf(f) === 'cleared' ? 'checked' : ''}> 显式清空（压过组件与默认）</label></div>`;
  }).join('');
  $('styleResolved').innerHTML = cur ? NOEMA_FIELDS.map(([f, label]) => `<div class="kv-row"><span class="k">${label}</span><span>${esc(cur.resolved[f] || '—')}</span><span class="src-tag">${esc(cur.field_sources[f] || '')}</span></div>`).join('') : '<div class="empty">尚未保存风格版本。</div>';
  $('styleVersions').innerHTML = N.styles.length ? `<div class="toolbar"><select id="diffFrom">${N.styles.map(s => `<option value="${esc(s.id)}">v${s.version_no}</option>`).join('')}</select><span>→</span><select id="diffTo">${N.styles.map(s => `<option value="${esc(s.id)}" ${s === cur ? 'selected' : ''}>v${s.version_no}</option>`).join('')}</select><button class="secondary" id="diffBtn">查看升级差异</button></div>` + N.styles.map(s => `<div class="kv-row"><span class="k">v${s.version_no}</span><span>${esc(s.created_at)}</span></div>`).join('') : '<span class="hint">暂无版本</span>';
  const db = $('diffBtn');
  if (db) db.onclick = async () => {
    const d = await v1(`/api/v1/styles/diff?from=${$('diffFrom').value}&to=${$('diffTo').value}`);
    const keys = Object.keys(d.fields);
    $('styleDiff').innerHTML = keys.length ? keys.map(f => `<div class="kv-row"><span class="k">${f}</span><span><span class="diff-from">${esc(d.fields[f].from || '—')}</span> → <span class="diff-to">${esc(d.fields[f].to || '—')}</span></span></div>`).join('') : '<span class="hint">两版本解析结果无差异</span>';
  };
  $('componentList').innerHTML = N.components.length ? N.components.map(c => `<div class="style-field"><h4>${esc(c.name)} <small>${esc(c.kind)} · 当前 v${c.current_version ? c.current_version.version_no : '?'} · 来源参考 ${c.current_version ? c.current_version.source_reference_ids.length : 0}</small></h4><p class="hint">${esc(c.current_version ? c.current_version.content : '')}</p><label class="field"><span>新版本内容</span><textarea id="cv-${c.id}" rows="2"></textarea></label><button class="secondary" data-compver="${esc(c.id)}">保存为新版本（旧版本不变）</button></div>`).join('') : '<div class="empty">暂无组件。在灵感档案中打开参考即可提炼。</div>';
  $('componentList').querySelectorAll('[data-compver]').forEach(b => b.onclick = async () => {
    const content = $('cv-' + b.dataset.compver).value.trim();
    if (!content) return nToast('先填写新版本内容', true);
    try { await v1('/api/v1/components/version', { component_id: b.dataset.compver, content }); nToast('组件新版本已保存'); renderStyle(); } catch (e) { nToast(e.message, true); }
  });
}
$('styleSave').onclick = async () => {
  const fields = {};
  NOEMA_FIELDS.forEach(([f]) => {
    const v = $('sf-v-' + f).value.trim(), c = $('sf-c-' + f).value, x = $('sf-x-' + f).checked;
    if (x) fields[f] = { cleared: true };
    else if (v) fields[f] = { value: v };
    else if (c) fields[f] = { component_version_id: c };
  });
  try { const s = await v1('/api/v1/styles', { project_id: N.current, fields }); nToast('风格圣经 v' + s.version_no + ' 已保存（不可变版本）'); renderStyle(); } catch (e) { nToast(e.message, true); }
};

/* ----------------------------------------------------------------- compose */
function renderCompose() {
  if (!$('cpFields').dataset.ready) {
    $('cpFields').innerHTML = NOEMA_FIELDS.map(([f, label]) => `<label style="display:flex;gap:8px;margin:8px 0"><input type="checkbox" id="cpf-${f}" checked><span>${label}</span></label>`).join('');
    $('cpFields').dataset.ready = '1';
  }
  v1('/api/v1/prompts?project_id=' + encodeURIComponent(N.current)).then(out => {
    N.prompts = out.prompts;
    $('cpHistory').innerHTML = N.prompts.length ? N.prompts.slice().reverse().map(p => `<div class="kv-row"><span class="k">${esc(p.purpose)} · ${esc(p.created_at.slice(0, 10))}</span><span>${esc(p.positive.slice(0, 80))}…</span><button class="secondary" data-load-prompt="${esc(p.id)}">载入</button></div>`).join('') : '<span class="hint">尚无保存的提示词版本。</span>';
    $('cpHistory').querySelectorAll('[data-load-prompt]').forEach(b => b.onclick = () => {
      const p = N.prompts.find(x => x.id === b.dataset.loadPrompt);
      if (p) showCompiled(p);
    });
  }).catch(e => nToast(e.message, true));
}
function showCompiled(p) {
  N.compiled = p;
  $('cpPositive').textContent = p.positive || '（空）';
  $('cpNegative').textContent = p.negative || '—';
  const w = (p.source_snapshot && p.source_snapshot.warnings) || [];
  $('cpWarnings').textContent = w.length ? '⚠ ' + w.join('；') : '';
  $('cpSend').disabled = false;
}
$('cpCompile').onclick = async () => {
  const selected = NOEMA_FIELDS.map(([f]) => f).filter(f => $('cpf-' + f).checked);
  try {
    const p = await v1('/api/v1/prompts/compile', { project_id: N.current, purpose: $('cpPurpose').value, subject: $('cpSubject').value, selected_fields: selected });
    showCompiled(p); nToast('已编译并保存为提示词版本'); renderCompose();
  } catch (e) { nToast(e.message, true); }
};
$('cpCopy').onclick = async () => { if (N.compiled) { try { await navigator.clipboard.writeText(N.compiled.positive); nToast('已复制'); } catch (e) { nToast('复制失败，请手动选择文本', true); } } };
$('cpSend').onclick = () => {
  if (!N.compiled) return;
  $('prompt').value = N.compiled.positive;
  $('negative').value = N.compiled.negative || '';
  window.NOEMA_CONTEXT = { project_id: N.current, prompt_version_id: N.compiled.id };
  go('create');
  nToast('已带入生成工作台：入队将锁定项目与提示词版本');
};

noemaInit();
