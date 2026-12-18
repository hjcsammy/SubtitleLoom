/* SubtitleLoom front-end */
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const S = {
  cfg: null,
  models: [],
  info: null,
  path: '',
  cues: [],
  sel: new Set(),
  active: -1,
  filter: 'all',
  q: '',
  loop: false,
  loopIndex: -1,
  follow: true,
  captionMode: 'both',
  undo: [],
  redo: [],
  dirty: false,
  partial: false,
  job: null,
  rows: new Map(),
};

/* ------------------------------------------------------------ 主题 / 语言
   主题在 theme.js（localStorage + 跟随系统），文案在 i18n.js（后端 /api/text 下发），
   这里只负责把设置面板的选择同步过去。 */

const LANG_KEY = 'ssub.lang';
const PREF = {
  speed: 'ssub.speed',
  volume: 'ssub.volume',
  muted: 'ssub.muted',
  caption: 'ssub.captionMode',
  follow: 'ssub.follow',
};

function readPref(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v;
  } catch {
    return fallback;
  }
}

function writePref(key, value) {
  try { localStorage.setItem(key, String(value)); } catch { /* private mode */ }
}
const DOCX_FONT_EN = {
  '微软雅黑': 'Microsoft YaHei',
  '宋体': 'SimSun',
  '黑体': 'SimHei',
  '楷体': 'KaiTi',
  '仿宋': 'FangSong',
};

function docxFontForDisplay(font) {
  if (I18n.language !== 'en') return font;
  return DOCX_FONT_EN[font] || font;
}

function readLang() {
  try {
    return localStorage.getItem(LANG_KEY) || 'zh-Hans';
  } catch {
    return 'zh-Hans';
  }
}

/** 切语言：重新拉文案包，重绘依赖文案的动态区域。 */
async function switchLanguage(lang) {
  try { localStorage.setItem(LANG_KEY, lang); } catch { /* 记不住也不影响本次 */ }
  try {
    await I18n.load(lang);
  } catch (e) {
    console.error('i18n load failed', e);
    return;
  }
  renderLanguageOptions();
  renderCues();
  stats();
  updateExportPreview();
  if (S.app) renderAbout();
  if (S.models && S.models.length) renderModels();
}

/** 语言下拉按后端下发的 languages 生成（加语言只要加 locales/*.json，这里不用动）。 */
function renderLanguageOptions() {
  const sel = $('#cfgLangUI');
  if (!sel) return;
  const langs = (I18n.languages && I18n.languages.length)
    ? I18n.languages
    : [{ code: 'zh-Hans', name: '简体中文' }, { code: 'en', name: 'English' }];
  sel.innerHTML = '';
  for (const item of langs) {
    const o = document.createElement('option');
    o.value = item.code;
    o.textContent = t('localeName.' + item.code, item.name || item.code);
    o.title = item.code;
    sel.appendChild(o);
  }
  sel.value = I18n.language;
}

/* ------------------------------------------------------------------ helpers */

function fmt(t, sep = '.') {
  t = Math.max(0, Number(t) || 0);
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = Math.floor(t % 60);
  const ms = Math.round((t - Math.floor(t)) * 1000);
  const p = (n, w = 2) => String(n).padStart(w, '0');
  return `${p(h)}:${p(m)}:${p(s)}${sep}${p(ms, 3)}`;
}

