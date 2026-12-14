/* 主题：深色 / 浅色 / 跟随系统。结构参考 RipPatch（WebUi/wwwroot/js/theme.js）：
   - index.html 里有一段内联脚本，在首帧之前就把 data-theme 写好，避免「先白后黑」；
   - 这里负责后续切换、记 localStorage、跟随系统变化；
   - 真的换色时才挂 is-theme-switching，让 CSS 做 220ms 过渡，没事发生时不闪。 */
'use strict';

const Theme = (() => {
  const KEY = 'ssub.theme';
  const MEDIA = '(prefers-color-scheme: dark)';
  const MODES = ['system', 'dark', 'light'];
  const SWITCH_MS = 260;

  let mode = read();
  let lastEffective = null;
  let switchTimer = null;

  function systemPrefersDark() {
    try {
      return window.matchMedia(MEDIA).matches;
    } catch {
      return true;
    }
  }

  function resolve(m) {
    return m === 'system' ? (systemPrefersDark() ? 'dark' : 'light') : (m === 'light' ? 'light' : 'dark');
  }

  function read() {
    try {
      const v = localStorage.getItem(KEY);
      return MODES.includes(v) ? v : 'system';
    } catch {
      return 'system';
    }
  }

  function apply() {
    const effective = resolve(mode);
    const root = document.documentElement;
    const changed = lastEffective !== null && lastEffective !== effective;
    if (changed) {
      root.classList.add('is-theme-switching');
      clearTimeout(switchTimer);
      switchTimer = setTimeout(() => root.classList.remove('is-theme-switching'), SWITCH_MS);
    }
    root.dataset.theme = effective;
    root.style.colorScheme = effective;
    lastEffective = effective;
    return effective;
  }

  function set(next) {
    if (!MODES.includes(next)) return;
    mode = next;
    try { localStorage.setItem(KEY, next); } catch { /* 隐私模式记不住而已 */ }
    apply();
  }

  function init() {
    apply();
    try {
      const media = window.matchMedia(MEDIA);
      const onChange = () => { if (mode === 'system') apply(); };
      if (typeof media.addEventListener === 'function') media.addEventListener('change', onChange);
      else if (typeof media.addListener === 'function') media.addListener(onChange);
    } catch { /* 没有 matchMedia 就固定当前值 */ }
  }

  return {
    MODES,
    init,
    set,
    get mode() { return mode; },
    get effective() { return resolve(mode); },
  };
})();
