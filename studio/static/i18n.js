/* Interface languages. The source text is English; /static/i18n/<lang>.json maps each English text to its
   translation (a string, or for plurals an object keyed by Intl.PluralRules category: one, few, many, other).
   The catalog is loaded before studio.js runs (top-level await), so module constants can be translated too. */

export const LANGS = [
  ["en", "English"],
  ["fr", "Français"],
  ["ar", "العربية"],
  ["es", "Español"],
  ["it", "Italiano"],
  ["pt", "Português"],
  ["ru", "Русский"],
  ["hi", "हिन्दी"],
  ["zh", "中文"],
];
const LOCALES = { en: "en-GB", fr: "fr-CH", ar: "ar-u-nu-latn", es: "es-ES", it: "it-IT", pt: "pt-PT", ru: "ru-RU", hi: "hi-IN", zh: "zh-CN" };
const RTL = new Set(["ar"]);

/** Stored choice, otherwise the organisation's default language (Settings), otherwise the browser's, otherwise English. */
function pick() {
  const known = (code) => LANGS.some(([c]) => c === code);
  try {
    const stored = localStorage.getItem("lang");
    if (stored && known(stored)) return stored;
  } catch {
    /* storage unavailable */
  }
  const org = document.querySelector('meta[name="org-lang"]')?.content ?? "";
  if (known(org)) return org;
  for (const tag of navigator.languages ?? [navigator.language]) {
    const code = String(tag).toLowerCase().split("-")[0];
    if (known(code)) return code;
  }
  return "en";
}

export const LANG = pick();
export const LOCALE = LOCALES[LANG];
document.documentElement.lang = LANG;
document.documentElement.dir = RTL.has(LANG) ? "rtl" : "ltr";

let catalog = {};
if (LANG !== "en") {
  try {
    const res = await fetch(`/static/i18n/${LANG}.json`);
    if (res.ok) catalog = await res.json();
  } catch {
    /* no catalog: English is shown */
  }
}
const plural = new Intl.PluralRules(LOCALE);
const fill = (text, args) => text.replace(/\{(\d+)\}/g, (m, n) => (args[n] == null ? m : String(args[n])));

/** Translates an English text; {0}, {1}… are replaced by the arguments. */
export function t(key, ...args) {
  const value = catalog[key];
  return fill(typeof value === "string" ? value : key, args);
}

/** Plural form chosen from n: `other` is the catalog key. */
export function tn(n, one, other, ...args) {
  const value = catalog[other];
  let text;
  if (value && typeof value === "object") text = value[plural.select(n)] ?? value.other;
  else if (typeof value === "string") text = value;
  else text = n === 1 ? one : other;
  return fill(text, args);
}

/* Messages from the server (errors, step labels): exact text, or a catalog key with {0}… as a pattern. */
let patterns = null;
const escape = (s) => s.replace(/[.*+?^$()|[\]\\]/g, "\\$&");
export function tMsg(text) {
  if (LANG === "en" || typeof text !== "string" || !text) return text;
  const exact = catalog[text];
  if (typeof exact === "string") return exact;
  patterns ??= Object.entries(catalog)
    .filter(([key, value]) => typeof value === "string" && /\{\d+\}/.test(key))
    .map(([key, value]) => {
      const order = [];
      const source = escape(key).replace(/\\?\{(\d+)\\?\}/g, (_, n) => {
        order.push(Number(n));
        return "([\\s\\S]+?)";
      });
      return [new RegExp(`^${source}$`), order, value];
    });
  for (const [re, order, value] of patterns) {
    const m = text.match(re);
    if (!m) continue;
    const args = [];
    order.forEach((n, i) => (args[n] = m[i + 1]));
    return fill(value, args);
  }
  return text;
}

/* Static page: text nodes and a few attributes whose whole (trimmed) text is a catalog key. */
const ATTRS = ["title", "placeholder", "aria-label", "alt", "data-idea", "data-name"];
const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "CODE", "PRE"]);
export function translatePage(root = document.body) {
  if (LANG === "en") return;
  const swap = (text) => {
    const key = text.trim();
    const value = key && catalog[key];
    return typeof value === "string" ? text.replace(key, value) : null;
  };
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode: (node) =>
      node.nodeType === 1 && (SKIP.has(node.tagName) || node.getAttribute("translate") === "no") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
  });
  for (let node = walker.currentNode; node; node = walker.nextNode()) {
    if (node.nodeType !== 3) continue;
    const out = swap(node.nodeValue);
    if (out != null) node.nodeValue = out;
  }
  // attributes, including those of fields whose content is skipped (textarea placeholder)
  const elements = root.querySelectorAll(ATTRS.map((a) => `[${a}]`).join(","));
  for (const node of [root, ...elements]) {
    if (!node.getAttribute || node.closest('[translate="no"]')) continue;
    for (const attr of ATTRS) {
      const value = node.getAttribute(attr);
      const out = value && swap(value);
      if (out != null) node.setAttribute(attr, out);
    }
  }
  const title = swap(document.title);
  if (title != null) document.title = title;
}
translatePage();
delete document.documentElement.dataset.i18n; // set by early-theme.js while the translation loads

/** Language menu in the top bar: the page reloads in the chosen language. */
export function initLangPicker(select) {
  select.replaceChildren(...LANGS.map(([code, name]) => Object.assign(document.createElement("option"), { value: code, textContent: name, lang: code, selected: code === LANG })));
  select.addEventListener("change", () => {
    try {
      localStorage.setItem("lang", select.value);
    } catch {
      /* storage unavailable: the choice lasts for this page only */
    }
    location.reload();
  });
}