function fmtShort(t) {
  const m = Math.floor(t / 60), s = Math.floor(t % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

function fmtClock(t) {
  t = Math.max(0, Number(t) || 0);
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = Math.floor(t % 60);
  const p = n => String(n).padStart(2, '0');
  return h > 0 ? `${h}:${p(m)}:${p(s)}` : `${p(m)}:${p(s)}`;
}

function parseTime(text) {
  text = String(text || '').trim().replace(',', '.');
  if (!text) return NaN;
  if (/^\d+(\.\d+)?$/.test(text)) return parseFloat(text);
  const m = text.match(/^(\d+):(\d+)(?::(\d+))?(?:\.(\d+))?$/);
  if (!m) return NaN;
  let h = 0, mi = 0, s = 0, frac = 0;
  if (m[3] !== undefined) { h = +m[1]; mi = +m[2]; s = +m[3]; }
  else { mi = +m[1]; s = +m[2]; }
  frac = m[4] ? +('0.' + m[4]) : 0;
  return h * 3600 + mi * 60 + s + frac;
}

async function api(path, body) {
  const headers = { 'X-UI-Lang': I18n.language };
  const opt = { headers };
  if (body !== undefined) {
    opt.method = 'POST';
    headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { data = { ok: false, error: t('toast.serverNoResponse') }; }
  if (!r.ok && data && !data.error) data.error = 'HTTP ' + r.status;
  return data;
}

function toast(msg, kind = '') {
  const el = document.createElement('div');
  el.className = 'toast' + (kind ? ' ' + kind : '');
  el.textContent = msg;
  $('#toasts').appendChild(el);
  const ttl = kind === 'err' ? 6000 : 3200;
  setTimeout(() => el.classList.add('leaving'), ttl);
  setTimeout(() => el.remove(), ttl + 260);
}

/* ------------------------------------------------------------- animations */

const MODAL_CLOSE_MS = 180;

function openModal(mask) {
  if (!mask) return;
  if (mask._closeTimer) { clearTimeout(mask._closeTimer); mask._closeTimer = null; }
  mask.classList.remove('closing');
  mask.classList.add('show');
}

function closeModal(mask, afterClose) {
  if (!mask || !mask.classList.contains('show')) { if (afterClose) afterClose(); return; }
  if (mask.classList.contains('closing')) return;
  mask.classList.add('closing');
  mask._closeTimer = setTimeout(() => {
    mask._closeTimer = null;
    mask.classList.remove('show', 'closing');
    if (afterClose) afterClose();
  }, MODAL_CLOSE_MS);
}

// Pointer ripple for every button (delegated, so dynamically created buttons work too).
document.addEventListener('pointerdown', (e) => {
  const target = e.target;
  const btn = target && target.closest ? target.closest('button') : null;
  if (!btn || btn.disabled) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const rect = btn.getBoundingClientRect();
  const size = Math.max(rect.width, rect.height) * 1.8;
  if (!size) return;
  const ripple = document.createElement('span');
  ripple.className = 'ripple';
  ripple.setAttribute('aria-hidden', 'true');
  ripple.style.width = ripple.style.height = size + 'px';
  ripple.style.left = (e.clientX - rect.left - size / 2) + 'px';
  ripple.style.top = (e.clientY - rect.top - size / 2) + 'px';
  btn.appendChild(ripple);
  ripple.addEventListener('animationend', () => ripple.remove(), { once: true });
  setTimeout(() => ripple.remove(), 800);
});

function setStatus(msg) { $('#sbMsg').textContent = msg; }

function stats() {
  const cues = S.cues;
  const chars = cues.reduce((n, c) => n + (c.text || '').length, 0);
  const low = cues.filter(c => isLow(c)).length;
  const dur = cues.length ? cues[cues.length - 1].end : 0;
  $('#stCount').textContent = cues.length;
  $('#stChars').textContent = chars;
  $('#stLow').textContent = low;
  $('#stDur').textContent = fmtShort(dur);
  if (window.SLTimeline) SLTimeline.schedule();
}

function isLow(c) {
  return (c.conf !== undefined && c.conf !== null && c.conf < -0.75) || (c.end - c.start) < 0.35;
}

/* ----------------------------------------------------------- find / replace */

function _escapeRegExp(s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function findSpec() {
  const raw = $('#findText').value;
  const literal = !$('#findRegex').checked;
  return {
    raw,
    literal,
    source: literal ? _escapeRegExp(raw) : raw,
    flags: 'g' + ($('#findCase').checked ? '' : 'i'),
    replacement: $('#replaceText').value,
    scope: $('#findScope').value,
    field: $('#findField').value,
  };
}

function findScopeIndices(scope) {
  if (scope === 'sel') return [...S.sel].filter(i => S.cues[i]).sort((a, b) => a - b);
  if (scope === 'cur') return (S.active >= 0 && S.cues[S.active]) ? [S.active] : [];
  return S.cues.map((_, i) => i);
}

function _findFields(field) {
  return field === 'text' || field === 'text2' ? [field] : ['text', 'text2'];
}

function findPreview() {
  const out = $('#findPreview');
  if (!out) return;
  const spec = findSpec();
  if (!spec.raw) { out.textContent = ''; return; }
  try { new RegExp(spec.source, spec.flags); }
  catch (e) { out.textContent = t('find.badRegex'); return; }
  const fields = _findFields(spec.field);
  let cues = 0;
  let total = 0;
  for (const i of findScopeIndices(spec.scope)) {
    const cue = S.cues[i];
    let hit = false;
    for (const f of fields) {
      const s = String(cue[f] || '');
      if (!s) continue;
      const m = s.match(new RegExp(spec.source, spec.flags));
      if (m) { hit = true; total += m.length; }
    }
    if (hit) cues++;
  }
  out.textContent = t('find.preview', null, { n: cues, m: total });
}

function openFind() {
  if (!S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  const q = $('#search').value.trim();
  if (q) $('#findText').value = q;
  $('#replaceText').value = '';
  $('#findScope').value = 'all';
  $('#findField').value = 'both';
  $('#findCase').checked = false;
  $('#findRegex').checked = false;
  findPreview();
  openModal($('#mFind'));
  setTimeout(() => {
    const el = $('#findText');
    el.focus();
    el.select();
  }, 30);
}

function applyFindReplace() {
  if (!S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  const spec = findSpec();
  if (!spec.raw) { toast(t('find.needText'), 'err'); return; }
  if (spec.scope === 'sel' && !S.sel.size) { toast(t('find.needSel'), 'err'); return; }
  if (spec.scope === 'cur' && S.active < 0) { toast(t('find.needCur'), 'err'); return; }
  try { new RegExp(spec.source, spec.flags); }
  catch (e) { toast(t('find.badRegex'), 'err'); return; }
  const fields = _findFields(spec.field);
  const changes = [];
  let total = 0;
  for (const i of findScopeIndices(spec.scope)) {
    const cue = S.cues[i];
    const edits = {};
    let hit = false;
    for (const f of fields) {
      const s = String(cue[f] || '');
      if (!s) continue;
      const re = new RegExp(spec.source, spec.flags);
      const matches = s.match(re);
      if (!matches || !matches.length) continue;
      const next = spec.literal
        ? s.replace(new RegExp(spec.source, spec.flags), () => spec.replacement)
        : s.replace(new RegExp(spec.source, spec.flags), spec.replacement);
      if (next === s) continue;
      hit = true;
      total += matches.length;
      edits[f] = (f === 'text2' && !next) ? null : next;
    }
    if (hit) changes.push({ cue, edits });
  }
  if (!changes.length) { toast(t('find.noMatch'), 'err'); return; }
  snapshot();
  for (const item of changes) {
    for (const f of Object.keys(item.edits)) {
      if (item.edits[f] === null) delete item.cue[f];
      else {
        item.cue[f] = item.edits[f];
        if (f === 'text') item.cue.edited = true;
        if (f === 'text' || f === 'text2') item.cue.locked = true;
      }
    }
  }
  renderCues(); stats(); markDirty();
  closeModal($('#mFind'));
  toast(t('toast.replaced', null, { n: changes.length, m: total }), 'ok');
  setStatus(t('toast.replaced', null, { n: changes.length, m: total }));
}

/* ---------------------------------------------------------------------- QC */

const QC = {
  minDuration: 0.8,
  fastCps: 18,
  lineWidth: 24,
};

function qcDisplayWidth(line) {
  let width = 0;
  for (const ch of line) {
    width += /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60]/.test(ch) ? 1 : 0.55;
  }
  return width;
}

function qcIssues(c, prev, bilingual) {
  const issues = [];
  if (isLow(c)) issues.push({ key: 'low', label: t('qc.issue.low') });
  const dur = c.end - c.start;
  if (dur < QC.minDuration - 0.001) {
    issues.push({ key: 'short', label: t('qc.issue.short', null, { dur: dur.toFixed(1) }) });
  }
  const text = String(c.text || '');
  if (dur > 0) {
    const chars = [...text.replace(/\s+/g, ' ').trim()].length;
    const cps = chars / dur;
    if (cps > QC.fastCps) {
      issues.push({ key: 'fast', label: t('qc.issue.fast', null, { cps: Math.round(cps) }) });
    }
  }
  let longLine = false;
  for (const line of text.split(/\r?\n/)) {
    const clean = line.trim();
    if (clean && qcDisplayWidth(clean) > QC.lineWidth) { longLine = true; break; }
  }
  if (longLine) issues.push({ key: 'line', label: t('qc.issue.line') });
  if (prev && c.start < prev.end - 0.05) issues.push({ key: 'overlap', label: t('qc.issue.overlap') });
  if (bilingual && !String(c.text2 || '').trim()) {
    issues.push({ key: 'missing', label: t('qc.issue.missing') });
  }
  return issues;
}

function qcAnalyze() {
  const cues = S.cues;
  const bilingual = cues.some(c => String(c.text2 || '').trim());
  const items = [];
  cues.forEach((c, i) => {
    const issues = qcIssues(c, i > 0 ? cues[i - 1] : null, bilingual);
    if (issues.length) items.push({ index: i, cue: c, issues });
  });
  return { items, bilingual };
}

function updateQCBadge() {
  const btn = $('#btnQC');
  const badge = $('#qcBadge');
  if (!btn || !badge) return;
  const n = qcAnalyze().items.length;
  badge.textContent = String(n);
  badge.hidden = n === 0;
  btn.classList.toggle('has-issues', n > 0);
}

function openQC() {
  renderQC();
  openModal($('#mQC'));
}

function renderQC() {
  if (!$('#qcList')) return;
  const items = qcAnalyze().items;
  $('#qcSummary').textContent = t('qc.summary', null, { n: S.cues.length, m: items.length });
  const list = $('#qcList');
  list.textContent = '';
  $('#qcFix').disabled = items.length === 0;
  if (!items.length) {
    const empty = document.createElement('div');
    empty.className = 'hint qc-empty';
    empty.textContent = t('qc.ok');
    list.appendChild(empty);
    return;
  }
  const frag = document.createDocumentFragment();
  for (const item of items) {
    const row = document.createElement('div');
    row.className = 'qc-item';
    const time = document.createElement('button');
    time.className = 'qc-time';
    time.textContent = fmt(item.cue.start).slice(0, 12);
    time.title = t('qc.jump');
    const text = document.createElement('span');
    text.className = 'qc-text';
    text.textContent = item.cue.text || item.cue.text2 || '—';
    const tags = document.createElement('span');
    tags.className = 'qc-tags';
    for (const issue of item.issues) {
      const tag = document.createElement('span');
      tag.className = 'qc-tag';
      tag.textContent = issue.label;
      tags.appendChild(tag);
    }
    const jump = document.createElement('button');
    jump.className = 'sm qc-jump';
    jump.textContent = t('qc.jump');
    const go = () => {
      closeModal($('#mQC'));
      selectCue(item.index);
    };
    time.addEventListener('click', go);
    jump.addEventListener('click', go);
    row.append(time, text, tags, jump);
    frag.appendChild(row);
  }
  list.appendChild(frag);
}

function qcAutoFix() {
  const cues = S.cues;
  const mediaDur = Number(S.info?.duration) || 0;
  const needs = cues.some((c, i) =>
    (i > 0 && c.start < cues[i - 1].end - 0.02) || (c.end - c.start < QC.minDuration - 0.001));
  if (!needs) { toast(t('qc.nothingToFix')); return; }
  const activeCue = S.active >= 0 ? cues[S.active] : null;
  const undoBefore = S.undo.slice();
  const redoBefore = S.redo.slice();
  const before = JSON.stringify(cues);
  snapshot();
  S._lastHit = undefined;
  sortCues();
  for (let i = 0; i < S.cues.length; i++) {
    const c = S.cues[i];
    if (c.end - c.start >= QC.minDuration - 0.001) continue;
    const cap = i + 1 < S.cues.length ? S.cues[i + 1].start : (mediaDur > 0 ? mediaDur : c.start + QC.minDuration);
    const nextEnd = Math.min(cap, c.start + QC.minDuration);
    if (nextEnd > c.end + 0.001) c.end = Math.round(nextEnd * 1000) / 1000;
  }
  if (JSON.stringify(cues) === before) {
    S.undo = undoBefore;
    S.redo = redoBefore;
    toast(t('qc.nothingToFix'));
    return;
  }
  S.sel.clear();
  S.active = activeCue ? S.cues.indexOf(activeCue) : -1;
  updateActiveRow();
  renderCues();
  stats();
  markDirty();
  renderQC();
  toast(t('qc.fixed'));
}

/* ------------------------------------------------------------ smart wrap */

const WRAP_CLOSE_CHARS = '，。；：！？、,.!?;:…）】》」』”’)]}>.%';
const WRAP_OPEN_CHARS = '（【《「『“‘([{<';
const WRAP_PUNCT = '，。；：！？、,.!?;:';

function _wrapBreakAllowed(left, right) {
  if (WRAP_CLOSE_CHARS.includes(right)) return false;
  if (WRAP_OPEN_CHARS.includes(left)) return false;
  if (/\s/.test(left) || /\s/.test(right)) return true;
  if (/[A-Za-z0-9_'\u2019]/.test(left) && /[A-Za-z0-9_'\u2019]/.test(right)) return false;
  return true;
}

function smartWrapLine(line, maxWidth = QC.lineWidth) {
  if (!line) return line;
  let rest = line;
  const out = [];
  let guard = 0;
  while (qcDisplayWidth(rest) > maxWidth + 0.001 && guard++ < 30) {
    const chars = Array.from(rest);
    const prefix = [0];
    for (const ch of chars) prefix.push(prefix[prefix.length - 1] + qcDisplayWidth(ch));
    const total = prefix[chars.length];
    const target = total / Math.ceil(total / maxWidth);
    let best = -1;
    let bestScore = Infinity;
    for (let i = 1; i < chars.length; i++) {
      if (!_wrapBreakAllowed(chars[i - 1], chars[i])) continue;
      const w = prefix[i];
      if (w > maxWidth + 0.001) continue;
      const score = Math.abs(w - target) - (WRAP_PUNCT.includes(chars[i - 1]) ? 3 : 0);
      if (score < bestScore) {
        bestScore = score;
        best = i;
      }
    }
    if (best <= 0) break;
    const head = chars.slice(0, best).join('').replace(/\s+$/, '');
    if (!head) break;
    out.push(head);
    rest = chars.slice(best).join('').replace(/^\s+/, '');
    if (!rest) break;
  }
  out.push(rest);
  return out.join('\n');
}

function smartWrapText(text) {
  return String(text || '').split('\n').map(line => smartWrapLine(line, QC.lineWidth)).join('\n');
}

function applySmartWrap() {
  if (!S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  const indices = S.sel.size
    ? [...S.sel].filter(i => S.cues[i]).sort((a, b) => a - b)
    : S.cues.map((_, i) => i);
  const plans = [];
  for (const i of indices) {
    const cue = S.cues[i];
    const oldText = cue.text || '';
    const oldText2 = cue.text2 || '';
    const newText = smartWrapText(oldText);
    const newText2 = oldText2 ? smartWrapText(oldText2) : '';
    const textChanged = newText !== oldText;
    const text2Changed = !!oldText2 && newText2 !== oldText2;
    if (textChanged || text2Changed) {
      plans.push({ cue, newText, newText2, textChanged, hasText2: !!oldText2 });
    }
  }
  if (!plans.length) { toast(t('toast.wrapNoChange')); return; }
  snapshot();
  for (const p of plans) {
    if (p.textChanged) {
      p.cue.text = p.newText;
      p.cue.edited = true;
    }
    if (p.hasText2) {
      if (p.newText2) p.cue.text2 = p.newText2;
      else delete p.cue.text2;
    }
  }
  renderCues(); stats(); markDirty();
  const msg = t('toast.wrapped', null, { n: plans.length });
  toast(msg, 'ok');
  setStatus(msg);
}

/* ------------------------------------------------------------ undo / dirty */

function snapshot() {
  S.undo.push(JSON.stringify({ cues: S.cues, partial: !!S.partial }));
  if (S.undo.length > 60) S.undo.shift();
  S.redo.length = 0;
}

function restoreUndoState(raw) {
  const d = JSON.parse(raw);
  if (Array.isArray(d)) {
    S.cues = d;
    return;
  }
  S.cues = d.cues || [];
  S.partial = !!d.partial;
  updatePartialUI();
}

function undo() {
  if (!S.undo.length) return;
  S.redo.push(JSON.stringify({ cues: S.cues, partial: !!S.partial }));
  restoreUndoState(S.undo.pop());
  S.sel.clear();
  renderCues(); stats(); markDirty();
}

function redo() {
  if (!S.redo.length) return;
  S.undo.push(JSON.stringify({ cues: S.cues, partial: !!S.partial }));
  restoreUndoState(S.redo.pop());
  S.sel.clear();
  renderCues(); stats(); markDirty();
}

let saveTimer = null;
let saveChain = Promise.resolve();
function markDirty() {
  S.dirty = true;
  $('#sbSave').textContent = t('footer.unsaved');
  if (S.cfg?.ui?.autosave !== false) {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveProject, 1800);
  }
}

function projectPayload() {
  return {
    cues: S.cues,
    savedAt: Date.now(),
    model: $('#selModel').value,
    language: $('#selLang').value,
    info: S.info,
    partial: !!S.partial,
  };
}

async function saveProject() {
  if (!S.path || !S.cues.length) return;
  const path = S.path;
  const project = projectPayload();
  saveChain = saveChain.catch(() => {}).then(async () => {
    const r = await api('/api/project/save', { path, project });
    if (r.ok) { S.dirty = false; $('#sbSave').textContent = t('footer.saved'); }
    return r;
  });
  return saveChain;
}

let lastCheckpointAt = 0;

function checkpointPartial() {
  const now = Date.now();
  if (now - lastCheckpointAt < 4000) return;
  lastCheckpointAt = now;
  if (S.partial && S.path && S.cues.length) saveProject().catch(() => {});
}

/* --------------------------------------------------------------- rendering */

function filtered() {
  const q = S.q.trim().toLowerCase();
  return S.cues
    .map((c, i) => ({ c, i }))
    .filter(({ c }) => {
      if (S.filter === 'low' && !isLow(c)) return false;
      if (S.filter === 'num' && !/[0-9]/.test(c.text || '')) return false;
      if (S.filter === 'long' && (c.end - c.start) < 9) return false;
      if (q && !(c.text || '').toLowerCase().includes(q) && !(c.text2 || '').toLowerCase().includes(q)) return false;
      return true;
    });
}

function renderCues() {
  if (window.SLTimeline) SLTimeline.schedule();
  updateQCBadge();
  updatePartialUI();
  const box = $('#cues');
  box.innerHTML = '';
  S.rows.clear();
  const list = filtered();
  if (!list.length) {
    const d = document.createElement('div');
    d.className = 'hint';
    d.style.padding = '30px';
    d.style.textAlign = 'center';
    d.textContent = S.cues.length ? t('toast.noMatch') : t('toast.emptyList');
    box.appendChild(d);
    return;
  }
  const frag = document.createDocumentFragment();
  for (const { c, i } of list) frag.appendChild(cueRow(c, i));
  box.appendChild(frag);
  const cnt = $('#tbCount');
  if (cnt) cnt.textContent = t('list.count', null, { n: list.length, total: S.cues.length });
  updateActiveRow();
}

function cueRow(c, i) {
  const row = document.createElement('div');
  row.className = 'cue' + (isLow(c) ? ' lowconf' : '');
  row.classList.toggle('sel', S.sel.has(i));
  row.dataset.i = i;

  const cb = document.createElement('input');
  cb.type = 'checkbox';
  cb.className = 'cb';
  cb.checked = S.sel.has(i);
  cb.addEventListener('click', e => {
    e.stopPropagation();
    if (cb.checked) S.sel.add(i); else S.sel.delete(i);
    row.classList.toggle('sel', cb.checked);
    setStatus(t('status.selected', null, { n: S.sel.size }));
    if (window.SLTimeline) SLTimeline.schedule();
  });

  const time = document.createElement('div');
  time.className = 'time';
  const b1 = document.createElement('b');
  b1.textContent = fmt(c.start).slice(0, 12);
  const b2 = document.createElement('span');
  b2.textContent = (c.end - c.start).toFixed(1) + 's';
  time.append(b1, b2);
  time.title = t('cue.tipTime');
  time.addEventListener('click', e => { e.stopPropagation(); selectCue(i); });
  time.addEventListener('dblclick', e => { e.stopPropagation(); editTime(row, i); });
  time.addEventListener('mouseenter', e => showThumb(e, c.start));
  time.addEventListener('mousemove', moveThumb);
  time.addEventListener('mouseleave', hideThumb);

  const txt = document.createElement('div');
  txt.className = 'txt';
  txt.dataset.i = i;
  if (c.locked) {
    const lock = document.createElement('span');
    lock.className = 'lockMark';
    lock.textContent = '🔒 ';
    lock.title = t('cue.tipLocked');
    txt.appendChild(lock);
  }
  if (c.edited) { const dot = document.createElement('span'); dot.textContent = '✎ '; dot.style.color = '#6f8fb8'; dot.style.fontSize = '11px'; txt.appendChild(dot); }
  const t1 = document.createElement('span');
  t1.className = 't1';
  t1.textContent = c.text || '';
  t1.addEventListener('dblclick', e => { e.stopPropagation(); startEdit(i, t1, 'text'); });
  txt.appendChild(t1);
  if (c.text2) {
    const t2 = document.createElement('span');
    t2.className = 't2';
    t2.textContent = c.text2;
    t2.addEventListener('dblclick', e => { e.stopPropagation(); startEdit(i, t2, 'text2'); });
    txt.appendChild(t2);
  }
  txt.addEventListener('click', () => { if (S.active !== i) selectCue(i); });

  const conf = document.createElement('div');
  conf.className = 'conf';
  conf.textContent = c.conf === undefined || c.conf === null ? '' : Number(c.conf).toFixed(2);
  conf.title = t('cue.tipConf');

  const acts = document.createElement('div');
  acts.className = 'acts';
  acts.append(
    miniBtn('✎', t('cue.edit'), () => startEdit(i, t1, 'text')),
    miniBtn(c.locked ? '🔒' : '🔓', c.locked ? t('cue.unlock') : t('cue.lock'), () => toggleCueLock(i)),
    miniBtn('▶', t('cue.tipListen'), () => playCue(i)),
    miniBtn('↻', t('cue.retranscribe'), () => redoCue(i)),
    miniBtn('✂', t('cue.splitHere'), () => splitCue(i)),
    miniBtn('✕', t('common.delete'), () => delCue(i)),
  );

  row.append(cb, time, txt, conf, acts);
  S.rows.set(i, row);
  return row;
}

function miniBtn(label, title, fn) {
  const b = document.createElement('button');
  b.textContent = label;
  b.title = title;
  b.addEventListener('click', e => { e.stopPropagation(); fn(); });
  return b;
}

/** Toggle the "manual edit" lock: batch AI (all / selected) skips locked cues. */
function toggleCueLock(i) {
  const c = S.cues[i];
  if (!c) return;
  snapshot();
  if (c.locked) delete c.locked; else c.locked = true;
  markDirty();
  renderCues();
  setStatus(t(c.locked ? 'status.cueLocked' : 'status.cueUnlocked', null, { n: i + 1 }));
}

function selectCue(i, seek = true) {
  S.active = i;
  if (i >= 0) S.loopIndex = i;
  updateActiveRow();
  const c = S.cues[i];
  if (!c) return;
  if (seek && window.SLTimeline) SLTimeline.ensureTime(c.start, c.end);
  if (seek) seekTo(c.start + 0.02);
}

function updateActiveRow() {
  for (const [i, row] of S.rows) row.classList.toggle('active', i === S.active);
  if (S.follow && S.active >= 0) {
    const row = S.rows.get(S.active);
    if (row) {
      const box = $('#cues');
      const r = row.getBoundingClientRect(), b = box.getBoundingClientRect();
      if (r.top < b.top + 40 || r.bottom > b.bottom - 40) {
        row.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }
    }
  }
  if (window.SLTimeline) SLTimeline.schedule();
}

/* ------------------------------------------------------------------ player */

const video = $('#video');

function playerAspect() {
  const info = S.info || {};
  if (info.has_video === false) return 16 / 9;
  const vw = Number(video.videoWidth) || Number(info.width) || 0;
  const vh = Number(video.videoHeight) || Number(info.height) || 0;
  return vw > 0 && vh > 0 ? vw / vh : 16 / 9;
}

function layoutVideoStage() {
  const player = $('#player');
  const stage = $('#videoStage');
  if (!player || !stage) return;
  if (!S.path) { stage.style.display = 'none'; return; }
  const view = $('#playerView') || player;
  const availW = view.clientWidth;
  const availH = view.clientHeight;
  if (!availW || !availH) return;
  const ar = playerAspect();
  let w = availW;
  let h = w / ar;
  if (h > availH) {
    h = availH;
    w = h * ar;
  }
  stage.style.width = Math.max(1, Math.floor(w)) + 'px';
  stage.style.height = Math.max(1, Math.floor(h)) + 'px';
  stage.style.display = 'block';
  updateCaptionStyle();
}

function outlineShadow(px, color) {
  const dirs = [[-1, -1], [0, -1], [1, -1], [-1, 0], [1, 0], [-1, 1], [0, 1], [1, 1]];
  return dirs.map(([dx, dy]) => `${(dx * px).toFixed(2)}px ${(dy * px).toFixed(2)}px 0 ${color}`).join(', ');
}

const CAPTION_STROKE_OK = typeof CSS !== 'undefined'
  && typeof CSS.supports === 'function'
  && CSS.supports('paint-order', 'stroke fill');

function snapDevice(px) {
  const dpr = window.devicePixelRatio || 1;
  return Math.round(px * dpr) / dpr;
}

function applyCaptionStyle(cap, overlay, st, vh) {
  const size = Math.max(10, snapDevice((st.size || 22) * vh / 720));
  const outlinePx = Math.max(0, snapDevice(Number(st.outline ?? 2) * vh / 720));
  cap.style.fontSize = size + 'px';
  cap.style.color = st.color || '#fff';
  cap.style.fontWeight = st.bold ? '700' : '400';
  cap.style.fontFamily = `${JSON.stringify(st.font || 'Microsoft YaHei')}, sans-serif`;
  cap.style.textRendering = 'geometricPrecision';
  if (CAPTION_STROKE_OK) {
    cap.style.setProperty('--cap-stroke-w', snapDevice(outlinePx * 2).toFixed(3) + 'px');
    cap.style.setProperty('--cap-stroke-color', st.outline_color || '#000');
    cap.style.textShadow = 'none';
  } else {
    cap.style.setProperty('--cap-stroke-w', '0px');
    cap.style.textShadow = outlinePx > 0
      ? outlineShadow(outlinePx, st.outline_color || '#000')
      : 'none';
  }
  const align = Number(st.alignment ?? 2);
  const hAlign = align % 3 === 1 ? 'flex-start' : align % 3 === 0 ? 'flex-end' : 'center';
  const vAlign = align >= 7 ? 'flex-start' : align >= 4 ? 'center' : 'flex-end';
  overlay.style.alignItems = vAlign;
  overlay.style.justifyContent = hAlign;
  overlay.style.paddingTop = '0px';
  overlay.style.paddingBottom = '0px';
  overlay.style.paddingLeft = '4%';
  overlay.style.paddingRight = '4%';
  if (vAlign !== 'center') {
    const margin = snapDevice(Math.max(0, Number(st.margin_v ?? 36)) * vh / 720);
    if (vAlign === 'flex-start') overlay.style.paddingTop = margin + 'px';
    else overlay.style.paddingBottom = margin + 'px';
  }
  cap.style.textAlign = hAlign === 'flex-start' ? 'left' : hAlign === 'flex-end' ? 'right' : 'center';
}

function updateCaptionStyle() {
  const stage = $('#videoStage');
  const overlay = $('#overlay');
  const cap = $('#capText');
  if (!overlay || !cap) return;
  applyCaptionStyle(cap, overlay, S.cfg?.burn || {}, (stage && stage.clientHeight) || 480);
}

function captionStyleFromFields() {
  const num = (id, fallback) => {
    const v = Number($('#' + id).value);
    return Number.isFinite(v) ? v : fallback;
  };
  return {
    font: $('#cbFont').value || 'Microsoft YaHei',
    size: num('cbSize', 22),
    color: $('#cbColor').value || '#ffffff',
    outline_color: $('#cbOutlineColor').value || '#000000',
    outline: num('cbOutline', 2),
    margin_v: num('cbMargin', 36),
    alignment: num('cbAlign', 2),
    bold: $('#cbBold').checked,
  };
}

function updateStylePreview() {
  const box = $('#stylePreview');
  const overlay = $('#stylePreviewOverlay');
  const cap = $('#stylePreviewText');
  if (!box || !overlay || !cap || !$('#cbFont')) return;
  applyCaptionStyle(cap, overlay, captionStyleFromFields(), 720);
}

function updateCaptionModeUI() {
  const btn = $('#btnCaption');
  if (!btn) return;
  btn.classList.toggle('off', S.captionMode === 'off');
  btn.setAttribute('aria-pressed', S.captionMode === 'off' ? 'false' : 'true');
}

function updatePlayStateOverlay() {
  const el = $('#playerState');
  if (!el) return;
  const show = !!S.path && video.paused;
  el.classList.toggle('show', show);
  el.setAttribute('aria-hidden', show ? 'false' : 'true');
}

function loopTargetAt(t) {
  for (let i = 0; i < S.cues.length; i++) {
    if (Number(S.cues[i].end) > t) return i;
  }
  return -1;
}

let loopRaf = null;

function loopWatch() {
  loopRaf = null;
  if (!S.loop || video.paused) return;
  const c = S.cues[S.loopIndex];
  if (c && (video.currentTime || 0) >= Number(c.end) - 0.005) {
    video.currentTime = Math.max(0, Number(c.start));
    updateCaption();
  }
  loopRaf = requestAnimationFrame(loopWatch);
}

function startLoopWatch() {
  if (!loopRaf) loopRaf = requestAnimationFrame(loopWatch);
}

function seekTo(t) {
  if (!video.duration) return;
  const target = Math.min(Math.max(0, t), video.duration - 0.05);
  video.currentTime = target;
  if (S.loop) S.loopIndex = loopTargetAt(target);
  updateProgressUI(target);
}

function playCue(i) {
  const c = S.cues[i];
  if (!c) return;
  S.loopIndex = i;
  seekTo(c.start);
  video.play();
}

function activeIndexAt(t) {
  const cues = S.cues;
  if (S._lastHit !== undefined) {
    const c = cues[S._lastHit];
    if (c && t >= c.start && t <= c.end) return S._lastHit;
  }
  if (S.active >= 0) {
    const c = cues[S.active];
    if (c && t >= c.start && t <= c.end) return S.active;
  }
  for (let i = 0; i < cues.length; i++) {
    if (t >= cues[i].start && t <= cues[i].end) { S._lastHit = i; return i; }
    if (cues[i].start > t) break;
  }
  return -1;
}

function updateCaption() {
  let t = video.currentTime || 0;
  if (S.loop && !video.paused) {
    const lc = S.cues[S.loopIndex];
    if (lc && t >= Number(lc.end) + 0.02) {
      video.currentTime = Math.max(0, Number(lc.start) + 0.02);
      t = video.currentTime || 0;
    }
  }
  const i = activeIndexAt(t);
  if (i !== S.active) {
    S.active = i;
    updateActiveRow();
  }
  const cap = $('#capText');
  const overlay = $('#overlay');
  const c = S.cues[i];
  const mode = S.captionMode || 'both';
  let primary = '';
  let secondary = '';
  if (c && mode !== 'off') {
    if (mode === 'both' || mode === 'text') primary = c.text || '';
    if (mode === 'both' || mode === 'text2') secondary = c.text2 || '';
  }
  if (primary || secondary) {
    updateCaptionStyle();
    cap.textContent = primary;
    if (secondary) {
      const t2 = document.createElement('span');
      t2.className = 'tr';
      t2.textContent = secondary;
      cap.appendChild(t2);
    }
    overlay.style.display = 'flex';
  } else {
    overlay.style.display = 'none';
  }
  updateProgressUI(t);
  if (window.SLTimeline) SLTimeline.schedule();
}

function applySpeed() {
  const v = Number($('#selSpeed').value) || 1;
  video.defaultPlaybackRate = v;
  video.playbackRate = v;
}

function updateVolumeUI() {
  const muted = video.muted || video.volume === 0;
  const btn = $('#btnMute');
  if (btn) btn.classList.toggle('muted', muted);
  const range = $('#volRange');
  if (range) range.value = String(Math.round((video.muted ? 0 : video.volume) * 100));
}

function saveVolumePrefs() {
  writePref(PREF.volume, video.volume.toFixed(2));
  writePref(PREF.muted, video.muted ? '1' : '0');
}

function applyVolumePrefs() {
  let v = Number(readPref(PREF.volume, '1'));
  if (!Number.isFinite(v)) v = 1;
  video.volume = Math.min(1, Math.max(0, v));
  video.muted = readPref(PREF.muted, '0') === '1';
  updateVolumeUI();
}

function toggleMute() {
  if (video.muted || video.volume === 0) {
    if (video.volume === 0) video.volume = 0.5;
    video.muted = false;
  } else {
    video.muted = true;
  }
  saveVolumePrefs();
  updateVolumeUI();
}

function updateFollowUI() {
  const btn = $('#btnFollow');
  if (!btn) return;
  btn.classList.toggle('on', S.follow);
  btn.setAttribute('aria-pressed', S.follow ? 'true' : 'false');
}

function cycleCaptionMode() {
  const modes = ['both', 'text', 'text2', 'off'];
  const idx = modes.indexOf(S.captionMode);
  S.captionMode = modes[(idx + 1) % modes.length];
  writePref(PREF.caption, S.captionMode);
  updateCaptionModeUI();
  updateCaption();
  toast(t('toast.captionMode', null, { mode: t('caption.' + S.captionMode) }));
}

function updateTimeLabel() {
  const label = $('#timeLabel');
  if (!label || label.dataset.editing || !video.duration) return;
  label.textContent = `${fmtClock(video.currentTime || 0)} / ${fmtClock(video.duration)}`;
}

function updateProgressUI(t = video.currentTime || 0) {
  const bar = $('#seekBar');
  if (!bar) return;
  const player = $('#player');
  const duration = Number(video.duration) || 0;
  const pct = duration > 0 ? Math.max(0, Math.min(1, t / duration)) : 0;
  const fill = $('#seekFill');
  const buffered = $('#seekBuffer');
  const thumb = $('#seekThumb');
  if (fill) fill.style.width = (pct * 100).toFixed(2) + '%';
  if (thumb) thumb.style.left = (pct * 100).toFixed(2) + '%';
  let bufferedEnd = 0;
  try {
    const ranges = video.buffered;
    for (let i = 0; i < ranges.length; i += 1) {
      if (ranges.start(i) <= t + 0.25) bufferedEnd = Math.max(bufferedEnd, ranges.end(i));
    }
  } catch (err) {}
  if (buffered) {
    const bpct = duration > 0 ? Math.min(1, bufferedEnd / duration) : 0;
    buffered.style.width = (bpct * 100).toFixed(2) + '%';
  }
  bar.setAttribute('aria-valuenow', String(Math.round(pct * 100)));
  bar.setAttribute('aria-valuetext', duration > 0
    ? `${fmtClock(t)} / ${fmtClock(duration)}`
    : '');
  updateTimeLabel();
}

let progressRaf = 0;

function progressTick() {
  progressRaf = 0;
  if (video.paused) return;
  updateProgressUI();
  progressRaf = requestAnimationFrame(progressTick);
}

function startProgressLoop() {
  if (progressRaf || video.paused) return;
  progressRaf = requestAnimationFrame(progressTick);
}

function stopProgressLoop() {
  if (!progressRaf) return;
  cancelAnimationFrame(progressRaf);
  progressRaf = 0;
}

function bindSeekBar() {
  const bar = $('#seekBar');
  if (!bar) return;
  const tip = $('#seekTip');
  let dragging = false;
  let pointerId = null;
  let resume = false;

  const ratioAt = e => {
    const r = bar.getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - r.left) / Math.max(1, r.width)));
  };
  const showTip = ratio => {
    if (!tip) return;
    const duration = Number(video.duration) || 0;
    tip.textContent = fmtClock(Math.max(0, Math.min(duration, ratio * duration)));
    tip.style.left = (ratio * 100).toFixed(2) + '%';
    tip.classList.toggle('show', duration > 0);
  };
  const hideTip = () => { if (tip) tip.classList.remove('show'); };
  const preview = ratio => {
    const duration = Number(video.duration) || 0;
    if (!(duration > 0)) return;
    const t = Math.min(Math.max(0, ratio * duration), Math.max(0, duration - 0.05));
    seekTo(t);
    updateProgressUI(t);
    updateCaption();
  };

  bar.addEventListener('pointerdown', e => {
    if (!S.path || !(Number(video.duration) > 0) || e.button > 0) return;
    e.preventDefault();
    dragging = true;
    pointerId = e.pointerId;
    resume = !video.paused;
    if (resume) video.pause();
    player.classList.add('scrubbing');
    bar.classList.add('dragging');
    try { bar.setPointerCapture(pointerId); } catch (err) {}
    const ratio = ratioAt(e);
    showTip(ratio);
    preview(ratio);
  });
  bar.addEventListener('pointermove', e => {
    const ratio = ratioAt(e);
    showTip(ratio);
    if (dragging && e.pointerId === pointerId) preview(ratio);
  });
  bar.addEventListener('pointerenter', e => {
    if (!dragging) showTip(ratioAt(e));
  });
  bar.addEventListener('pointerleave', () => {
    if (!dragging) hideTip();
  });
  const finish = e => {
    if (!dragging) return;
    if (e && e.pointerId !== undefined && e.pointerId !== pointerId) return;
    dragging = false;
    bar.classList.remove('dragging');
    player.classList.remove('scrubbing');
    hideTip();
    if (pointerId !== null && bar.hasPointerCapture && bar.hasPointerCapture(pointerId)) {
      try { bar.releasePointerCapture(pointerId); } catch (err) {}
    }
    pointerId = null;
    if (resume) video.play().catch(() => {});
    resume = false;
  };
  bar.addEventListener('pointerup', finish);
  bar.addEventListener('pointercancel', finish);
  bar.addEventListener('lostpointercapture', finish);
  bar.addEventListener('keydown', e => {
    if (e.key === 'Home') {
      e.preventDefault();
      seekTo(0);
      updateCaption();
    } else if (e.key === 'End') {
      e.preventDefault();
      seekTo(video.duration || 0);
      updateCaption();
    }
  });
}

function editTimeLabel() {
  const label = $('#timeLabel');
  if (!label || label.dataset.editing || !S.path) return;
  label.dataset.editing = '1';
  const wasPlaying = !video.paused;
  if (wasPlaying) video.pause();
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'time-input';
  input.value = fmt(video.currentTime || 0).slice(0, 8);
  input.setAttribute('aria-label', t('play.jumpTip'));
  label.textContent = '';
  label.appendChild(input);
  input.focus();
  input.select();
  let done = false;
  const finish = (commit) => {
    if (done) return;
    done = true;
    const raw = input.value;
    label.dataset.editing = '';
    label.textContent = '';
    if (commit) {
      const target = parseTime(raw);
      if (!Number.isFinite(target)) toast(t('toast.invalidTime'), 'err');
      else seekTo(target);
    }
    updateTimeLabel();
    if (wasPlaying) video.play().catch(() => {});
  };
  input.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
  });
  input.addEventListener('blur', () => finish(true));
  input.addEventListener('click', (e) => e.stopPropagation());
}

