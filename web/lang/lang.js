// Traduction de la page web et des pages des plugins (ap.web_lang). Le français est la langue du code ; ce programme n'est envoyé
// (GET /lang.js ; pour un plugin, dans sa page ; avec le dictionnaire
// web/lang/<langue>.json dans window.APX_LANG) que si une autre langue est choisie. Il remplace les textes affichés, au
// chargement puis à chaque changement de la page, avant que le navigateur les dessine : rien à prévoir dans le reste du code.
// Clés du dictionnaire : texte affiché, espaces réduits ; {0}, {1}… : partie variable. Rien n'est traduit dans les journaux (<pre>),
// <textarea> et les éléments marqués translate="no" (noms donnés par l'utilisateur, noms des lecteurs et des réseaux).
(() => {
"use strict";
const {lang, t} = window.APX_LANG, dict = new Map(Object.entries(t)), html = document.documentElement;
for (const [k, v] of Object.entries(t)) {               // « · suite », « Titre : » : aussi sans leur ponctuation (phrase découpée)
  const a = k.replace(/^[·:,.] | :$/g, "");
  if (a !== k && !dict.has(a)) dict.set(a, v.replace(/^[·:,.] |:$/g, ""));
  if (/ :$/.test(k) && !k.includes("{")) dict.set(k + " {0}", v + " {0}");
}
const SKIP = "script,style,textarea,[translate=no]", ATTRS = ["title", "aria-label", "placeholder", "aria-valuetext", "label"];
const INLINE = new Set(["b", "i", "em", "strong", "code", "a", "small", "br", "kbd", "sub", "sup"]);
const LETTER = /\p{L}/u, norm = s => s.replace(/[ \t\r\n]+/g, " ").replace(/^ | $/g, "");
html.lang = lang;
html.style.visibility = "hidden";                       // pas d'éclair de français pendant le chargement
const show = () => html.style.visibility = "";
addEventListener("DOMContentLoaded", show);             // filet : page visible même si son programme échoue

// Textes à partie variable, les plus précis d'abord. Presque sans lettres (« {0} j ») : seulement devant un nombre
const patterns = [];
for (const [k, v] of dict) {
  if (!/\{\d\}/.test(k)) continue;
  const weight = (k.replace(/\{\d\}/g, "").match(/\p{L}/gu) || []).length, order = [];
  if (/^\{0\} \p{L}+\{1\}$/u.test(k)) {                 // simple pluriel (« {0} raie{1} ») : un nombre, le mot, son « s »
    const r = new RegExp("^(.*\\d\\S*) " + k.slice(4, -3) + "(s|x|)$", "s");
    patterns.push({near: r, far: r, order: ["0", "1"], v, weight});
    continue;
  }
  const make = stop => new RegExp("^" + k.split(/\{(\d)\}/).map((p, i) => !(i % 2) ? p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    : (weight > 2 ? "(" : "([-−+<>≈]? ?\\d") + `(?:(?!${stop}).)*?)`).join("") + "$", "s");
  for (const m of k.matchAll(/\{(\d)\}/g)) order.push(m[1]);
  patterns.push({near: make(" · | : "), far: make(" · "), order, v, weight});     // near : sans enjamber un « : »
}
patterns.sort((a, b) => b.weight - a.weight);

// Typographie : guillemets, espace avant « : », décimales et milliers écrits à la française par le serveur
const quotes = lang === "de" ? "„$1“" : "“$1”";
function typo(s) {
  s = s.replace(/«\s?(.*?)\s?»/g, quotes).replace(/[ \u00a0\u202f]([:;?!])(?=\s|$)/g, "$1").replace(/(\d)[\u00a0\u202f](?=\d{3}(?!\d))/g, lang === "de" ? "$1." : "$1,");
  return lang === "en" ? s.replace(/(\d),(?=(?:\d{1,2}|\d{4,})(?!\d))/g, "$1.") : s;
}

const up = s => s[0].toUpperCase() + s.slice(1), low = s => /^\p{Lu}\p{Lu}/u.test(s) ? s : s[0].toLowerCase() + s.slice(1);
function find(s) {
  let v = dict.get(s);
  if (v !== undefined) return v;
  if ((v = dict.get(low(s))) !== undefined) return up(v);
  if ((v = dict.get(up(s))) !== undefined) return lang === "de" ? v : low(v);
}
function match(s, which, deep, least = 0) {
  for (const p of patterns) {
    if (p.weight < least) break;                       // les plus longs d'abord
    const g = p[which].exec(s);
    if (g) return p.v.replace(/\{(\d)\}/g, (_, n) => { const i = p.order.indexOf(n); return i < 0 ? "" : T(g[i + 1], deep + 1); });
  }
}
const SEPS = [[/ (?=\(\+\d)/, " "], [" · ", " · "], [" ; ", "; "], [/ : (.*)/s, ": "], [", ", ", "], [" (", " ("], [" et ", lang === "de" ? " und " : " and "],
  [/ (?=v?\d+\.\d+)/, " "]];
function translate(s, deep) {
  let v = find(s);
  if (v !== undefined) return v;
  if (deep > 14) return typo(s);
  const dot = /^(· |, |[✓⚠✗⛔●] |\d+\. )?(.*?)( ·| →)?$/s.exec(s);     // puce, numéro, séparateur laissé par un voisin
  if (dot[1] || dot[3]) return (dot[1] || "") + T(dot[2], deep + 1) + (dot[3] || "");
  if ((v = match(s, "near", deep)) !== undefined) return v;
  if ((v = match(s, "far", deep, 40)) !== undefined) return v;     // longue phrase connue, même si un « : » s'y ajoute
  const sentences = s.split(/(?<=[.!?…]) (?=\p{Lu})/u);
  if (sentences.length > 1) return sentences.map(x => T(x, deep + 1)).join(" ");
  if (s.endsWith(".") && s.length > 1) return T(s.slice(0, -1), deep + 1) + ".";
  for (const [sep, out] of SEPS) {                      // phrase composée : morceau par morceau
    const a = s.split(sep).filter(Boolean);
    if (a.length < 2) continue;
    const b = a.map(x => x.endsWith(")") && !x.includes("(") ? T(x.slice(0, -1), deep + 1) + ")" : T(x, deep + 1));
    if (b.some((x, i) => x !== a[i])) return b.join(out);
  }
  if ((v = match(s, "far", deep)) !== undefined) return v;
  const m = /^([,:;(+≈<] ?)?(.*?)( ?[:;,.…)?!])?$/s.exec(s);     // ponctuation autour d'un texte connu
  if ((m[1] || m[3]) && m[2]) return typo((m[1] || "") + T(m[2], deep + 1) + (m[3] || ""));
  return typo(s);
}

const cache = new Map();
function T(s, deep = 0) {
  if (!LETTER.test(s)) return deep ? typo(s) : s;       // nombre pris dans une phrase du serveur
  let r = cache.get(s);
  if (r !== undefined) return r;
  const core = norm(s), v = translate(core, deep);
  r = v === core ? s : (/^[:;?!]/.test(v) ? "" : /^[ \t\r\n]*/.exec(s)[0]) + v + /[ \t\r\n]*$/.exec(s)[0];
  if (cache.size > 4000) cache.clear();
  cache.set(s, r);
  return r;
}

// Dernier texte posé sur chaque nœud : ce qui est déjà traduit n'est pas repris
const done = new WeakMap();
function text(n) {
  const s = n.data;
  if (!LETTER.test(s) || done.get(n) === s) return;
  const p = n.parentElement, key = p?.dataset.tr;       // data-tr : texte à double sens (« Bande » du délai), clé plus précise
  const r = key ? T(key) : p?.closest("pre") ? s.length < 200 && dict.get(norm(s)) || s : T(s);     // journal : tel quel
  done.set(n, r);
  if (r !== s) n.data = r;
}
const lines = s => s.split("\n").map(l => T(l)).join("\n");
function attr(e, a) {
  const s = e.getAttribute(a);
  if (!s) return;
  const last = done.get(e) || {};
  if (last[a] === s) return;
  last[a] = dict.has(norm(s)) ? T(s) : lines(s);
  done.set(e, last);
  if (last[a] !== s) e.setAttribute(a, last[a]);
}
function walk(n) {
  if (n.nodeType === 3) return text(n);
  if (n.nodeType !== 1 || n.matches(SKIP)) return;
  for (const a of ATTRS) if (n.hasAttribute(a)) attr(n, a);
  for (let c = n.firstChild; c; c = c.nextSibling) walk(c);
}
const skipped = n => (n.nodeType === 1 ? n : n.parentElement)?.closest(SKIP);

// Paragraphes de la page mêlant texte et balises simples : une seule clé, balises comprises
function blocks() {
  const box = document.createElement("template"), keys = new Map();
  for (const [k, v] of dict) if (/[<&]/.test(k)) { box.innerHTML = k; keys.set(norm(box.innerHTML), v); }
  for (const e of document.body.querySelectorAll("*")) {
    if (!e.firstElementChild || ![...e.children].every(c => INLINE.has(c.localName)) || e.closest(SKIP)) continue;
    const v = keys.get(norm(e.innerHTML));
    if (v === undefined) continue;
    e.innerHTML = v;
    const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) done.set(w.currentNode, w.currentNode.data);
  }
}

for (const f of ["confirm", "alert", "prompt"]) {
  const ask = window[f].bind(window);
  window[f] = (m, ...a) => ask(dict.has(norm(String(m))) ? T(String(m)) : lines(String(m)), ...a);
}

window.APX_LANG.T = T;
window.APX_LANG.start = () => {                         // premier geste du programme de la page
  try {
    document.title = T(document.title);
    blocks();
    walk(document.body);
    new MutationObserver(list => {
      for (const m of list) {
        if (m.type === "childList") { for (const n of m.addedNodes) if (!skipped(n)) walk(n); }
        else if (m.type === "attributes") { if (!skipped(m.target)) attr(m.target, m.attributeName); }
        else if (LETTER.test(m.target.data) && done.get(m.target) !== m.target.data && !skipped(m.target)) text(m.target);
      }
    }).observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS});
  } finally { show(); }
};
})();
