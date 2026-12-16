/* 极简 i18n：文案表由后端 /api/text 一次性下发，前端只按 key 取字符串并填 data-i18n 占位。
   结构参考 RipPatch（WebUi/wwwroot/js/i18n.js）：
   - 文案放后端，设置项说明和下拉选项才能同源，不会出现「标题中文、说明英文」；
   - 缺词条回退到 key 本身，方便一眼看出漏翻；
   - 支持 {name} 占位，避免用字符串拼接拼出病句。 */
'use strict';

const I18n = (() => {
  let strings = {};
  let language = 'zh-Hans';
  let languages = [];

  /** 取文案；缺失时依次回退 fallback、key。 */
  function t(key, fallback, params) {
    const value = strings[key];
    let text = value !== undefined ? value : (fallback !== undefined ? fallback : key);
    if (typeof text === 'string' && params) {
      text = text.replace(/\{(\w+)\}/g, (whole, name) =>
        Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : whole);
    }
    return text;
  }

  /** 把 data-i18n / -placeholder / -title / -attr 的位置重新填一遍。 */
  function refreshDom(root) {
    const scope = root || document;
    scope.querySelectorAll('[data-i18n]').forEach(el => {
      const value = t(el.dataset.i18n);
      if (el.dataset.i18nAttr) el.setAttribute(el.dataset.i18nAttr, value);
      else {
        // Buttons may carry an icon next to the translatable label; keep the icon.
        const label = el.querySelector('[data-i18n-text]');
        if (label) label.textContent = value;
        else el.textContent = value;
      }
    });
    scope.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
      el.placeholder = t(el.dataset.i18nPlaceholder);
    });
    scope.querySelectorAll('[data-i18n-title]').forEach(el => {
      el.title = t(el.dataset.i18nTitle);
    });
  }

  function apply(payload) {
    strings = (payload && payload.strings) || {};
    language = (payload && payload.language) || 'zh-Hans';
    languages = (payload && payload.languages) || [];
    document.documentElement.lang = language === 'en' ? 'en' : 'zh-CN';
    document.title = t('app.name');
    refreshDom(document);
  }

  async function load(lang) {
    const q = lang ? `?lang=${encodeURIComponent(lang)}` : '';
    const r = await fetch(`/api/text${q}`, {
      headers: { 'X-UI-Lang': lang || language },
    });
    const payload = await r.json();
    apply(payload);
    return payload;
  }

  return {
    t,
    apply,
    load,
    refreshDom,
    get language() { return language; },
    get languages() { return languages; },
  };
})();

/** 给 app.js 用的简写。 */
function t(key, fallback, params) {
  return I18n.t(key, fallback, params);
}