let pseudoParent = null;
let pseudoNext = null;

function setPseudoFullscreen(on) {
  const player = $('#player');
  if (!player) return;
  if (on === player.classList.contains('pseudo-fullscreen')) return;
  if (on) {
    pseudoParent = player.parentNode;
    pseudoNext = player.nextSibling;
    document.body.appendChild(player);
    player.classList.add('pseudo-fullscreen');
    document.body.classList.add('player-pseudo-fs');
  } else {
    player.classList.remove('pseudo-fullscreen');
    document.body.classList.remove('player-pseudo-fs');
    if (pseudoParent) pseudoParent.insertBefore(player, pseudoNext);
  }
  layoutVideoStage();
}

function toggleFullscreen() {
  if (!S.path) return;
  const player = $('#player');
  if (document.fullscreenElement) {
    if (document.exitFullscreen) document.exitFullscreen();
    return;
  }
  if (player.classList.contains('pseudo-fullscreen')) {
    setPseudoFullscreen(false);
    return;
  }
  const req = player.requestFullscreen || player.webkitRequestFullscreen;
  if (!req) { setPseudoFullscreen(true); return; }
  try {
    const result = req.call(player);
    if (result && result.catch) result.catch(() => setPseudoFullscreen(true));
  } catch (e) {
    setPseudoFullscreen(true);
  }
}

function initPlayerPrefs() {
  S.captionMode = ['both', 'text', 'text2', 'off'].includes(readPref(PREF.caption, 'both'))
    ? readPref(PREF.caption, 'both')
    : 'both';
  S.follow = readPref(PREF.follow, '1') !== '0';
  const sel = $('#selSpeed');
  let speed = Number(readPref(PREF.speed, '1'));
  if (![...sel.options].some(o => Number(o.value) === speed)) speed = 1;
  sel.value = String(speed);
  applySpeed();
  applyVolumePrefs();
  updateCaptionModeUI();
  updateFollowUI();
}

let playerClickTimer = null;

function bindPlayer() {
  initPlayerPrefs();
  video.addEventListener('timeupdate', updateCaption);
  video.addEventListener('loadedmetadata', () => {
    if (window.SLTimeline && Number.isFinite(video.duration)) SLTimeline.setDuration(video.duration);
    applySpeed();
    applyVolumePrefs();
    layoutVideoStage();
    updateCaption();
    updateProgressUI();
    updatePlayStateOverlay();
  });
  video.addEventListener('seeking', () => {
    if (window.SLTimeline) SLTimeline.ensureTime(video.currentTime, video.currentTime);
    updateProgressUI();
  });
  video.addEventListener('seeked', () => updateProgressUI());
  video.addEventListener('progress', () => updateProgressUI());
  video.addEventListener('durationchange', () => updateProgressUI());
  video.addEventListener('play', () => {
    $('#btnPlay').classList.add('playing');
    if (S.loop) {
      const c = S.cues[S.loopIndex];
      const t = video.currentTime || 0;
      if (!c || t > Number(c.end) + 0.02) S.loopIndex = loopTargetAt(t);
      startLoopWatch();
    }
    startProgressLoop();
    updatePlayStateOverlay();
  });
  video.addEventListener('pause', () => {
    $('#btnPlay').classList.remove('playing');
    stopProgressLoop();
    updateProgressUI();
    updatePlayStateOverlay();
  });
  video.addEventListener('ended', () => {
      if (S.loop) {
        const c = S.cues[S.loopIndex];
        if (c) {
          video.currentTime = Math.max(0, Number(c.start) + 0.02);
          video.play().catch(() => {});
        }
      }
      $('#btnPlay').classList.remove('playing');
      stopProgressLoop();
      updateProgressUI();
      updatePlayStateOverlay();
    });
  $('#btnPlay').addEventListener('click', () => {
    if (!S.path) return;
    video.paused ? video.play() : video.pause();
  });
  $('#selSpeed').addEventListener('change', e => {
    applySpeed();
    writePref(PREF.speed, e.target.value);
  });
  $('#btnLoop').addEventListener('click', e => {
    S.loop = !S.loop;
    if (S.loop) {
      const active = S.active >= 0 ? S.active : loopTargetAt(video.currentTime || 0);
      if (active >= 0) S.loopIndex = active;
      if (!video.paused) startLoopWatch();
    }
    e.currentTarget.classList.toggle('on', S.loop);
    toast(S.loop ? t('toast.loopOn') : t('toast.loopOff'));
  });
  $('#btnPrev').addEventListener('click', () => stepCue(-1));
  $('#btnNext').addEventListener('click', () => stepCue(1));
  $('#btnMute').addEventListener('click', toggleMute);
  $('#volRange').addEventListener('input', e => {
    const v = Math.max(0, Math.min(1, Number(e.target.value) / 100));
    video.volume = v;
    if (v > 0) video.muted = false;
    saveVolumePrefs();
    updateVolumeUI();
  });
  $('#btnStyle').addEventListener('click', e => {
    e.stopPropagation();
    openCaptionStyleSettings();
  });
  $('#btnCaption').addEventListener('click', e => {
    e.stopPropagation();
    cycleCaptionMode();
  });
  $('#btnFullscreen').addEventListener('click', e => {
    e.stopPropagation();
    toggleFullscreen();
  });
  $('#timeLabel').addEventListener('click', editTimeLabel);
  $('#btnFollow').addEventListener('click', () => {
    S.follow = !S.follow;
    writePref(PREF.follow, S.follow ? '1' : '0');
    updateFollowUI();
    if (S.follow) updateActiveRow();
    toast(S.follow ? t('toast.followOn') : t('toast.followOff'));
  });
  bindSeekBar();
  const player = $('#player');
  player.addEventListener('click', e => {
    if (!S.path || e.target.closest('button, input, select, .player-controls')) return;
    if (playerClickTimer) return;
    playerClickTimer = setTimeout(() => {
      playerClickTimer = null;
      if (S.path) video.paused ? video.play() : video.pause();
    }, 210);
  });
  player.addEventListener('dblclick', e => {
    if (!S.path || e.target.closest('button, input, select, .player-controls')) return;
    if (playerClickTimer) { clearTimeout(playerClickTimer); playerClickTimer = null; }
    toggleFullscreen();
  });
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => layoutVideoStage());
    ro.observe(player);
    const view = $('#playerView');
    if (view) ro.observe(view);
  }
  window.addEventListener('resize', layoutVideoStage);
}

