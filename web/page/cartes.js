/* ---------- Onglets ---------- */
const TABS = $$(".tabs button");
function showTab(n) {
  $$(".tab").forEach(t => t.classList.toggle("on", t.id === "t-" + n));
  TABS.forEach(b => { b.classList.toggle("on", b.dataset.t === n); b.setAttribute("aria-selected", b.dataset.t === n); });
  if (location.hash.slice(1) !== n) history.replaceState(null, "", "#" + n);
  if (window.plTabHook) window.plTabHook(n === "plugins");   // liste des plugins relue seulement sur son onglet
  if (window.fluxTabHook) window.fluxTabHook(n === "config"); // carte du Bluetooth relue seulement sur Flux & réglages
  if (window.sysTabHook) window.sysTabHook(n === "system");  // Wi-Fi relu seulement sur l'onglet Système
  if (window.recTabHook) window.recTabHook(n === "console"); // carte de l'enregistreur relue seulement sur la console
  if (window.lvTabHook) window.lvTabHook();                  // indicateurs des bandes calculés seulement s'ils se voient
}
TABS.forEach(b => b.onclick = () => showTab(b.dataset.t));
/* ---------- Cartes repliables (Flux & réglages, Plugins, Système) : repliées par défaut ; les cartes
   dépliées sont retenues dans ce navigateur ---------- */
const FOLD_KEY = "audiopitx-deplie";
let OPENED = new Set();
try {
  OPENED = new Set(JSON.parse(localStorage.getItem(FOLD_KEY) || "[]"));
  localStorage.removeItem("audiopitx-replie");             // ancien réglage : cartes dépliées par défaut
} catch (_) {}
function showFold(zone, folded) {
  zone.classList.toggle("folded", folded);
  const b = $(".zfold", zone);
  if (b) { b.setAttribute("aria-expanded", !folded); b.title = folded ? "Déplier" : "Réduire"; }
}
function setFold(zone, folded) {
  showFold(zone, folded);
  folded ? OPENED.delete(zone.id) : OPENED.add(zone.id);
  try { localStorage.setItem(FOLD_KEY, JSON.stringify([...OPENED])); } catch (_) {}
}
function applyFold(zone) { showFold(zone, !OPENED.has(zone.id)); }
const FOLD_HTML = $(".zfold").outerHTML;                   // bouton de repli des cartes de plugins
$$(".zone").forEach(applyFold);
document.addEventListener("click", e => {                  // clic sur l'en-tête ou la flèche ; pas sur l'interrupteur
  const head = e.target.closest(".zhead");
  if (!head || (e.target.closest("button, a, input, select, label") && !e.target.closest(".zfold"))) return;
  const zone = head.closest(".zone");
  setFold(zone, !zone.classList.contains("folded"));
});

/* ---------- Console : cartes déplaçables (poignée dans la marge gauche, ou flèches haut et bas sur elle), cartes
   des traitements du son repliables (clic sur le titre) ; ordre et cartes repliées retenus dans ce navigateur ---------- */