function initTimelineApp() {
  if (!window.SLTimeline) return;
  SLTimeline.init({
    getCues: () => S.cues,
    getActive: () => S.active,
    getSelected: () => S.sel,
    getTime: () => video.currentTime || 0,
    isPlaying: () => !video.paused,
    isLow: (c) => isLow(c),
    selectCue: (i, seek) => selectCue(i, seek),
    seekTo: (t) => seekTo(t),
    snapshot: () => snapshot(),
    commitCue: (cue) => commitTimelineCue(cue),
  });
}

function commitTimelineCue(cue) {
  const chosen = new Set();
  for (const i of S.sel) if (S.cues[i]) chosen.add(S.cues[i]);
  S._lastHit = undefined;
  sortCues();
  S.sel = new Set();
  S.cues.forEach((c, i) => { if (chosen.has(c)) S.sel.add(i); });
  const idx = S.cues.indexOf(cue);
  if (idx >= 0) S.active = idx;
  updateActiveRow();
  renderCues();
  stats();
  markDirty();
  if (idx >= 0 && window.SLTimeline) SLTimeline.ensureTime(cue.start, cue.end);
}

function stepCue(dir) {
  if (!S.cues.length) return;
  let i = S.active;
  if (i < 0) i = dir > 0 ? -1 : S.cues.length;
  i = Math.min(S.cues.length - 1, Math.max(0, i + dir));
  selectCue(i);
}

function jumpLow(dir) {
  if (!S.cues.length) return;
  const start = S.active < 0 ? (dir > 0 ? -1 : S.cues.length) : S.active;
  for (let i = start + dir; i >= 0 && i < S.cues.length; i += dir) {
    if (isLow(S.cues[i])) { selectCue(i); return; }
  }
  toast(dir > 0 ? t('toast.noNextLow') : t('toast.noPrevLow'));
}

/* ------------------------------------------------------------------ editing */

function startEdit(i, txtEl, field = 'text') {
  const c = S.cues[i];
  if (!c) return;
  const key = field === 'text2' ? 'text2' : 'text';
  const original = key === 'text2' ? (c.text2 || '') : (c.text || '');
  txtEl.contentEditable = 'true';
  txtEl.focus();
  const range = document.createRange();
  range.selectNodeContents(txtEl);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);

  const finish = (commit) => {
    txtEl.contentEditable = 'false';
    txtEl.removeEventListener('blur', onBlur);
    txtEl.removeEventListener('keydown', onKey);
    if (!commit) { renderCues(); return; }
    const newText = txtEl.textContent.replace(/\s+$/, '').trim();
    if (newText !== original) {
      if (key === 'text') {
        if (newText) {
          snapshot();
          c.text = newText;
          c.edited = true;
          c.locked = true;
          markDirty();
        }
      } else {
        snapshot();
        if (newText) { c.text2 = newText; c.locked = true; } else delete c.text2;
        markDirty();
      }
    }
    renderCues();
  };
  const onBlur = () => finish(true);
  const onKey = (e) => {
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); finish(false); }
    else if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      finish(true);
      if (i + 1 < S.cues.length) selectCue(i + 1);
    }
  };
  txtEl.addEventListener('blur', onBlur);
  txtEl.addEventListener('keydown', onKey);
}

function editTime(row, i) {
  const c = S.cues[i];
  const timeCell = row.children[1];
  if (timeCell.dataset.editing) return;
  timeCell.dataset.editing = '1';
  const mk = (val) => {
    const inp = document.createElement('input');
    inp.type = 'text';
    inp.value = fmt(val).slice(0, 12);
    inp.style.width = '92px';
    inp.style.fontSize = '11px';
    return inp;
  };
  const a = mk(c.start), b = mk(c.end);
  timeCell.innerHTML = '';
  timeCell.append(a, b);
  a.focus();
  a.select();
  const commit = () => {
    const ns = parseTime(a.value), ne = parseTime(b.value);
    timeCell.removeAttribute('data-editing');
    if (!isNaN(ns) && !isNaN(ne) && ne > ns) {
      snapshot();
      c.start = ns; c.end = ne;
      sortCues();
      markDirty();
    }
    renderCues();
  };
  const cancel = () => { timeCell.removeAttribute('data-editing'); renderCues(); };
  [a, b].forEach(inp => {
    inp.addEventListener('keydown', e => {
      e.stopPropagation();
      if (e.key === 'Enter') { e.preventDefault(); commit(); }
      if (e.key === 'Escape') { e.preventDefault(); cancel(); }
    });
  });
  b.addEventListener('blur', () => setTimeout(() => { if (timeCell.contains(document.activeElement) === false) commit(); }, 120));
}

function sortCues() {
  S.cues.sort((x, y) => x.start - y.start);
  S.cues.forEach((c, i) => { c.index = i; });
  fixOverlaps();
}

function fixOverlaps() {
  for (let i = 1; i < S.cues.length; i++) {
    if (S.cues[i].start < S.cues[i - 1].end - 0.02) {
      S.cues[i].start = S.cues[i - 1].end;
      if (S.cues[i].end <= S.cues[i].start) S.cues[i].end = S.cues[i].start + 0.5;
    }
  }
}

function delCue(i) {
  snapshot();
  S.cues.splice(i, 1);
  S.sel.clear();
  renderCues(); stats(); markDirty();
}

function splitCue(i) {
  const c = S.cues[i];
  if (!c) return;
  const parts = splitText(c.text || '');
  if (parts.length < 2) { toast(t('toast.splitNoPos'), 'err'); return; }
  snapshot();
  const dur = c.end - c.start;
  const total = parts.reduce((n, p) => n + p.length, 0);
  let t0 = c.start;
  const made = parts.map(p => {
    const d = Math.max(0.8, dur * p.length / total);
    const cue = { ...c, start: t0, end: Math.min(c.end, t0 + d), text: p };
    t0 += d;
    return cue;
  });
  made[made.length - 1].end = c.end;
  S.cues.splice(i, 1, ...made);
  renderCues(); stats(); markDirty();
}

function splitText(text) {
  const parts = [];
  let cur = '';
  for (const ch of text) {
    cur += ch;
    if ('，。；！？、,.;!?'.includes(ch) && cur.length >= 6) { parts.push(cur); cur = ''; }
  }
  if (cur.trim()) parts.push(cur);
  return parts.filter(p => p.trim()).map(p => p.trim());
}

function mergeSelected() {
  const idx = [...S.sel].sort((a, b) => a - b);
  if (idx.length < 2) { toast(t('toast.mergeNeedTwo'), 'err'); return; }
  snapshot();
  const first = idx[0], last = idx[idx.length - 1];
  const group = S.cues.slice(first, last + 1);
  const merged = {
    start: group[0].start,
    end: group[group.length - 1].end,
    text: group.map(c => c.text).join(''),
    conf: Math.min(...group.map(c => c.conf ?? -1)),
    edited: true,
    locked: true,
  };
  S.cues.splice(first, last - first + 1, merged);
  S.sel.clear();
  renderCues(); stats(); markDirty();
}

/* -------------------------------------------------------------- thumbnails */

let thumbTimer = null;
function showThumb(e, t) {
  if (!S.path) return;
  clearTimeout(thumbTimer);
  thumbTimer = setTimeout(() => {
    const img = $('#thumbImg');
    img.src = `/api/thumb?path=${encodeURIComponent(S.path)}&t=${t.toFixed(2)}&w=260&_=${Date.now()}`;
    $('#thumbPop').style.display = 'block';
    moveThumb(e);
  }, 160);
}
function moveThumb(e) {
  const pop = $('#thumbPop');
  pop.style.left = Math.min(window.innerWidth - 270, e.clientX + 14) + 'px';
  pop.style.top = Math.max(10, e.clientY - 120) + 'px';
}
function hideThumb() { clearTimeout(thumbTimer); $('#thumbPop').style.display = 'none'; }

/* ------------------------------------------------------------------- video */

async function openSubtitle(path) {
  if (!path) {
    if (window.pywebview?.api?.open_subtitle) path = await window.pywebview.api.open_subtitle(I18n.language);
    else {
      const r = await api('/api/dialog', { kind: 'open_subs' });
      path = r.path || '';
    }
  }
  if (!path) return;
  const r = await api('/api/import', { path });
  if (!r.ok) { toast(t('toast.importFailed', null, { msg: r.error }), 'err'); return; }
  if (!r.cues || !r.cues.length) { toast(t('toast.noSubInFile'), 'err'); return; }
  snapshot();
  S.cues = r.cues;
  S.partial = false;
  S.sel.clear();
  renderCues(); stats(); markDirty(); updatePartialUI();
  toast(t('toast.imported', null, { n: r.cues.length }), 'ok');
}

async function openVideo(path) {
  if (!path) return;
  setStatus(t('toast.readingMedia'));
  const r = await api('/api/probe', { path });
  if (!r.ok) { toast(r.error || t('toast.openFailed'), 'err'); return; }
  S.path = path;
  S.info = r.info;
    $('#videoPath').textContent = path;
    $('#videoPath').title = path;
    $('#playerEmpty').style.display = 'none';
    S.loopIndex = -1;
    $('#player').classList.add('has-video');
    const audio = r.info.has_video === false;
    $('#videoStage').classList.toggle('audio', audio);
    $('#audioName').textContent = path.split(/[\\/]/).pop();
    $('#videoStage').style.display = 'block';
    $('#playerControls').style.display = '';
    video.src = '/api/media?path=' + encodeURIComponent(path) + '&v=' + Date.now();
    video.load();
    updateProgressUI(0);
    layoutVideoStage();
    updatePlayStateOverlay();
  if (window.SLTimeline) SLTimeline.attach(path, r.info);
  setStatus(t('toast.opened', null, { w: r.info.width, h: r.info.height, dur: fmtShort(r.info.duration) }));
  rememberRecent(path);

  const p = await api('/api/project/load?path=' + encodeURIComponent(path));
  if (p.ok && p.project && (p.project.cues || []).length) {
    S.cues = p.project.cues;
    S.partial = !!p.project.partial;
    S.undo.length = 0; S.redo.length = 0;
    if (p.project.model) $('#selModel').value = p.project.model;
    if (p.project.language) $('#selLang').value = p.project.language;
    renderCues(); stats();
    updatePartialUI();
    toast(t('toast.restored', null, { n: S.cues.length }), 'ok');
    if (S.partial) toast(t('toast.partialLoaded', null, { n: S.cues.length }), '');
  } else {
    S.cues = [];
    S.partial = false;
    renderCues(); stats();
    updatePartialUI();
  }
}

/* -------------------------------------------------------------------- jobs */

function openJobModal(title) {
  $('#jobTitle').textContent = title;
  $('#jobBar').style.width = '0%';
  $('#jobText').textContent = t('job.preparing');
  $('#jobLog').textContent = '';
  $('#jobCancel').style.display = '';
  $('#jobCancel').disabled = false;
  $('#jobClose').disabled = true;
  openModal($('#mJob'));
}

function jobLog(line) {
  const box = $('#jobLog');
  box.textContent += (box.textContent ? '\n' : '') + line;
  box.scrollTop = box.scrollHeight;
}

function startJob(endpoint, payload, opts = {}) {
  return new Promise(async (resolve, reject) => {
    if (BATCH.running) {
      const msg = t('toast.batchBusy');
      toast(msg, 'err');
      reject(new Error(msg));
      return;
    }
    const r = await api(endpoint, payload);
    if (!r.ok || !r.job) {
      toast(r.error || t('toast.jobStartFailed'), 'err');
      reject(new Error(r.error || t('toast.jobStartFailed')));
      return;
    }
    openJobModal(opts.title || t('job.title'));
    const es = new EventSource(`/api/jobs/${r.job}/stream`);
    S.job = { id: r.job, es };
    let finished = false;
    const close = () => { try { es.close(); } catch (e) {} S.job = null; };
    es.onmessage = (ev) => {
      let m;
      try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.type === 'progress') {
        $('#jobBar').style.width = Math.round((m.value || 0) * 100) + '%';
        if (m.text) { $('#jobText').textContent = m.text; }
      } else if (m.type === 'log') {
        jobLog(m.text);
      } else if (m.type === 'segment') {
        if (opts.onSegment) opts.onSegment(m.cue);
      } else if (m.type === 'done') {
        finished = true;
        $('#jobBar').style.width = '100%';
        $('#jobText').textContent = t('job.done');
        $('#jobCancel').style.display = 'none';
        $('#jobClose').disabled = false;
        close();
        resolve(m.data || {});
      } else if (m.type === 'error') {
        finished = true;
        $('#jobText').textContent = t('toast.error', null, { msg: m.message });
        jobLog(m.message);
        $('#jobCancel').style.display = 'none';
        $('#jobClose').disabled = false;
        close();
        reject(new Error(m.message));
      }
    };
    es.onerror = () => {
      if (!finished) { close(); reject(new Error(t('toast.connectionLost'))); }
    };
  });
}

async function cancelJob() {
  if (!S.job) return;
  await api(`/api/jobs/${S.job.id}/cancel`, {});
  setStatus(t('toast.canceling'));
}

/* --------------------------------------------------------------------- ASR */

async function doTranscribe() {
  if (BATCH.running) { toast(t('toast.batchBusy'), 'err'); return; }
  if (!S.path) { toast(t('toast.needVideo'), 'err'); return; }
  const model = $('#selModel').value;
  const installedList = S.models.filter(m => m.installed);
  if (!installedList.length) { toast(t('toast.noModelInstalled'), 'err'); renderModels(); openModal($('#mModels')); return; }
  if (!model) { toast(t('toast.needModel'), 'err'); return; }
  const installed = (S.models.find(m => m.id === model) || {}).installed;
  if (!installed) { toast(t('toast.modelNotDownloaded'), 'err'); return; }

  const cues = [];
  lastCheckpointAt = 0;
  const body = { path: S.path, model, language: $('#selLang').value };
  setStatus(t('toast.transcribing'));
  try {
    const data = await startJob('/api/jobs/transcribe', body, {
      title: t('job.recognizing'),
      onSegment: (cue) => {
        cues.push(cue);
        if (!S.partial) { S.partial = true; updatePartialUI(); }
        S.cues = cues.slice();
        if (cues.length % 3 === 0 || cues.length < 5) {
          renderCues(); stats();
        }
        checkpointPartial();
      },
    });
    S.cues = (data.cues || cues).slice();
    S.partial = false;
    S.undo.length = 0; S.redo.length = 0;
    renderCues(); stats(); markDirty();
    updatePartialUI();
    await saveProject();
    toast(t('toast.recognizeDone', null, { n: S.cues.length, lang: data.language || '?' }), 'ok');
    if (data.fallback) toast(t('toast.gpuFallback', null, { msg: oneLine(data.fallback) }));
    setStatus(t('toast.transcribeDone') + ' · ' + (data.device === 'cuda' ? 'CUDA' : 'CPU'));
  } catch (e) {
    setStatus(t('toast.transcribeFailed'));
    if (S.partial && S.cues.length) {
      renderCues(); stats();
      try { await saveProject(); } catch (err) {}
      updatePartialUI();
      toast(t('toast.recognizeFailedPartial', null, { msg: e.message, n: S.cues.length }), 'err');
    } else {
      toast(t('toast.recognizeFailed', null, { msg: e.message }), 'err');
    }
  }
}

function updatePartialUI() {
  const btn = $('#btnResume');
  if (!btn) return;
  const show = !!(S.partial && S.path && S.cues.length);
  btn.style.display = show ? '' : 'none';
  if (show) {
    const last = S.cues[S.cues.length - 1];
    btn.title = t('top.resumeTip', null, { at: fmt(last.end).slice(0, 8) });
  }
}

async function resumeRecognition() {
  if (BATCH.running) { toast(t('toast.batchBusy'), 'err'); return; }
  if (!S.path || !S.partial || !S.cues.length) return;
  const model = $('#selModel').value;
  const installedList = S.models.filter(m => m.installed);
  if (!installedList.length) { toast(t('toast.noModelInstalled'), 'err'); renderModels(); openModal($('#mModels')); return; }
  if (!model) { toast(t('toast.needModel'), 'err'); return; }
  const installed = (S.models.find(m => m.id === model) || {}).installed;
  if (!installed) { toast(t('toast.modelNotDownloaded'), 'err'); return; }
  const last = S.cues[S.cues.length - 1];
  const duration = Number(S.info?.duration || video.duration || 0);
  if (duration > 0 && last.end >= duration - 0.2) {
    S.partial = false;
    updatePartialUI();
    markDirty();
    toast(t('toast.noRemain'), 'ok');
    return;
  }
  const prompt = S.cues.slice(-2).map(c => c.text || c.text2 || '').filter(Boolean).join(' ');
  setStatus(t('toast.resuming'));
  try {
    const data = await startJob('/api/jobs/resume', {
      path: S.path, start: last.end, end: duration, model,
      language: $('#selLang').value, prompt,
    }, { title: t('job.resume') });
    const got = (data.cues || []).filter(c => c.text);
    snapshot();
    S.cues = S.cues.concat(got);
    S.sel.clear();
    S.partial = false;
    fixOverlaps();
    renderCues(); stats(); markDirty(); updatePartialUI();
    await saveProject();
    toast(t('toast.resumeDone', null, { n: got.length }), 'ok');
    if (data.fallback) toast(t('toast.gpuFallback', null, { msg: oneLine(data.fallback) }));
    setStatus(t('toast.transcribeDone') + ' · ' + (data.device === 'cuda' ? 'CUDA' : 'CPU'));
  } catch (e) {
    setStatus(t('toast.transcribeFailed'));
    updatePartialUI();
    toast(t('toast.resumeFailed', null, { msg: e.message }), 'err');
  }
}

/* ------------------------------------------------------- project manager */

function projectFileFor(path) {
  return path ? path.replace(/\.[^\\/.]+$/, '') + '.ssub.json' : '';
}

function rememberRecent(path) {
  if (!S.cfg) return;
  if (!S.cfg.ui) S.cfg.ui = {};
  const old = Array.isArray(S.cfg.ui.recent) ? S.cfg.ui.recent : [];
  S.cfg.ui.recent = [path, ...old.filter(p => p && p !== path)].slice(0, 12);
  S.cfg.ui.last_video = path;
  api('/api/config', { ...S.cfg, ui: S.cfg.ui });
}

function openProject() {
  renderRecentProjects();
  renderProjectCurrent();
  loadProjectHistory();
  openModal($('#mProject'));
}

function _projectEmpty(box, text) {
  const d = document.createElement('div');
  d.className = 'hint project-empty';
  d.textContent = text;
  box.appendChild(d);
}

function renderRecentProjects() {
  const box = $('#recentList');
  box.textContent = '';
  const recent = Array.isArray(S.cfg?.ui?.recent) ? S.cfg.ui.recent : [];
  if (!recent.length) { _projectEmpty(box, t('project.noRecent')); return; }
  for (const p of recent) {
    const row = document.createElement('div');
    row.className = 'project-row';
    const info = document.createElement('div');
    info.className = 'grow';
    const name = document.createElement('span');
    name.className = 'project-name';
    name.textContent = p.replace(/^.*[\\/]/, '') + (p === S.path ? ' · ' + t('project.currentTag') : '');
    const pathEl = document.createElement('span');
    pathEl.className = 'project-path';
    pathEl.textContent = p;
    pathEl.title = p;
    info.append(name, pathEl);
    const btn = document.createElement('button');
    btn.className = 'sm';
    btn.textContent = t('project.open');
    btn.addEventListener('click', () => {
      closeModal($('#mProject'));
      openVideo(p);
    });
    row.append(info, btn);
    box.appendChild(row);
  }
}

function renderProjectCurrent() {
  const cur = $('#projectCurrent');
  const saveAs = $('#btnProjectSaveAs');
  const folder = $('#btnProjectFolder');
  if (!S.path) {
    cur.textContent = t('project.noVideo');
    saveAs.disabled = true;
    folder.disabled = true;
    return;
  }
  cur.textContent = t('project.currentFile', null, { path: projectFileFor(S.path) });
  saveAs.disabled = !S.cues.length;
  folder.disabled = false;
}

async function loadProjectHistory() {
  const box = $('#projectHistory');
  box.textContent = '';
  if (!S.path) { _projectEmpty(box, t('project.noVideoHistory')); return; }
  const path = S.path;
  const d = document.createElement('div');
  d.className = 'hint project-empty';
  d.textContent = t('project.loading');
  box.appendChild(d);
  let r;
  try { r = await api('/api/project/history?path=' + encodeURIComponent(path)); }
  catch (e) { r = { ok: false, error: e.message }; }
  if (S.path !== path) return;
  box.textContent = '';
  if (!r.ok) { _projectEmpty(box, t('project.historyError', null, { msg: r.error || '' })); return; }
  const items = r.items || [];
  if (!items.length) { _projectEmpty(box, t('project.noHistory')); return; }
  for (const item of items) {
    const row = document.createElement('div');
    row.className = 'project-row';
    const info = document.createElement('div');
    info.className = 'grow';
    const name = document.createElement('span');
    name.className = 'project-name';
    let when = String(item.time);
    try {
      when = new Date(item.time * 1000).toLocaleString(I18n.language === 'en' ? 'en-US' : 'zh-CN');
    } catch (e) {}
    name.textContent = when;
    const pathEl = document.createElement('span');
    pathEl.className = 'project-path';
    pathEl.textContent = item.name;
    info.append(name, pathEl);
    const size = document.createElement('span');
    size.className = 'project-meta';
    size.textContent = `${Math.max(1, Math.round((item.size || 0) / 1024))} KB`;
    const btn = document.createElement('button');
    btn.className = 'sm';
    btn.textContent = t('project.restore');
    btn.addEventListener('click', () => restoreHistory(item));
    row.append(info, size, btn);
    box.appendChild(row);
  }
}

async function restoreHistory(item) {
  const yes = await askConfirm(t('project.restoreTitle'), t('project.restoreAsk'));
  if (!yes) return;
  try {
    const r = await api('/api/project/restore', { path: S.path, name: item.name });
    if (!r.ok) throw new Error(r.error || t('project.restoreFailed'));
    const p = r.project || {};
    S.cues = p.cues || [];
    S.partial = !!p.partial;
    S.undo.length = 0;
    S.redo.length = 0;
    S.sel.clear();
    S.active = -1;
    if (p.model) $('#selModel').value = p.model;
    if (p.language) $('#selLang').value = p.language;
    renderCues(); stats(); updatePartialUI();
    S.dirty = false;
    $('#sbSave').textContent = t('footer.saved');
    toast(t('toast.projectRestored'), 'ok');
    renderProjectCurrent();
    loadProjectHistory();
  } catch (e) {
    toast(t('toast.restoreFailed', null, { msg: e.message }), 'err');
  }
}

async function pickProjectCopy() {
  if (window.pywebview?.api?.save_project) {
    return await window.pywebview.api.save_project(baseName(), defaultDir(), I18n.language);
  }
  const r = await api('/api/dialog', {
    kind: 'save', ext: 'ssub.json', name: `${baseName()}.ssub.json`, dir: defaultDir(),
  });
  return r.path || '';
}

async function saveProjectCopy() {
  if (!S.path || !S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  const dest = await pickProjectCopy();
  if (!dest) return;
  const r = await api('/api/project/save', { path: S.path, project: projectPayload(), dest });
  if (!r.ok) { toast(t('toast.projectSaveAsFailed', null, { msg: r.error }), 'err'); return; }
  toast(t('toast.projectSavedAs', null, { path: r.path }), 'ok');
}

function openProjectFolder() {
  if (!S.path) return;
  api('/api/reveal', { path: defaultDir() });
}

async function clearCache() {
  const yes = await askConfirm(t('project.clearCacheTitle'), t('project.clearCacheAsk'));
  if (!yes) return;
  try {
    const r = await api('/api/cache/clear', {});
    if (!r.ok) throw new Error(r.error || t('project.cacheClearFailed'));
    toast(t('toast.cacheCleared', null, { mb: ((r.freed || 0) / 1048576).toFixed(1) }), 'ok');
  } catch (e) {
    toast(t('toast.cacheClearFailed', null, { msg: e.message }), 'err');
  }
}

/* ------------------------------------------------------------- batch queue */

const BATCH = {
  items: [],
  running: false,
  stopRequested: false,
  currentJobId: null,
  currentES: null,
  opts: null,
  seq: 0,
};
let batchRenderTimer = null;

function batchStatusText(item) {
  const n = item.cuesCount || (item.cues ? item.cues.length : 0) || 0;
  if (item.status === 'running') return `${t('batch.status.running')} ${Math.round((item.progress || 0) * 100)}%`;
  if (item.status === 'done') return `${t('batch.status.done')} · ${t('batch.cueCount', null, { n })}`;
  if (item.status === 'partial') return `${t('batch.status.partial')} · ${t('batch.cueCount', null, { n })}`;
  if (item.status === 'error') return t('batch.status.error');
  if (item.status === 'skipped') return t('batch.status.skipped');
  return t('batch.status.pending');
}

function scheduleBatchRender() {
  if (batchRenderTimer) return;
  batchRenderTimer = setTimeout(() => {
    batchRenderTimer = null;
    renderBatchList();
  }, 120);
}

function renderBatchControls() {
  const mSel = $('#batchModel');
  const lSel = $('#batchLang');
  if (!mSel || !lSel) return;
  const prevModel = mSel.value;
  const prevLang = lSel.value;
  mSel.innerHTML = $('#selModel').innerHTML;
  lSel.innerHTML = $('#selLang').innerHTML;
  if (prevModel && [...mSel.options].some(o => o.value === prevModel && !o.disabled)) mSel.value = prevModel;
  else mSel.value = $('#selModel').value;
  if (prevLang && [...lSel.options].some(o => o.value === prevLang)) lSel.value = prevLang;
  else lSel.value = $('#selLang').value;
}

function renderBatchControlsState() {
  const running = BATCH.running;
  for (const id of ['batchModel', 'batchLang', 'batchExportSrt', 'batchSkipExisting', 'batchAdd', 'batchClear']) {
    const el = $('#' + id);
    if (el) el.disabled = running;
  }
  const start = $('#batchStart');
  const stop = $('#batchStop');
  if (start) {
    start.style.display = running ? 'none' : '';
    start.disabled = !BATCH.items.some(x => x.status === 'pending');
  }
  if (stop) {
    stop.style.display = running ? '' : 'none';
    stop.disabled = !running || BATCH.stopRequested;
  }
  const btn = $('#btnBatch');
  if (btn) btn.classList.toggle('busy', running);
}

function renderBatchList() {
  const box = $('#batchList');
  if (!box) return;
  const items = BATCH.items;
  const pending = items.filter(x => x.status === 'pending' || x.status === 'running').length;
  const done = items.filter(x => x.status === 'done').length;
  const failed = items.filter(x => x.status === 'error' || x.status === 'partial').length;
  const skipped = items.filter(x => x.status === 'skipped').length;
  const summary = $('#batchSummary');
  if (summary) summary.textContent = t('batch.summary', null, { total: items.length, done, pending, failed, skipped });
  renderBatchControlsState();
  box.textContent = '';
  if (!items.length) {
    const empty = document.createElement('div');
    empty.className = 'hint batch-empty';
    empty.textContent = t('batch.empty');
    box.appendChild(empty);
    return;
  }
  const frag = document.createDocumentFragment();
  for (const item of items) {
    const row = document.createElement('div');
    row.className = 'batch-item ' + item.status;
    const main = document.createElement('div');
    main.className = 'batch-main';
    const head = document.createElement('div');
    head.className = 'batch-head';
    const name = document.createElement('span');
    name.className = 'batch-name';
    name.textContent = item.name;
    name.title = item.path;
    const state = document.createElement('span');
    state.className = 'batch-state';
    state.textContent = batchStatusText(item);
    head.append(name, state);
    const pathEl = document.createElement('div');
    pathEl.className = 'batch-path';
    pathEl.textContent = item.path;
    pathEl.title = item.path;
    const bar = document.createElement('div');
    bar.className = 'progress';
    const fill = document.createElement('div');
    fill.style.width = `${Math.max(0, Math.min(100, Math.round((item.progress || 0) * 100)))}%`;
    bar.appendChild(fill);
    main.append(head, pathEl, bar);
    if (item.message) {
      const msg = document.createElement('div');
      msg.className = 'batch-msg';
      msg.textContent = item.message;
      msg.title = item.message;
      main.appendChild(msg);
    }
    const actions = document.createElement('div');
    actions.className = 'batch-actions';
    if (!BATCH.running) {
      if (item.status === 'error') {
        const retry = document.createElement('button');
        retry.className = 'sm';
        retry.textContent = t('batch.retry');
        retry.addEventListener('click', () => {
          if (BATCH.running) return;
          item.status = 'pending';
          item.progress = 0;
          item.message = '';
          item.cues = [];
          item.cuesCount = 0;
          item.output = '';
          renderBatchList();
        });
        actions.appendChild(retry);
      }
      if (item.status === 'done' || item.status === 'partial') {
        const open = document.createElement('button');
        open.className = 'sm';
        open.textContent = t('batch.open');
        open.addEventListener('click', () => {
          if (BATCH.running) return;
          closeModal($('#mBatch'));
          openVideo(item.path);
        });
        actions.appendChild(open);
      }
      if (item.status !== 'running') {
        const del = document.createElement('button');
        del.className = 'sm';
        del.textContent = t('batch.remove');
        del.addEventListener('click', () => {
          if (BATCH.running) return;
          BATCH.items = BATCH.items.filter(x => x !== item);
          renderBatchList();
        });
        actions.appendChild(del);
      }
    }
    row.append(main, actions);
    frag.appendChild(row);
  }
  box.appendChild(frag);
}

function openBatch() {
  renderBatchControls();
  renderBatchList();
  openModal($('#mBatch'));
}

function addBatchPaths(paths) {
  if (BATCH.running) return;
  if (!Array.isArray(paths)) paths = paths ? [paths] : [];
  let added = 0;
  for (const raw of paths) {
    const p = String(raw || '').trim();
    if (!p) continue;
    if (BATCH.items.some(x => x.path.toLowerCase() === p.toLowerCase())) continue;
    BATCH.items.push({
      id: ++BATCH.seq,
      path: p,
      name: p.split(/[\\/]/).pop(),
      status: 'pending',
      progress: 0,
      message: '',
      cues: [],
      cuesCount: 0,
      output: '',
    });
    added++;
  }
  if (added) scheduleBatchRender();
  else if (paths.length) toast(t('toast.batchNothingAdded'));
}

async function batchAddFiles() {
  if (BATCH.running) return;
  let paths = [];
  try {
    if (window.pywebview?.api?.open_batch_videos) {
      paths = await window.pywebview.api.open_batch_videos(I18n.language);
    } else {
      const r = await api('/api/dialog', { kind: 'open_batch' });
      paths = r.paths || (r.path ? [r.path] : []);
    }
  } catch (e) {
    toast(t('toast.batchAddFailed', null, { msg: e.message }), 'err');
    return;
  }
  addBatchPaths(paths);
}

function batchClear() {
  if (BATCH.running) return;
  BATCH.items = [];
  renderBatchList();
}

async function stopBatchQueue() {
  if (!BATCH.running) return;
  BATCH.stopRequested = true;
  const active = BATCH.items.find(x => x.status === 'running');
  if (active) active.message = t('batch.stopping');
  renderBatchControlsState();
  scheduleBatchRender();
  if (BATCH.currentJobId) {
    try { await api(`/api/jobs/${BATCH.currentJobId}/cancel`, {}); } catch (e) {}
  }
}

function runBatchTranscribe(item, opts) {
  return new Promise(async (resolve, reject) => {
    let started;
    try {
      started = await api('/api/jobs/transcribe', {
        path: item.path, model: opts.model, language: opts.language,
      });
    } catch (e) {
      reject(e);
      return;
    }
    if (!started.ok || !started.job) {
      reject(new Error(started.error || t('toast.jobStartFailed')));
      return;
    }
    BATCH.currentJobId = started.job;
    if (BATCH.stopRequested) {
      try { await api(`/api/jobs/${started.job}/cancel`, {}); } catch (e) {}
    }
    const es = new EventSource(`/api/jobs/${started.job}/stream`);
    BATCH.currentES = es;
    let finished = false;
    es.onmessage = (ev) => {
      let m;
      try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.type === 'progress') {
        item.progress = Number(m.value) || 0;
        item.message = m.text || '';
        scheduleBatchRender();
      } else if (m.type === 'segment') {
        if (m.cue) item.cues.push(m.cue);
      } else if (m.type === 'done') {
        finished = true;
        try { es.close(); } catch (e) {}
        BATCH.currentES = null;
        resolve(m.data || {});
      } else if (m.type === 'error') {
        finished = true;
        try { es.close(); } catch (e) {}
        BATCH.currentES = null;
        reject(new Error(m.message || t('toast.jobStartFailed')));
      }
    };
    es.onerror = () => {
      if (!finished) {
        finished = true;
        try { es.close(); } catch (e) {}
        BATCH.currentES = null;
        reject(new Error(t('toast.connectionLost')));
      }
    };
  });
}