const CON = $("#t-console"), CON_KEY = "audiopitx-console";
const CON_IDS = ["recCard", "lvCard", "eqCard", "geqCard", "fltCard", "sirCard", "synCard", "tbCard", "t8Card", "smpCard", "dlyCard", "fxCard", "mixCard"];   // ordre par défaut
const CON_FOLD = ["eqCard", "geqCard", "fltCard", "sirCard", "synCard", "tbCard", "t8Card", "smpCard", "dlyCard", "fxCard", "mixCard"];        // plus hautes que l'enregistreur
const CON_ST = {order: [], folded: []};
try {
  const j = JSON.parse(localStorage.getItem(CON_KEY) || "{}");
  for (const k in CON_ST) if (Array.isArray(j[k])) CON_ST[k] = j[k].filter(id => CON_IDS.includes(id));
} catch (_) {}
const conSave = () => { try { localStorage.setItem(CON_KEY, JSON.stringify(CON_ST)); } catch (_) {} };
const conCards = () => [...CON.children].filter(c => CON_IDS.includes(c.id) && c.offsetParent);   // affichées
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)");
function showConFold(c, f) {
  c.classList.toggle("folded", f);
  const b = $(".cfold", c);
  b.setAttribute("aria-expanded", !f);
  b.setAttribute("aria-label", f ? "Déplier la carte" : "Réduire la carte");
  $("h2", c).title = f ? "Déplier" : "Réduire";
}
function conFold(c, f) {
  showConFold(c, f);
  CON_ST.folded = CON_ST.folded.filter(id => id !== c.id).concat(f ? [c.id] : []);
  conSave();
  if (window.lvTabHook) window.lvTabHook();
}
(function conBuild() {
  const o = [...CON_ST.order];                     // carte absente du réglage (plugin plus récent) : à sa place par défaut
  CON_IDS.forEach((id, i) => {
    if (o.includes(id)) return;
    const prev = CON_IDS.slice(0, i).reverse().find(p => o.includes(p));
    o.splice(prev ? o.indexOf(prev) + 1 : 0, 0, id);
  });
  o.forEach(id => CON.append($("#" + id)));
  CON.append($("#dspHint"));
  const dots = `<svg viewBox="0 0 8 14" fill="currentColor" aria-hidden="true">${[2, 7, 12].map(y => `<circle cx="2" cy="${y}" r="1.3"/><circle cx="6" cy="${y}" r="1.3"/>`).join("")}</svg>`;
  for (const id of CON_IDS)                        // dans le titre (au bord gauche) : en face de lui si l'en-tête passe à la ligne
    $(`#${id} h2`).insertAdjacentHTML("afterbegin", `<button class="grip" type="button" title="Glisser pour déplacer la carte"
      aria-label="Déplacer la carte (flèches haut et bas)">${dots}</button>`);
  for (const id of CON_FOLD) {
    const h = $(`#${id} h2`);
    h.classList.add("ctog");
    $(".grip", h).insertAdjacentHTML("afterend", `<button class="cfold" type="button"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>`);
    showConFold($("#" + id), CON_ST.folded.includes(id));
  }
})();
CON.addEventListener("click", e => {
  const h = e.target.closest("h2.ctog");
  if (h && !e.target.closest(".grip")) conFold(h.closest(".card"), !h.closest(".card").classList.contains("folded"));
});
// Range les cartes affichées V autour de la carte c, qui reste en place dans le document : sa poignée garde ainsi le
// pointeur (un élément retiré du document le perdrait) et le focus au clavier. Les autres cartes glissent à leur place.
function conPlace(c, V) {
  const y0 = new Map(V.map(x => { x.getAnimations().forEach(a => a.finish()); return [x, x.offsetTop]; })), i = V.indexOf(c);
  V.slice(0, i).forEach(x => c.before(x));
  V.slice(i + 1).reverse().forEach(x => c.after(x));
  CON_ST.order = [...CON.children].map(x => x.id).filter(id => CON_IDS.includes(id));
  conSave();
  if (REDUCED.matches) return;
  for (const x of V) {
    const dy = y0.get(x) - x.offsetTop;
    if (dy && !(drag && x === drag.c)) x.animate([{transform: `translateY(${dy}px)`}, {transform: "none"}], {duration: 160, easing: "ease-out"});
  }
}
// Glisser : passé 5 px, toutes les cartes se réduisent à leur titre (la liste tient dans l'écran) et la carte saisie
// suit le pointeur ; au lâcher, chacune reprend sa hauteur. La page défile près des bords.
let drag = null;
function dragTrack() {
  const d = drag, c = d.c, base = c.getBoundingClientRect().top - d.tr - c.offsetTop;
  const top = d.y - d.off - base, mid = top + c.offsetHeight / 2;          // carte tenue, repère de offsetTop
  const V = conCards(), others = V.filter(x => x !== c);
  let k = others.findIndex(x => mid < x.offsetTop + x.offsetHeight / 2);
  if (k < 0) k = others.length;
  if (V.indexOf(c) !== k) { others.splice(k, 0, c); conPlace(c, others); }
  d.tr = top - c.offsetTop;
  c.style.transform = `translateY(${d.tr}px)`;
}
function dragScroll() {
  if (!drag || !drag.on) return;
  const y = drag.y, v = y < 90 ? (y - 90) / 4 : y > innerHeight - 50 ? (y - innerHeight + 50) / 4 : 0;
  if (v) { window.scrollBy(0, clamp(v, -20, 20)); dragTrack(); }
  requestAnimationFrame(dragScroll);
}
CON.addEventListener("pointerdown", e => {
  const g = e.target.closest(".grip");
  if (!g || e.button) return;
  e.preventDefault();
  g.setPointerCapture(e.pointerId);
  drag = {g, c: g.closest(".card"), y0: e.clientY, y: e.clientY, tr: 0, on: false};
});
CON.addEventListener("pointermove", e => {
  const d = drag;
  if (!d || !d.g.hasPointerCapture(e.pointerId)) return;
  d.y = e.clientY;
  if (!d.on) {
    if (Math.abs(d.y - d.y0) < 5) return;
    const gt = d.g.getBoundingClientRect().top;
    d.on = true;
    CON.classList.add("sorting"); d.c.classList.add("drag"); document.body.classList.add("grabbing");
    window.scrollBy(0, d.g.getBoundingClientRect().top - gt);           // la poignée reste sous le pointeur
    d.off = d.y0 - gt + d.g.getBoundingClientRect().top - d.c.getBoundingClientRect().top;
    requestAnimationFrame(dragScroll);
  }
  dragTrack();
});
function dragEnd() {
  const d = drag;
  drag = null;
  if (!d || !d.on) return;
  const gt = d.g.getBoundingClientRect().top;
  d.c.style.transform = "";
  CON.classList.remove("sorting"); d.c.classList.remove("drag"); document.body.classList.remove("grabbing");
  window.scrollBy(0, d.g.getBoundingClientRect().top - gt);             // la carte posée reste où on l'a lâchée
}
for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) CON.addEventListener(ev, dragEnd);
CON.addEventListener("keydown", e => {
  const g = e.target.closest(".grip"), up = e.key === "ArrowUp";
  if (!g || (!up && e.key !== "ArrowDown")) return;
  e.preventDefault();
  const c = g.closest(".card"), V = conCards(), i = V.indexOf(c), j = i + (up ? -1 : 1);
  if (j < 0 || j >= V.length) return;
  V.splice(i, 1); V.splice(j, 0, c);
  conPlace(c, V);
  c.scrollIntoView({block: "nearest", behavior: REDUCED.matches ? "auto" : "smooth"});
});