async function processBatchItem(item, opts) {
  item.status = 'running';
  item.progress = 0;
  item.message = '';
  item.cues = [];
  item.cuesCount = 0;
  item.output = '';
  scheduleBatchRender();
  let stage = 'transcribe';
  try {
    if (opts.skipExisting) {
      const p = await api('/api/project/load?path=' + encodeURIComponent(item.path));
      if (p.ok && p.project && (p.project.cues || []).length) {
        item.status = 'skipped';
        item.progress = 1;
        item.message = t('batch.skippedExisting');
        return;
      }
    }
    const data = await runBatchTranscribe(item, opts);
    const cues = Array.isArray(data.cues) ? data.cues : item.cues;
    item.cues = cues;
    stage = 'save';
    const save = await api('/api/project/save', {
      path: item.path,
      project: {
        cues,
        savedAt: Date.now(),
        model: opts.model,
        language: opts.language,
        info: data.media || null,
        partial: false,
      },
    });
    if (!save.ok) throw new Error(save.error || t('batch.saveFailed'));
    item.cuesCount = cues.length;
    stage = 'export';
    let warning = '';
    if (opts.exportSrt) {
      const out = item.path.replace(/\.[^\\/.]+$/, '') + '.srt';
      try {
        const exp = await api('/api/export', { cues, format: 'srt', path: out, options: { bilingual: false } });
        if (!exp.ok) warning = t('batch.exportWarn', null, { msg: exp.error || '' });
        else item.output = exp.path || out;
      } catch (e) {
        warning = t('batch.exportWarn', null, { msg: e.message });
      }
    }
    item.status = 'done';
    item.progress = 1;
    item.message = warning;
  } catch (e) {
    const savePartial = async () => {
      if (!item.cues.length) return;
      try {
        await api('/api/project/save', {
          path: item.path,
          project: {
            cues: item.cues,
            savedAt: Date.now(),
            model: opts.model,
            language: opts.language,
            info: null,
            partial: true,
          },
        });
      } catch (err) {}
    };
    if (BATCH.stopRequested && stage === 'transcribe') {
      if (item.cues.length) {
        item.status = 'partial';
        item.message = t('batch.stopped');
        await savePartial();
      } else {
        item.status = 'pending';
        item.message = t('batch.stopped');
        item.progress = 0;
      }
    } else if (stage === 'transcribe' && item.cues.length) {
      item.status = 'partial';
      item.message = e.message || '';
      await savePartial();
    } else {
      item.status = 'error';
      item.message = e.message || t('batch.status.error');
    }
  } finally {
    BATCH.currentJobId = null;
    BATCH.currentES = null;
    scheduleBatchRender();
  }
}

async function startBatchQueue() {
  if (BATCH.running) return;
  if (S.job) { toast(t('toast.jobBusy'), 'err'); return; }
  const pending = BATCH.items.filter(x => x.status === 'pending');
  if (!pending.length) { toast(t('toast.batchNothing')); return; }
  const model = $('#batchModel').value;
  if (!model) { toast(t('toast.needModel'), 'err'); return; }
  const installed = (S.models.find(m => m.id === model) || {}).installed;
  if (!installed) { toast(t('toast.modelNotDownloaded'), 'err'); return; }
  const opts = {
    model,
    language: $('#batchLang').value,
    exportSrt: $('#batchExportSrt').checked,
    skipExisting: $('#batchSkipExisting').checked,
  };
  BATCH.running = true;
  BATCH.stopRequested = false;
  BATCH.opts = opts;
  renderBatchList();
  try {
    for (const item of BATCH.items) {
      if (BATCH.stopRequested) break;
      if (item.status !== 'pending') continue;
      await processBatchItem(item, opts);
    }
  } finally {
    const stoppedIncomplete = BATCH.stopRequested
      && BATCH.items.some(x => x.status === 'pending' || x.status === 'partial');
    if (BATCH.currentES) { try { BATCH.currentES.close(); } catch (e) {} }
    BATCH.currentJobId = null;
    BATCH.currentES = null;
    BATCH.running = false;
    BATCH.stopRequested = false;
    renderBatchList();
    if (stoppedIncomplete) {
      toast(t('toast.batchStopped'), '');
    } else {
      const done = BATCH.items.filter(x => x.status === 'done').length;
      const failed = BATCH.items.filter(x => x.status === 'error' || x.status === 'partial').length;
      toast(t('toast.batchFinished', null, { done, failed }), failed ? '' : 'ok');
    }
  }
}

async function redoSelection() {
  if (!S.path || !S.cues.length) return;
  const idx = [...S.sel].sort((a, b) => a - b);
  if (!idx.length) { toast(t('toast.redoNeedSel'), 'err'); return; }
  const first = idx[0], last = idx[idx.length - 1];
  const start = S.cues[first].start, end = S.cues[last].end;
  const ctx = [];
  if (first > 0) ctx.push(S.cues[first - 1].text);
  if (last + 1 < S.cues.length) ctx.push(S.cues[last + 1].text);
  try {
    const data = await startJob('/api/jobs/retranscribe', {
      path: S.path, start, end, model: $('#selModel').value,
      language: $('#selLang').value, prompt: ctx.join(''),
    }, { title: t('job.retranscribeSel', null, { n: idx.length }) });
    const got = (data.cues || []).filter(c => c.text);
    if (!got.length) { toast(t('toast.redoNoText'), 'err'); return; }
    snapshot();
    S.cues.splice(first, last - first + 1, ...got.map(c => ({ ...c, edited: true })));
    S.sel.clear();
    fixOverlaps();
    renderCues(); stats(); markDirty();
    toast(t('toast.redoReplacedN', null, { n: got.length }), 'ok');
  } catch (e) {
    toast(t('toast.redoFailed', null, { msg: e.message }), 'err');
  }
}

async function redoCue(i) {
  const c = S.cues[i];
  if (!c || !S.path) return;
  const model = $('#selModel').value;
  const ctx = [];
  for (let k = Math.max(0, i - 2); k <= Math.min(S.cues.length - 1, i + 2); k++) {
    if (k !== i) ctx.push(S.cues[k].text);
  }
  const prompt = ctx.join('');
  setStatus(t('status.retranscribing', null, { n: i + 1 }));
  try {
    const data = await startJob('/api/jobs/retranscribe', {
      path: S.path, start: c.start, end: c.end, model,
      language: $('#selLang').value, prompt,
    }, { title: t('job.retranscribe', null, { n: i + 1 }) });
    if (data.text) {
      snapshot();
      S.cues[i].text = data.text;
      S.cues[i].edited = true;
      delete S.cues[i].locked;
      if (data.cues && data.cues.length) S.cues[i].conf = Math.min(...data.cues.map(x => x.conf));
      renderCues(); markDirty();
      toast(t('toast.redoReplaced'), 'ok');
    }
    setStatus(t('footer.ready'));
  } catch (e) {
    toast(t('toast.retranscribeFailed', null, { msg: e.message }), 'err');
  }
}

/* ------------------------------------------------------------------ export */

function defaultDir() {
  if (!S.path) return '';
  return S.path.replace(/[\\/][^\\/]+$/, '');
}

function baseName() {
  if (!S.path) return 'subtitle';
  return S.path.replace(/^.*[\\/]/, '').replace(/\.[^.]+$/, '');
}