function go(id) {                                  // pastilles et chaîne audio : aller à la zone concernée
  if (id.startsWith("t-")) { showTab(id.slice(2)); window.scrollTo({top: 0, behavior: "smooth"}); return; }   // onglet entier
  // chaîne audio : le premier traitement du son de la console, dans l'ordre choisi (sinon le rappel des plugins)
  const el = id === "eq" ? conCards().find(c => CON_FOLD.includes(c.id)) || $("#dspHint") : $("#" + id);
  showTab(id === "eq" ? "console" : (el.closest("section.tab")?.id || "t-config").slice(2));   // onglet de la zone
  if (el.classList.contains("folded")) el.classList.contains("zone") ? setFold(el, false) : conFold(el, false);
  el.scrollIntoView({behavior: "smooth", block: "start"});
  el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash");
}
$$("[data-go]").forEach(b => b.onclick = e => { e.preventDefault(); go(b.dataset.go); });
// onglet Statut : un flux arrêté se réduit à sa ligne de titre (ses mesures seraient vides) ; un clic mène à ses réglages
function stFlow(sel, off) { $(sel).closest("h2").classList.toggle("soff", off); }
$("#t-status").addEventListener("click", e => { const h = e.target.closest("h2.soff[data-zone]"); if (h) go(h.dataset.zone); });
showTab(TABS.some(b => b.dataset.t === location.hash.slice(1)) ? location.hash.slice(1) : "console");