function openExport() {
  if (!S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  $('#exDir').value = S.cfg.output_dir || defaultDir();
  $('#exName').value = baseName();
  $('#exBilingual').checked = S.cues.some(c => c.text2);
  $('#exTime').checked = false;
  $('#exCompose').checked = false;
  updateExportPreview();
  openModal($('#mExport'));
}

function updateExportPreview() {
  const fmt = $('#exFormat').value;
  const para = $('#exCompose').checked && (fmt === 'docx' || fmt === 'txt');
  $('#exCompose').disabled = !(fmt === 'docx' || fmt === 'txt');
  $('#exPreview').textContent = t(para ? 'export.previewCompose' : 'export.preview',
    null, { n: S.cues.length, fmt: fmt.toUpperCase() });
}

async function doExport(openAfter) {
  const fmt = $('#exFormat').value;
  const dir = $('#exDir').value.trim() || defaultDir();
  const name = ($('#exName').value.trim() || baseName());
  const out = `${dir}\\${name}.${fmt}`;
  const opts = { bilingual: $('#exBilingual').checked, with_time: $('#exTime').checked, title: S.cfg.docx?.title || name };
  if (fmt === 'ass') opts.style = { ...(S.cfg.burn || {}) };
  if ($('#exCompose').checked && (fmt === 'docx' || fmt === 'txt')) {
    if (!aiConfigured()) {
      toast(t('toast.aiNotConfigured'), 'err');
      return;
    }
    try {
      const data = await startJob('/api/jobs/compose', { cues: S.cues, ai: S.cfg.ai },
        { title: t('ai.job.compose') });
      const paras = data.paragraphs || [];
      if (!paras.length) { toast(t('toast.aiEmpty'), 'err'); return; }
      opts.paragraphs = paras;
      toast(t('toast.aiComposeDone', null, { n: paras.length }), 'ok');
    } catch (e) {
      toast(t('toast.aiComposeFailed', null, { msg: e.message }), 'err');
      return;
    }
  }
  const r = await api('/api/export', { cues: S.cues, format: fmt, path: out, options: opts });
  if (!r.ok) { toast(t('toast.exportFailed', null, { msg: r.error }), 'err'); return; }
  toast(t('toast.exported', null, { path: r.path }), 'ok');
  closeModal($('#mExport'));
  if (openAfter) await api('/api/reveal', { path: r.path });
}

async function pickSave(ext, name) {
  if (window.pywebview?.api?.save_as) {
    return await window.pywebview.api.save_as(ext, name, S.cfg.output_dir || defaultDir(), I18n.language);
  }
  const r = await api('/api/dialog', { kind: 'save', ext, name: `${name}.${ext}`, dir: S.cfg.output_dir || defaultDir() });
  return r.path || '';
}

/* -------------------------------------------------------------------- burn */

function openBurn() {
  if (!S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  const st = S.cfg.burn || {};
  $('#bnOut').value = `${defaultDir()}\\${baseName()}_${t('burn.outSuffix')}.mp4`;
  $('#bnColor').value = st.color || '#FFFFFF';
  $('#bnSize').value = st.size || 22;
  $('#bnOutline').value = st.outline ?? 2;
  $('#bnMargin').value = st.margin_v ?? 36;
  $('#bnBilingual').checked = false;
  $('#bnSoft').checked = !!st.soft;
  $('#bnEncoder').value = st.encoder || 'auto';
  syncEncoderOptions();
  openModal($('#mBurn'));
}

async function doBurn() {
  const out = $('#bnOut').value.trim();
  if (!out) { toast(t('toast.burnNoOut'), 'err'); return; }
  const style = {
    ...S.cfg.burn,
    color: $('#bnColor').value,
    size: Number($('#bnSize').value),
    outline: Number($('#bnOutline').value),
    margin_v: Number($('#bnMargin').value),
    encoder: $('#bnEncoder').value,
    soft: $('#bnSoft').checked,
  };
  closeModal($('#mBurn'));
  try {
    const data = await startJob('/api/jobs/burn', {
      path: S.path, out, cues: S.cues, style, bilingual: $('#bnBilingual').checked,
    }, { title: t('job.burn') });
    toast(t('toast.burnDone', null, { path: data.path }), 'ok');
    await api('/api/reveal', { path: data.path });
  } catch (e) {
    toast(t('toast.burnFailed', null, { msg: e.message }), 'err');
  }
}

/* ---------------------------------------------------------------------- AI */

function openAI() {
  if (!S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  const cfg = S.cfg.ai || {};
  $('#aiStatus').textContent = cfg.api_key
    ? t('ai.current', null, { base: cfg.base_url, model: cfg.model })
    : t('ai.status');
  $('#aiTargetRow').style.display = $('#aiMode').value === 'translate' ? '' : 'none';
  openModal($('#mAI'));
}

function aiConfigured() {
  const a = (S.cfg && S.cfg.ai) || {};
  return !!(a.api_key && a.base_url);
}

function oneLine(text) {
  return String(text || '').replace(/\s*\n\s*/g, ' · ');
}

function aiFormCfg() {
  return {
    base_url: $('#aiBase').value.trim(),
    api_key: $('#aiKey').value.trim(),
    model: $('#aiModel').value.trim(),
    temperature: Number($('#aiTemp').value) || 0,
  };
}

function toggleKeyVisible() {
  const el = $('#aiKey');
  const btn = $('#btnAiKeyEye');
  const show = el.type === 'password';
  el.type = show ? 'text' : 'password';
  btn.textContent = show ? '🙈' : '👁';
  btn.classList.toggle('on', show);
  btn.title = show ? t('toast.eyeHide') : t('toast.eyeShow');
}

/** 一眼核对 Key：位数 + 首尾字符 + 常见格式问题 */
function aiKeySummary() {
  const hint = $('#aiKeyHint');
  const key = $('#aiKey').value;
  if (!key) {
    hint.textContent = t('toast.keyEmptyHint');
    hint.style.color = '';
    return;
  }
  const warns = [];
  if (/\s/.test(key)) warns.push(t('toast.keyWarnSpace'));
  if (key !== key.trim()) warns.push(t('toast.keyWarnTrim'));
  if (key.length < 20) warns.push(t('toast.keyWarnShort'));
  const base = ($('#aiBase').value || '').toLowerCase();
  if (base.includes('deepseek.com') && !key.startsWith('sk-')) {
    warns.push(t('toast.keyWarnNotSk'));
  }
  const head = key.slice(0, Math.min(4, key.length));
  const tail = key.slice(-4);
  hint.textContent = t('toast.keySummary', null, { n: key.length, head, tail })
    + (warns.length ? ` · ⚠ ${warns.join('、')}` : '');
  hint.style.color = warns.length ? 'var(--warn)' : '';
}

/** Pull the endpoint's model list into the datalist so the field can be picked, not typed. */
async function fetchAiModels(silent) {
  const msg = $('#aiModelsMsg');
  const cfg = aiFormCfg();
  if (!cfg.base_url) { msg.textContent = t('toast.aiNeedBase'); return []; }
  msg.textContent = t('toast.aiFetching');
  const r = await api('/api/ai/models', { ai: cfg });
  if (!r.ok) {
    msg.textContent = t('toast.aiFetchFail', null, { msg: oneLine(r.error) });
    msg.title = r.error || '';
    if (!silent) toast(t('toast.aiModelFail', null, { msg: oneLine(r.error) }), 'err');
    return [];
  }
  const list = r.models || [];
  const dl = $('#aiModelList');
  dl.innerHTML = '';
  for (const id of list) {
    const o = document.createElement('option');
    o.value = id;
    dl.appendChild(o);
  }
  const cur = $('#aiModel').value.trim();
  if (list.length && !list.includes(cur)) $('#aiModel').value = list[0];
  msg.textContent = t('toast.aiModelsCount', null, { n: list.length, list: list.slice(0, 8).join(' / ') + (list.length > 8 ? ' …' : '') });
  msg.title = list.join('\n');
  if (!silent) toast(t('toast.aiModelsOk', null, { n: list.length }), 'ok');
  return list;
}

function openSettingsTab(tab) {
  fillSettings();
  $$('#setTabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === tab));
  $$('.tab-pane').forEach(p => { p.style.display = p.dataset.pane === tab ? '' : 'none'; });
  openModal($('#mSettings'));
  if (tab === 'caption') requestAnimationFrame(updateStylePreview);
}

/** Run polish/translate over an explicit list of cue indexes and write the result back.
 *  Locked cues are skipped unless `force` is set (explicit single-cue run). */
async function runAI(idxs, { mode = 'polish', write = 'text', target = 'English', title = '', force = false } = {}) {
  const all = idxs.filter(i => S.cues[i]);
  if (!all.length) throw new Error(t('toast.aiNoCues'));
  const run = force ? all : all.filter(i => !S.cues[i].locked);
  const skipped = all.length - run.length;
  if (!run.length) return { changed: 0, skipped };
  const subset = run.map(i => S.cues[i]);
  const data = await startJob('/api/jobs/ai', {
    cues: subset, mode, target_lang: target, start: 0, end: subset.length, ai: S.cfg.ai,
  }, { title: title || t(mode === 'translate' ? 'ai.job.translate' : 'ai.job.polish') });
  const items = data.items || {};
  snapshot();
  let changed = 0;
  for (const [k, v] of Object.entries(items)) {
    const cue = S.cues[run[Number(k)]];
    if (!cue || !v) continue;
    if (write === 'text2') {
      if (cue.text2 === v) continue;
      cue.text2 = v;
    } else {
      if (cue.text === v) continue;
      cue.text = v;
      cue.edited = true;
    }
    changed++;
  }
  renderCues(); stats(); markDirty();
  return { changed, skipped };
}

async function doAI() {
  const mode = $('#aiMode').value;
  const scope = $('#aiScope').value;
  const write = $('#aiWrite').value;
  let idxs;
  if (scope === 'cur') {
    if (S.active < 0) { toast(t('toast.selectedOnly'), 'err'); return; }
    idxs = [S.active];
  } else if (scope === 'sel') {
    if (!S.sel.size) { toast(t('toast.noSelection'), 'err'); return; }
    idxs = [...S.sel].sort((a, b) => a - b);
  } else {
    idxs = S.cues.map((c, i) => i);
  }
  closeModal($('#mAI'));
  try {
    const { changed: n, skipped } = await runAI(idxs, {
      mode, write, target: $('#aiTarget').value, force: scope === 'cur',
    });
    let msg;
    if (n && skipped) msg = t('toast.aiUpdatedSkipped', null, { n, m: skipped });
    else if (n) msg = t('toast.aiUpdated', null, { n });
    else if (skipped) msg = t('toast.aiSkipped', null, { m: skipped });
    else msg = t('toast.aiUpdated', null, { n: 0 });
    toast(msg, n ? 'ok' : '');
  } catch (e) {
    toast(t('toast.aiFailed', null, { msg: e.message }), 'err');
  }
}

/** One-click fix: AI polish the selected cues (or everything) in place. */
async function quickPolish() {
  if (!S.cues.length) { toast(t('toast.needCues'), 'err'); return; }
  if (!aiConfigured()) {
    toast(t('toast.aiNotConfiguredShort'), 'err');
    openSettingsTab('ai');
    return;
  }
  const sel = [...S.sel].sort((a, b) => a - b);
  const idxs = sel.length ? sel : S.cues.map((c, i) => i);
  const eligible = idxs.filter(i => !S.cues[i].locked);
  const skipped = idxs.length - eligible.length;
  if (!eligible.length) { toast(t('toast.aiAllLocked'), 'err'); return; }
  const scope = sel.length ? t('toast.scopeSelected', null, { n: eligible.length })
    : t('toast.scopeAll', null, { n: eligible.length });
  const ok = await askConfirm(t('toast.aiConfirmTitle'),
    t(skipped ? 'toast.aiConfirmSkipped' : 'toast.aiConfirm', null, { scope, m: skipped }));
  if (!ok) return;
  try {
    const { changed: n } = await runAI(eligible, {
      mode: 'polish', title: `${t('ai.job.polish')} ${eligible.length}`,
    });
    let msg, statusMsg;
    if (n && skipped) {
      msg = t('toast.aiPolishedSkipped', null, { n, m: skipped });
      statusMsg = t('toast.aiPolishStatusSkipped', null, { n, m: skipped });
    } else if (n) {
      msg = t('toast.aiPolished', null, { n });
      statusMsg = t('toast.aiPolishStatus', null, { n });
    } else if (skipped) {
      msg = t('toast.aiSkipped', null, { m: skipped });
      statusMsg = t('toast.aiPolishStatusNoopSkipped', null, { m: skipped });
    } else {
      msg = t('toast.aiNoChange');
      statusMsg = t('toast.aiPolishStatusNoop');
    }
    toast(msg, n ? 'ok' : '');
    setStatus(statusMsg);
  } catch (e) {
    toast(t('toast.aiPolishFailed', null, { msg: e.message }), 'err');
    setStatus(t('toast.aiPolishFailedStatus'));
  }
}

/* ---------------------------------------------------------------- settings */

function openCaptionStyleSettings() {
  const player = $('#player');
  if (document.fullscreenElement) {
    const open = () => openSettings('caption');
    if (document.exitFullscreen) document.exitFullscreen().then(open).catch(open);
    else open();
    return;
  }
  if (player.classList.contains('pseudo-fullscreen')) {
    setPseudoFullscreen(false);
    openSettings('caption');
    return;
  }
  openSettings('caption');
}

function openSettings(tab = 'asr') {
  fillSettings();
  openModal($('#mSettings'));
  const btn = document.querySelector(`#setTabs button[data-tab="${tab}"]`);
  if (btn) btn.click();
}

function fillSettings() {
  const c = S.cfg;
  renderLanguageOptions();
  $('#cfgTheme').value = Theme.mode;
  $('#cfgModel').value = c.model;
  $('#cfgLang').value = c.language;
  $('#cfgDevice').value = c.device || 'auto';
  updateGpuUI();
  $('#cfgCompute').value = c.compute_type;
  $('#cfgThreads').value = c.cpu_threads;
  $('#cfgBeam').value = c.beam_size;
  $('#cfgVad').checked = !!c.vad;
  $('#cfgSplit').checked = c.auto_split !== false;
  $('#cfgCond').checked = !!c.condition_on_previous_text;
  $('#cfgPrompt').value = c.initial_prompt || '';
  $('#cfgGlossary').value = c.glossary || '';
  const b = c.burn || {};
  $('#cbFont').value = b.font || 'Microsoft YaHei';
  $('#cbSize').value = b.size || 22;
  $('#cbColor').value = b.color || '#FFFFFF';
  $('#cbOutlineColor').value = b.outline_color || '#000000';
  $('#cbOutline').value = b.outline ?? 2;
  $('#cbMargin').value = b.margin_v ?? 36;
  $('#cbAlign').value = String(b.alignment ?? 2);
  $('#cbBold').checked = !!b.bold;
  $('#cbCrf').value = b.crf ?? 20;
  $('#cbPreset').value = b.preset || 'veryfast';
  $('#cbEncoder').value = b.encoder || 'auto';
  syncEncoderOptions();
  $('#cbSoft').checked = !!b.soft;
  const d = c.docx || {};
  $('#dxTitle').value = d.title || '';
  $('#dxFont').value = d.font ? docxFontForDisplay(d.font) : (I18n.language === 'en' ? 'Microsoft YaHei' : '微软雅黑');
  $('#dxSize').value = d.size || 12;
  $('#dxSpacing').value = d.line_spacing || 1.5;
  $('#dxTime').checked = !!d.with_time;
  $('#dxBilingual').checked = !!d.bilingual;
  const a = c.ai || {};
  $('#aiBase').value = a.base_url || '';
  $('#aiKey').value = a.api_key || '';
  $('#aiModel').value = a.model || '';
  $('#aiTemp').value = a.temperature ?? 0.2;
  $('#aiKey').type = 'password';
  $('#btnAiKeyEye').textContent = '👁';
  $('#btnAiKeyEye').classList.remove('on');
  aiKeySummary();
  renderAbout();
}

function renderAbout() {
  const a = S.app || {};
  const name = a.name || t('app.name');
  const repo = a.github || '';
  $('#aboutText').innerHTML = `
    <div class="row" style="align-items:baseline;gap:8px">
      <b style="font-size:14px">${name}</b>
      <span class="tag ok">v${a.version || ''}</span>
    </div>
    <div class="hint" style="margin-top:6px">${t('about.offline')}</div>
    <div class="hint">
      ${t('about.license')} ${a.license || '-'} · <a href="${repo}" target="_blank" rel="noreferrer">${repo}</a>
    </div>
    <div class="hint">${t('about.shortcuts')}</div>
    <div class="row" style="margin-top:12px">
      <button class="sm" id="aboutOpenData">${t('about.openData')}</button>
      <button class="sm" id="aboutOpenModels">${t('about.openModels')}</button>
    </div>`;
  const open = (p) => { if (p) api('/api/reveal', { path: p }); };
  $('#aboutOpenData').onclick = () => open(S.cfg._data_dir);
  $('#aboutOpenModels').onclick = () => open(S.cfg._models_dir);
}

async function saveSettings() {
  const cfg = {
    ...S.cfg,
    model: $('#cfgModel').value,
    language: $('#cfgLang').value,
    compute_type: $('#cfgCompute').value,
    device: $('#cfgDevice').value,
    cpu_threads: Number($('#cfgThreads').value) || 0,
    beam_size: Number($('#cfgBeam').value) || 5,
    vad: $('#cfgVad').checked,
    auto_split: $('#cfgSplit').checked,
    condition_on_previous_text: $('#cfgCond').checked,
    initial_prompt: $('#cfgPrompt').value,
    glossary: $('#cfgGlossary').value,
    burn: {
      ...S.cfg.burn,
      font: $('#cbFont').value, size: Number($('#cbSize').value), color: $('#cbColor').value,
      outline_color: $('#cbOutlineColor').value, outline: Number($('#cbOutline').value),
      margin_v: Number($('#cbMargin').value), alignment: Number($('#cbAlign').value),
      bold: $('#cbBold').checked, crf: Number($('#cbCrf').value), preset: $('#cbPreset').value,
      encoder: $('#cbEncoder').value,
      soft: $('#cbSoft').checked,
    },
    docx: {
      ...S.cfg.docx,
      title: $('#dxTitle').value, font: $('#dxFont').value, size: Number($('#dxSize').value),
      line_spacing: Number($('#dxSpacing').value), with_time: $('#dxTime').checked,
      bilingual: $('#dxBilingual').checked,
    },
    ai: {
      ...S.cfg.ai,
      base_url: $('#aiBase').value.trim(), api_key: $('#aiKey').value.trim(),
      model: $('#aiModel').value.trim(), temperature: Number($('#aiTemp').value),
    },
  };
  const r = await api('/api/config', cfg);
  if (r.ok) S.cfg = r.config;
  $('#selModel').value = S.cfg.model;
  $('#selLang').value = S.cfg.language;
  Theme.set($('#cfgTheme').value);
  if ($('#cfgLangUI').value !== I18n.language) await switchLanguage($('#cfgLangUI').value);
  applyPreviewStyle();
  closeModal($('#mSettings'));
  toast(t('toast.settingsSaved'), 'ok');
}

function applyPreviewStyle() {
  updateCaptionStyle();
}

/* ------------------------------------------------------------------ models */

function renderModels() {
  const box = $('#modelList');
  box.innerHTML = '';
  for (const m of S.models) {
    const row = document.createElement('div');
    row.className = 'model-row';
    const info = document.createElement('div');
    info.className = 'grow';
  const label = I18n.language === 'en' ? (m.label_en || m.label) : m.label;
  info.innerHTML = `<b>${m.id}</b> <span class="tag ${m.installed ? 'ok' : 'miss'}">${m.installed ? t('models.installed') : t('models.missing')}</span><br><span class="hint">${label}</span>`;
    const btn = document.createElement('button');
    btn.className = m.installed ? 'sm' : 'sm primary';
    btn.textContent = m.installed ? t('models.redownload') : t('models.download');
    btn.addEventListener('click', () => downloadModel(m.id, btn));
    const del = document.createElement('button');
    del.className = 'sm danger';
    del.textContent = t('common.delete');
    del.disabled = !m.installed;
    del.addEventListener('click', async () => {
      const yes = await askConfirm(t('models.deleteTitle'), t('models.deleteAsk', null, { id: m.id }));
      if (!yes) return;
      await api('/api/model/remove', { id: m.id });
      await refreshState();
      renderModels();
    });
    row.append(info, btn, del);
    box.appendChild(row);
  }
}

async function downloadModel(mid, btn) {
  btn.disabled = true;
  try {
    const data = await startJob('/api/jobs/model', { id: mid }, { title: t('job.modelDownload', null, { id: mid }) });
    toast(t('toast.modelReady', null, { path: data.path }), 'ok');
    await refreshState();
    renderModels();
  } catch (e) {
    toast(t('toast.downloadFailed', null, { msg: e.message }), 'err');
  } finally {
    btn.disabled = false;
  }
}

/* -------------------------------------------------------------- small modal */

function askConfirm(title, message) {
  return new Promise(resolve => {
    const mask = document.createElement('div');
    mask.className = 'modal-mask top show';
    mask.innerHTML = `<div class="modal" style="min-width:380px">
      <h3></h3><div class="body"><div class="hint"></div></div>
      <div class="foot"><button data-no>${t('common.cancel')}</button><button class="primary" data-yes>${t('common.ok')}</button></div></div>`;
    mask.querySelector('h3').textContent = title;
    mask.querySelector('.hint').textContent = message;
    mask.querySelector('[data-no]').onclick = () => closeModal(mask, () => { mask.remove(); resolve(false); });
    mask.querySelector('[data-yes]').onclick = () => closeModal(mask, () => { mask.remove(); resolve(true); });
    document.body.appendChild(mask);
  });
}

function askText(title, label, value = '') {
  return new Promise(resolve => {
    const mask = document.createElement('div');
    mask.className = 'modal-mask top show';
    mask.innerHTML = `<div class="modal" style="min-width:420px">
      <h3></h3><div class="body"><div class="field"><label></label><input type="text" class="grow"></div></div>
      <div class="foot"><button data-no>${t('common.cancel')}</button><button class="primary" data-yes>${t('common.ok')}</button></div></div>`;
    mask.querySelector('h3').textContent = title;
    mask.querySelector('label').textContent = label;
    const inp = mask.querySelector('input');
    inp.value = value;
    setTimeout(() => { inp.focus(); inp.select(); }, 30);
    const done = (v) => closeModal(mask, () => { mask.remove(); resolve(v); });
    mask.querySelector('[data-no]').onclick = () => done(null);
    mask.querySelector('[data-yes]').onclick = () => done(inp.value);
    inp.addEventListener('keydown', e => {
      if (e.key === 'Enter') done(inp.value);
      if (e.key === 'Escape') done(null);
    });
    document.body.appendChild(mask);
  });
}

/* ------------------------------------------------------------------ wiring */

async function refreshState() {
  const st = await api('/api/state');
  if (!st.ok) return;
  S.cfg = st.config;
  S.app = st.app || {};
  S.gpu = st.gpu || {};
  S.encoders = st.encoders || [];
  S.cfg._data_dir = st.data_dir;
  S.cfg._models_dir = st.models_dir;
  S.models = st.models;
  const sel = $('#selModel');
  const prev = sel.value;
  sel.innerHTML = '';
  for (const m of S.models) {
    const o = document.createElement('option');
    o.value = m.id;
    o.textContent = m.id + (m.installed ? '' : t('models.notDownloaded'));
    o.disabled = !m.installed;
    sel.appendChild(o);
  }
  const installed = S.models.filter(m => m.installed).map(m => m.id);
  const want = installed.includes(prev) ? prev : (installed.includes(st.config.model) ? st.config.model : installed[0]);
  if (want) sel.value = want;
  else {
    const o = document.createElement('option');
    o.textContent = t('models.missing');
    o.value = '';
    sel.appendChild(o);
    setStatus(t('toast.selectModelFirst'));
  }

  const cfgSel = $('#cfgModel');
  cfgSel.innerHTML = '';
  for (const m of S.models) {
    const o = document.createElement('option');
    o.value = m.id;
    o.textContent = m.id + (m.installed ? '' : t('models.notDownloaded'));
    cfgSel.appendChild(o);
  }
  cfgSel.value = st.config.model;
  $('#selLang').value = st.config.language;
  $('#sbModel').textContent = t('footer.model') + ' ' + (want || '-');
  updateGpuUI();
  $('#sbFfmpeg').textContent = st.ffmpeg.includes('version') ? t('footer.ffmpegReady') : t('footer.ffmpegMissing');
  $('#sbFfmpeg').title = st.ffmpeg;
  syncEncoderOptions();
}

function updateGpuUI() {
  const g = S.gpu || {};
  const gpuEl = $('#sbGpu');
  if (!gpuEl) return;
  if (g.ready) {
    gpuEl.textContent = t('footer.gpuReady');
    gpuEl.title = t('footer.gpuReadyTip');
    gpuEl.className = 'pill good';
  } else if (g.driver) {
    gpuEl.textContent = t('footer.gpuMissing');
    gpuEl.title = t('footer.gpuMissingTip', null, { libs: (g.missing || []).join(', ') || '-' });
    gpuEl.className = 'pill warn';
  } else {
    gpuEl.textContent = t('footer.gpuCpu');
    gpuEl.title = t('footer.gpuCpuTip');
    gpuEl.className = 'pill off';
  }
  const line = $('#cfgGpuStatus');
  if (line) {
    if (g.ready) line.textContent = t('settings.asr.gpuReady');
    else if (g.driver) line.textContent = t('settings.asr.gpuMissing', null, { libs: (g.missing || []).join(', ') || '-' });
    else line.textContent = t('settings.asr.gpuCpu');
  }
  const btn = $('#btnGpuInstall');
  if (btn) btn.style.display = (g.driver && !g.ready) ? '' : 'none';
}

function syncEncoderOptions() {
  const usable = new Set(S.encoders || []);
  if (!usable.size) return;
  const map = { cpu: 'libx264', nvenc: 'h264_nvenc', qsv: 'h264_qsv', amf: 'h264_amf' };
  for (const sel of [$('#bnEncoder'), $('#cbEncoder')]) {
    if (!sel) continue;
    for (const opt of sel.options) {
      const codec = map[opt.value];
      if (!codec) continue;
      const ok = usable.has(codec);
      opt.disabled = !ok;
      opt.title = ok ? '' : t('encoder.unavailable');
    }
    if (sel.selectedOptions[0] && sel.selectedOptions[0].disabled) sel.value = 'auto';
  }
}

function bindUI() {
  $('#btnOpen').addEventListener('click', async () => {
    let path = '';
    if (window.pywebview?.api?.open_video) path = await window.pywebview.api.open_video(I18n.language);
    else {
      const r = await api('/api/dialog', { kind: 'open' });
      path = r.path || '';
    }
    if (path) openVideo(path);
  });

  $('#btnASR').addEventListener('click', doTranscribe);
  $('#btnResume').addEventListener('click', resumeRecognition);
  $('#btnImportSub').addEventListener('click', openSubtitle);
  $('#btnProject').addEventListener('click', openProject);
  $('#projectClose').addEventListener('click', () => closeModal($('#mProject')));
  $('#btnProjectSaveAs').addEventListener('click', saveProjectCopy);
  $('#btnProjectFolder').addEventListener('click', openProjectFolder);
  $('#btnClearCache').addEventListener('click', clearCache);
  $('#selModel').addEventListener('change', () => {
    $('#sbModel').textContent = t('footer.model') + ' ' + $('#selModel').value;
    S.cfg.model = $('#selModel').value;
    api('/api/config', S.cfg);
  });
  $('#selLang').addEventListener('change', () => {
    S.cfg.language = $('#selLang').value;
    api('/api/config', S.cfg);
  });

  $('#search').addEventListener('input', e => { S.q = e.target.value; renderCues(); });
  $$('.chip[data-filter]').forEach(btn => btn.addEventListener('click', () => {
    $$('.chip[data-filter]').forEach(b => b.classList.remove('on'));
    btn.classList.add('on');
    S.filter = btn.dataset.filter;
    renderCues();
  }));

  $('#btnSplit').addEventListener('click', () => {
    const targets = S.sel.size ? [...S.sel] : S.cues.map((c, i) => i);
    snapshot();
    let n = 0;
    for (const i of targets.sort((a, b) => b - a)) {
      if (S.cues[i] && (S.cues[i].end - S.cues[i].start) > 8) { splitCue(i); n++; }
    }
    if (!n) toast(t('toast.splitNothing'));
    S.sel.clear();
    renderCues(); stats(); markDirty();
  });
  $('#btnMerge').addEventListener('click', mergeSelected);
  $('#btnRedo').addEventListener('click', redoSelection);
  $('#btnAiPolish').addEventListener('click', quickPolish);
  $('#btnPrevLow').addEventListener('click', () => jumpLow(-1));
  $('#btnNextLow').addEventListener('click', () => jumpLow(1));
  $('#btnShift').addEventListener('click', async () => {
    const v = await askText(t('toast.shiftTitle'), t('toast.shiftPrompt'), '0.2');
    if (v === null) return;
    const d = Number(v);
    if (!isFinite(d) || !d) return;
    snapshot();
    const idx = S.sel.size ? [...S.sel] : S.cues.map((c, i) => i);
    for (const i of idx) { S.cues[i].start = Math.max(0, S.cues[i].start + d); S.cues[i].end = Math.max(0.2, S.cues[i].end + d); }
    sortCues(); renderCues(); markDirty();
    toast(t('toast.shifted', null, { d: (d > 0 ? '+' : '') + d, n: idx.length }), 'ok');
  });

  $('#btnExport').addEventListener('click', openExport);
  $('#btnFind').addEventListener('click', openFind);
  $('#btnWrap').addEventListener('click', applySmartWrap);
  $('#btnBatch').addEventListener('click', openBatch);
  $('#batchCancel').addEventListener('click', () => closeModal($('#mBatch')));
  $('#batchAdd').addEventListener('click', batchAddFiles);
  $('#batchClear').addEventListener('click', batchClear);
  $('#batchStart').addEventListener('click', startBatchQueue);
  $('#batchStop').addEventListener('click', stopBatchQueue);
  $('#mBatch').addEventListener('click', e => { if (e.target.id === 'mBatch') closeModal($('#mBatch')); });
  $('#findCancel').addEventListener('click', () => closeModal($('#mFind')));
  $('#findGo').addEventListener('click', applyFindReplace);
  $('#mFind').addEventListener('click', e => { if (e.target.id === 'mFind') closeModal($('#mFind')); });
  $('#mFind').addEventListener('input', findPreview);
  $('#mFind').addEventListener('change', findPreview);
  $('#btnQC').addEventListener('click', openQC);
  $('#qcClose').addEventListener('click', () => closeModal($('#mQC')));
  $('#qcFix').addEventListener('click', qcAutoFix);
  $('#mQC').addEventListener('click', e => { if (e.target.id === 'mQC') closeModal($('#mQC')); });
  $('#exCancel').addEventListener('click', () => closeModal($('#mExport')));
  $('#exGo').addEventListener('click', () => doExport(false));
  $('#exGoOpen').addEventListener('click', () => doExport(true));
  $('#exFormat').addEventListener('change', updateExportPreview);
  $('#exCompose').addEventListener('change', updateExportPreview);
  $('#exPickDir').addEventListener('click', async () => {
    let dir = '';
    if (window.pywebview?.api?.pick_dir) dir = await window.pywebview.api.pick_dir($('#exDir').value);
    else { const r = await api('/api/dialog', { kind: 'dir' }); dir = r.path || ''; }
    if (dir) $('#exDir').value = dir;
  });

  $('#btnBurn').addEventListener('click', openBurn);
  $('#bnCancel').addEventListener('click', () => closeModal($('#mBurn')));
  $('#bnGo').addEventListener('click', doBurn);
  $('#bnPick').addEventListener('click', async () => {
    const p = await pickSave('mp4', baseName() + '_' + t('burn.outSuffix'));
    if (p) $('#bnOut').value = p;
  });

  $('#btnAI').addEventListener('click', openAI);
  $('#aiCancel').addEventListener('click', () => closeModal($('#mAI')));
  $('#aiGo').addEventListener('click', doAI);
  $('#aiMode').addEventListener('change', () => {
    $('#aiTargetRow').style.display = $('#aiMode').value === 'translate' ? '' : 'none';
  });

  $('#btnSettings').addEventListener('click', () => openSettings('asr'));
  $('#sbGpu').addEventListener('click', () => openSettings('asr'));
  $('#btnGpuInstall').addEventListener('click', async () => {
    const yes = await askConfirm(t('settings.asr.gpuInstallTitle'), t('settings.asr.gpuInstallConfirm'));
    if (!yes) return;
    closeModal($('#mSettings'));
    try {
      const data = await startJob('/api/jobs/cuda', {}, { title: t('job.gpuInstall') });
      if (data.status) S.gpu = data.status;
      updateGpuUI();
      if (S.gpu && S.gpu.ready) toast(t('toast.gpuInstalled'), 'ok');
    } catch (e) {
      toast(t('toast.gpuInstallFailed', null, { msg: oneLine(e.message) }), 'err');
    }
  });
  $('#setCancel').addEventListener('click', () => closeModal($('#mSettings')));
  $('#setSave').addEventListener('click', saveSettings);
  $$('#setTabs button').forEach(b => b.addEventListener('click', () => {
    $$('#setTabs button').forEach(x => x.classList.remove('on'));
    b.classList.add('on');
    $$('.tab-pane').forEach(p => p.style.display = p.dataset.pane === b.dataset.tab ? '' : 'none');
    if (b.dataset.tab === 'caption') requestAnimationFrame(updateStylePreview);
  }));
  for (const id of ['cbFont', 'cbSize', 'cbColor', 'cbOutlineColor', 'cbOutline', 'cbMargin', 'cbAlign', 'cbBold']) {
    const el = $('#' + id);
    if (!el) continue;
    el.addEventListener('input', updateStylePreview);
    el.addEventListener('change', updateStylePreview);
  }
  $('#btnAiTest').addEventListener('click', async () => {
    $('#aiTestMsg').textContent = t('toast.aiTesting');
    const r = await api('/api/ai/test', { ai: { ...aiFormCfg(), temperature: 0 } });
    if (!r.ok) {
      $('#aiTestMsg').textContent = t('toast.aiConnectFail', null, { msg: oneLine(r.error) });
      $('#aiTestMsg').title = r.error || '';
      return;
    }
    $('#aiTestMsg').title = '';
    $('#aiTestMsg').textContent = t('toast.aiConnectOk', null, { msg: oneLine(r.reply) });
    await fetchAiModels(true);   // 顺便把模型列表拉下来
  });
  $('#btnAiModels').addEventListener('click', () => fetchAiModels(false));
  $('#btnAiKeyEye').addEventListener('click', toggleKeyVisible);
  $('#aiKey').addEventListener('input', aiKeySummary);
  $('#aiBase').addEventListener('input', aiKeySummary);

  $('#btnModels').addEventListener('click', () => { renderModels(); openModal($('#mModels')); });
  $('#modelsClose').addEventListener('click', () => closeModal($('#mModels')));

  $('#jobCancel').addEventListener('click', cancelJob);
  $('#jobClose').addEventListener('click', () => closeModal($('#mJob')));

  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'h' && !document.querySelector('.modal-mask.show')) {
      e.preventDefault();
      openFind();
      return;
    }
    if (e.target && e.target.matches && e.target.matches('input, textarea, [contenteditable="true"]')) return;
    if (e.key === 'Escape' && $('#player')?.classList.contains('pseudo-fullscreen')) {
      e.preventDefault();
      setPseudoFullscreen(false);
      return;
    }
    if (e.ctrlKey && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); return; }
    if (e.ctrlKey && e.key.toLowerCase() === 'y') { e.preventDefault(); redo(); return; }
    if (e.ctrlKey && e.key.toLowerCase() === 's') { e.preventDefault(); saveProject(); return; }
    if (e.ctrlKey && e.key === 'Enter') { e.preventDefault(); if (S.active >= 0) redoCue(S.active); return; }
    if (e.key === ' ') { e.preventDefault(); video.paused ? video.play() : video.pause(); return; }
    if (e.key === 'ArrowUp') { e.preventDefault(); stepCue(-1); return; }
    if (e.key === 'ArrowDown') { e.preventDefault(); stepCue(1); return; }
    if (e.key === 'ArrowLeft') { e.preventDefault(); seekTo(video.currentTime - (e.shiftKey ? 5 : 1)); return; }
    if (e.key === 'ArrowRight') { e.preventDefault(); seekTo(video.currentTime + (e.shiftKey ? 5 : 1)); return; }
    if (!document.querySelector('.modal-mask.show') && S.path && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const k = e.key.toLowerCase();
      if (k === 'f') { e.preventDefault(); toggleFullscreen(); return; }
      if (k === 'm') { e.preventDefault(); toggleMute(); return; }
      if (k === 'c') { e.preventDefault(); cycleCaptionMode(); return; }
    }
    if (e.key === 'Enter' && S.active >= 0) {
      const row = S.rows.get(S.active);
      if (row) {
        const t = row.querySelector('.txt .t1');
        if (t) startEdit(S.active, t, 'text');
      }
    }
  });

  window.addEventListener('dragover', e => { e.preventDefault(); });
  window.addEventListener('drop', async e => {
    e.preventDefault();
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (!f) return;
    const p = f.path || f.pywebviewFullPath || '';
    if (p) { openVideo(p); return; }
    // 桌面窗口里路径由 pywebview 的 DOM drop 事件补全（main.py 的 bind_drop），这里不要报错
    if (!window.pywebview) toast(t('toast.browserNoPath'), 'err');
  });

  // main.py 的 drop 回调通过它把路径送进来
  window.ssOpenPath = (p) => { if (p) openVideo(p); };

  $('#mExport').addEventListener('click', e => { if (e.target.id === 'mExport') closeModal($('#mExport')); });
  $('#mBurn').addEventListener('click', e => { if (e.target.id === 'mBurn') closeModal($('#mBurn')); });
  $('#mAI').addEventListener('click', e => { if (e.target.id === 'mAI') closeModal($('#mAI')); });
  $('#mSettings').addEventListener('click', e => { if (e.target.id === 'mSettings') closeModal($('#mSettings')); });
  $('#mModels').addEventListener('click', e => { if (e.target.id === 'mModels') closeModal($('#mModels')); });
  $('#mProject').addEventListener('click', e => { if (e.target.id === 'mProject') closeModal($('#mProject')); });
}

/* -------------------------------------------------------------------- boot */

async function boot() {
  Theme.init();
  try {
    await I18n.load(readLang());
  } catch (e) {
    console.error('i18n load failed', e);   // 文案拿不到就先用 HTML 里的中文兜底
  }
  renderLanguageOptions();
  bindPlayer();
  initTimelineApp();
  bindUI();
  await refreshState();
  stats();
  renderCues();
  const params = new URLSearchParams(location.search);
  const initial = params.get('open');
  if (initial) {
    if (/\.(srt|vtt|ass|ssa|txt|json)$/i.test(initial)) await openSubtitle(initial);
    else await openVideo(initial);
    return;
  }
  const last = S.cfg?.ui?.last_video;
  if (last) {
    setStatus(t('toast.lastOpened', null, { name: last.split(/[\\/]/).pop() }));
  }
}

document.addEventListener('DOMContentLoaded', boot);
