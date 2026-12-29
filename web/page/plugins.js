/* ---------- Plugins ---------- */
const PL_ICON = $("#zPlAdd .zi").innerHTML;
// Illustration du plugin (image.svg de son dossier), sinon la pièce de puzzle
const plImg = p => p.image ? `<img class="plimg" src="/api/plugins/image?id=${encodeURIComponent(p.id)}&amp;v=${encodeURIComponent(p.image)}" width="320" height="200" alt="" draggable="false">`
  : `<span class="zi">${PL_ICON}</span>`;
const PL_SVC = {active: ["bok", "En marche"], activating: ["bwarn", "Démarrage…"], deactivating: ["bwarn", "Arrêt…"],
                failed: ["bbad", "En défaut"], inactive: ["bmut", "Arrêté"]};
let PLUG = null, plT = 0, plOn = false, plJobSeen = null, plLogT = 0;

function plField(f) {
  const id = "plf-" + f.key + "-" + Math.random().toString(36).slice(2, 7);
  let ctl;
  if (f.type === "select" || f.type === "bool") {
    const opts = f.type === "bool" ? [["1", "Oui"], ["0", "Non"]] : f.options;
    ctl = `<select id="${id}" name="${esc(f.key)}">${opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select>`;
  } else if (f.choices) {                                               // liste publiée par le plugin : voir plChoices
    ctl = `<select id="${id}" name="${esc(f.key)}" data-choices></select>`;
  } else {
    const t = f.type === "number" ? "number" : f.type === "password" ? "password" : f.type === "url" ? "url" : "text";
    const num = f.type === "number" ? ["min", "max", "step"].filter(k => f[k] !== undefined).map(k => ` ${k}="${f[k]}"`).join("") + (f.step === undefined ? ' step="1"' : "") : "";
    ctl = `<input id="${id}" name="${esc(f.key)}" type="${t}"${num}${f.maxlength ? ` maxlength="${f.maxlength}"` : ""}${f.required ? " required" : ""} autocomplete="off">`;
  }
  return `<div><label for="${id}">${esc(f.label)}</label>${ctl}${f.help ? `<small class="fhelp">${esc(f.help)}</small>` : ""}</div>`;
}

// L'émetteur Bluetooth est un flux comme les autres : sa carte est dans l'onglet Flux & réglages, pas dans Plugins
const PL_FLUX = "bluetooth";

function plBuild(p) {
  const el = document.createElement("section");
  el.className = "zone plz" + ((p.settings || []).length > 3 ? " wide" : "");
  el.id = "pl-" + p.id;
  el.style.setProperty("--z", "var(--zpl)");
  el.dataset.id = p.id;
  const sets = p.settings || [], flux = p.id === PL_FLUX;
  el.innerHTML = `
    <div class="zhead">${flux ? $("#fBtN .zi").outerHTML : plImg(p)}
      <div class="ztit"><h2>${esc(p.name)}<small>${esc(p.version || "")}</small></h2><p>${flux ? "Une enceinte, un casque ou un PC, relié au Pi sans passer par le réseau" : esc(p.description || "")}</p></div>
      <button class="sw go" type="button" role="switch" aria-checked="false" data-en title="Mettre en marche ou arrêter le plugin (en marche, il démarre aussi avec le Pi)"><i></i><span>Arrêt</span></button>
      ${FOLD_HTML}
    </div>
    <div class="zbody">
      ${flux ? `<p class="hint">${esc(p.description || "")}</p>` : ""}
      <div class="plstate"><span class="b bmut" data-st>…</span><span class="pltxt" data-txt></span><a data-web target="_blank" rel="noopener" hidden>Ouvrir sa page ↗</a></div>
      <p class="plwarn" data-warn hidden></p>
      <table class="kv" data-items></table>
      <div class="placts">${(p.actions || []).map(a => `<button class="btn sm" type="button" data-act="${esc(a.id)}" data-confirm="${esc(a.confirm || "")}">${esc(a.label)}</button>`).join("")}</div>
      ${sets.length ? `<form data-form autocomplete="off"><div class="zsec">Réglages</div><div class="plgrid">${sets.map(plField).join("")}</div>
        <div class="zact"><span class="dirty">Modifications non enregistrées</span>
          <button class="btn sm" type="reset">Annuler</button><button class="btn primary" type="submit" disabled>Appliquer</button></div></form>` : ""}
      <details class="pllog"><summary>Journal</summary><pre data-log>…</pre></details>
      <div class="plfoot"><small>${esc([p.author && "par " + p.author, p.id, p.venv && "dépendances Python installées", dspText(p.dsp), storageText(p.storage), hwText(p.hardware), apiText(p.api)].filter(Boolean).join(" · "))}${p.homepage ? ` · <a href="${esc(p.homepage)}" target="_blank" rel="noopener">site</a>` : ""}</small>
        <button class="btn sm" type="button" data-restart>Redémarrer</button>
        <button class="btn sm danger" type="button" data-del>Désinstaller</button></div>
    </div>`;
  const form = $("[data-form]", el);
  if (form) {
    form.addEventListener("input", () => { form.classList.add("dirty"); $("button[type=submit]", form).disabled = false; });
    form.addEventListener("reset", e => { e.preventDefault(); markClean(form); if (el.plug) fillForm(form, el.plug.conf || {}); });
    form.onsubmit = async e => {
      e.preventDefault();
      const btn = $("button[type=submit]", form);
      btn.disabled = true;
      try {
        const r = await api("/api/plugins", {action: "settings", id: p.id, values: Object.fromEntries(new FormData(form))});
        markClean(form);
        toast("Réglages enregistrés", r.restarted ? `${p.name} redémarré.` : "Pris en compte au prochain démarrage du plugin.", "ok");
      } catch (err) { toast("Réglage refusé", err.message, "err"); btn.disabled = false; }
      plPoll();
    };
  }
  const sw = $("[data-en]", el);
  sw.onclick = async () => {
    const on = sw.getAttribute("aria-checked") !== "true";
    sw.disabled = true;
    try {
      await api("/api/plugins", {action: on ? "enable" : "disable", id: p.id});
      toast(on ? `${p.name} activé` : `${p.name} désactivé`, "", "ok");
    } catch (err) { toast("Commande refusée", err.message, "err"); }
    sw.disabled = false;
    plPoll();
  };
  $$("[data-act]", el).forEach(b => b.onclick = async () => {
    if (b.dataset.confirm && !confirm(b.dataset.confirm)) return;
    try { await api("/api/plugins", {action: "command", id: p.id, command: b.dataset.act}); toast(b.textContent, "Demande envoyée au plugin.", "ok"); }
    catch (err) { toast("Action refusée", err.message, "err"); }
    setTimeout(plPoll, 700);
  });
  $("[data-restart]", el).onclick = async () => {
    try { await api("/api/plugins", {action: "restart", id: p.id}); toast(`${p.name} redémarré`, "", "ok"); }
    catch (err) { toast("Commande refusée", err.message, "err"); }
    plPoll();
  };
  $("[data-del]", el).onclick = async () => {
    if (!confirm(`Désinstaller ${p.name} ? Ses réglages et ses données (enregistrements…) seront effacés.`)) return;
    try { await api("/api/plugins", {action: "uninstall", id: p.id}); toast(`${p.name} désinstallé`, "", "ok"); }
    catch (err) { toast("Désinstallation refusée", err.message, "err"); }
    plPoll();
  };
  $("details", el).addEventListener("toggle", () => plLog());
  applyFold(el);
  return el;
}

// Réglage dont les choix viennent du plugin en marche (appareils Bluetooth…) : liste refaite quand elle change, sauf
// ouverte sous le doigt ; la valeur enregistrée et celle qu'on vient de choisir y restent même si le plugin ne les donne plus
function plChoices(form, p, s) {
  $$("[data-choices]", form).forEach(sel => {
    const list = s && s.choices && s.choices[sel.name] || [], opts = [["", "Aucun"], ...list];
    for (const v of [(p.conf || {})[sel.name], sel.value]) if (v && !opts.some(o => o[0] === v)) opts.push([v, v]);
    const html = opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("");
    if (sel.dataset.html === html || document.activeElement === sel && sel.dataset.html) return;
    const cur = sel.value;
    sel.innerHTML = html;
    sel.dataset.html = html;
    sel.value = cur;
  });
}

function plUpdate(el, p) {
  el.plug = p;                                                          // dernier relevé (bouton « Annuler »)
  const sv = p.service || {}, act = sv.ActiveState === "active", en = sv.UnitFileState === "enabled";
  const sw = $("[data-en]", el);
  sw.setAttribute("aria-checked", en);
  $("span", sw).textContent = en ? "Marche" : "Arrêt";
  el.classList.toggle("zoff", !en && !act);
  let [cls, txt] = PL_SVC[sv.ActiveState] || ["bmut", sv.ActiveState || "inconnu"];
  if (sv.ActiveState === "inactive" && sv.Result && sv.Result !== "success") [cls, txt] = ["bbad", "Arrêté sur erreur"];
  const st = $("[data-st]", el);
  st.className = "b " + cls;
  st.textContent = txt;
  const s = act && p.status;
  const t = $("[data-txt]", el);
  t.textContent = s ? s.text + (s.stale ? " (état ancien)" : "") : act ? "" : en ? "" : "Mettez l'interrupteur sur « Marche » pour le lancer";
  t.style.color = s && s.ok === true ? "#86efac" : s && s.ok === false ? "#fde047" : "";
  $("[data-items]", el).innerHTML = s && s.items.length ? kv(s.items.map(([k, v]) => [k, esc(v)])) : "";
  const web = $("[data-web]", el);
  web.hidden = !(act && p.web_port);
  if (p.web_port) web.href = `${location.protocol}//${location.hostname}:${p.web_port}/`;
  const warn = $("[data-warn]", el);
  const msg = p.error ? "plugin.json invalide : " + p.error
    : (p.missing || []).length ? `Programme système manquant : ${p.missing.join(", ")} (sudo apt install ${p.missing.join(" ")})`
    : (p.missing_apt || []).length ? `Paquet système manquant : ${p.missing_apt.join(", ")} (réinstaller le plugin depuis le catalogue, ou sudo apt install ${p.missing_apt.join(" ")})`
    : sv.ActiveState === "failed" || cls === "bbad" ? "Le plugin s'est arrêté sur une erreur : voir le journal ci-dessous." : "";
  warn.hidden = !msg;
  warn.textContent = msg;
  warn.classList.toggle("err", !!p.error || cls === "bbad");
  $$("[data-act]", el).forEach(b => b.disabled = !act);
  $("[data-restart]", el).disabled = !en;
  const form = $("[data-form]", el);
  if (form) plChoices(form, p, s);
  if (form && !form.classList.contains("dirty")) fillForm(form, p.conf || {});
}

// Droits « api » d'un plugin : ce qu'il peut piloter dans AudioPiTx
function dspText(d) {                                      // traitement de l'émetteur mis en service par le plugin
  d = d || [];
  return [d.includes("riaa") ? "Ajoute la correction RIAA (platine vinyle) à la console" : "",
          d.includes("peq") ? "Ajoute l'égaliseur paramétrique à la console" : "",
          d.includes("geq10") ? "Ajoute l'égaliseur 10 bandes à la console" : "",
          d.includes("filter") ? "Ajoute le filtre résonant double à la console" : "",
          d.includes("siren") ? "Ajoute la sirène dub à la console" : "",
          d.includes("echo") ? "Ajoute l'écho et la réverbération à la console" : "",
          d.includes("delay") ? "Ajoute le délai analogique à la console" : "",
          d.includes("mixer") ? "Ajoute la table de mixage à la console" : ""].filter(Boolean).join(" ; ");
}
function storageText(st) {                                 // supports où le plugin écrit en plus de son dossier
  return (st || []).includes("usb") ? "Écrit sur la clé USB (dossier AudioPiTx)" : "";
}
function hwText(h) {                                      // matériel mis en service par le plugin (GPIO, Bluetooth, ZeroTier)
  const n = {"ir-tx": "émetteur infrarouge (broche 32)", "ir-rx": "récepteur infrarouge"};
  const k = Object.keys(h || {}), gpio = k.filter(x => x !== "bluetooth" && x !== "zerotier");
  return [gpio.length && "Utilise le GPIO : " + gpio.map(x => n[x] || x).join(", "),
          k.includes("bluetooth") && "Utilise le Bluetooth du Pi",
          k.includes("zerotier") && "Installe ZeroTier (dépôt officiel) : le Pi joignable depuis votre réseau privé ZeroTier"].filter(Boolean).join(" · ");
}
function apiText(a) {
  const n = {eq: "l'égaliseur et le gain d'entrée", plugins: "les actions des autres plugins", storage: "l'éjection de la clé USB"};
  return (a || []).length ? "Pilote " + a.map(x => n[x] || x).join(" et ") : "";
}

// « 1.10.0 » > « 1.9.2 » ; 1.5 = 1.5.0. Rend -1, 0, 1, ou null si l'une des deux ne commence pas par des chiffres.
function verCmp(a, b) {
  const n = s => { const m = /^\s*v?(\d+(?:\.\d+)*)/i.exec(String(s)); return m && m[1].split(".").map(Number); };
  const x = n(a), y = n(b);
  if (!x || !y) return null;
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    const d = (x[i] || 0) - (y[i] || 0);
    if (d) return d < 0 ? -1 : 1;
  }
  return 0;
}

function plSig(p) { return JSON.stringify([p.version, p.name, p.description, p.settings, p.actions, p.error, p.venv, p.api, p.dsp, p.storage, p.hardware, p.image]); }

// Plugins rangés par catégorie, dans l'ordre du serveur : [id, titre, plugins] ; les catégories vides sont passées
function plGroups(list) {
  return PLUG.categories.map(([id, label]) => [id, label, list.filter(p => p.category === id)]).filter(g => g[2].length);
}
// Cartes installées sous le titre de leur catégorie ; seules celles qui ne sont pas à leur place bougent (saisie en cours gardée)
function plArrange(list, plugins) {
  const order = plGroups(plugins).flatMap(([id, label, items]) => {
    let h = document.getElementById("plg-" + id);
    if (!h) { h = document.createElement("h3"); h.className = "plgrp"; h.id = "plg-" + id; h.textContent = label; }
    return [h, ...items.map(p => document.getElementById("pl-" + p.id))];
  });
  $$(".plgrp", list).forEach(h => { if (!order.includes(h)) h.remove(); });
  order.forEach((el, i) => { if (list.children[i] !== el) list.insertBefore(el, list.children[i] || null); });
}

function plCard(p, box) {                                   // carte créée au besoin, puis mise à jour
  let el = document.getElementById("pl-" + p.id);
  const sig = plSig(p);
  if (!el || el.dataset.sig !== sig) {
    const nw = plBuild(p);
    nw.dataset.sig = sig;
    if (el) { const open = $("details", el).open; el.replaceWith(nw); $("details", nw).open = open; }
    else box.append(nw);
    el = nw;
  }
  plUpdate(el, p);
}
// Onglet Flux & réglages : carte du Bluetooth et sa case dans la chaîne audio ; p absent : plugin pas installé
function fluxRender(p) {
  const box = $("#flPl"), node = $("#fBtN");
  node.hidden = !p;
  $("#flBtNo").hidden = !!p;
  if (!p) return box.replaceChildren();
  plCard(p, box);
  const sv = (p.service || {}).ActiveState, s = sv === "active" && p.status, d = s && s.data || {};
  const [dot, txt] = p.error || sv === "failed" || s && s.ok === false ? ["bad", "en défaut"]
    : sv !== "active" ? ["", "désactivé"] : d.streaming ? ["ok", "envoi en cours"] : d.connected ? ["acc", "connecté"] : ["acc", "non connecté"];
  node.classList.toggle("off", sv !== "active" && !dot);
  $(".dot", node).className = "dot " + dot;
  $("#fBt").textContent = txt;
}

function renderPl(d) {
  PLUG = d;
  const list = $("#plList"), here = d.plugins.filter(p => p.id !== PL_FLUX), ids = new Set(here.map(p => p.id));
  $$(".plz", list).forEach(el => { if (!ids.has(el.dataset.id)) el.remove(); });
  for (const p of here) plCard(p, list);
  plArrange(list, here);
  const bt = d.plugins.find(p => p.id === PL_FLUX);
  fluxRender(bt);
  $("#plFlux").hidden = !bt;
  $("#plEmpty").hidden = d.plugins.length > 0;
  const running = d.job && d.job.state === "running";
  const inst = Object.fromEntries(d.plugins.map(p => [p.id, p.version]));
  const card = c => {
    // installé par un ZIP ou une adresse, un plugin peut être plus récent que le catalogue : ne pas le proposer « à jour » vers l'arrière
    const v = inst[c.id], cmp = v === undefined ? null : verCmp(c.version, v);
    const same = v === c.version || cmp === 0, older = cmp !== null && cmp < 0;
    const lab = v === undefined ? "Installer" : same ? "Installé" : older ? `Revenir à ${c.version}` : `Mettre à jour (${v} → ${c.version})`;
    const apt = [older && `Installé : ${v} (catalogue ${c.version} plus ancien)`, (c.apt || []).length && `Installe aussi : ${c.apt.join(", ")}`, dspText(c.dsp), storageText(c.storage), hwText(c.hardware), apiText(c.api)].filter(Boolean).map(t => `<em>${esc(t)}</em>`).join("");
    const conf = older ? ` data-down="${esc(v)}"` : "";
    return `<div class="cat">${plImg(c)}<div class="cinfo"><b>${esc(c.name)}<small>${esc(c.version)}</small></b><span>${esc(c.description)}</span>${apt}</div>
      <button class="btn sm${older ? " ghost" : ""}" type="button" data-cat="${esc(c.id)}"${conf}${same || running ? " disabled" : ""}>${esc(lab)}</button></div>`;
  };
  const cat = plGroups(d.catalog).map(([, label, items]) => `<h3 class="plgrp">${esc(label)}</h3>` + items.map(card).join("")).join("")
    || '<p class="hint">Aucun plugin fourni (relancer install.sh).</p>';
  if ($("#plCat").dataset.html !== cat) { $("#plCat").innerHTML = cat; $("#plCat").dataset.html = cat; }
  $("#plUrlBtn").disabled = $("#plFile").disabled = running;
  const j = d.job, box = $("#plJob");
  box.hidden = !j;
  if (j) {
    box.className = j.state;
    $("#plJobMsg").textContent = j.msg || "";
    $("#plJobLog").hidden = !j.log;
    if ($("#plJobLog").textContent !== (j.log || "")) { $("#plJobLog").textContent = j.log || ""; $("#plJobLog").scrollTop = 1e9; }
    if (j.state !== "running" && plJobSeen !== null && plJobSeen !== j.t) {
      toast(j.state === "ok" ? "Plugin installé" : "Installation impossible", j.msg, j.state === "ok" ? "ok" : "err");
      if (j.state === "ok" && j.id === PL_FLUX) setTimeout(() => { if (plOn && $("#pl-" + PL_FLUX)) go("pl-" + PL_FLUX); }, 100);
      else if (j.state === "ok" && j.id) setTimeout(() => { const el = document.getElementById("pl-" + j.id); if (el) el.scrollIntoView({behavior: "smooth", block: "start"}); }, 100);
    }
    plJobSeen = j.state === "running" ? -1 : j.t;
  } else plJobSeen = 0;
}

async function plPoll() {
  clearTimeout(plT);
  try { renderPl(await api("/api/plugins")); }
  catch (e) { if (plOn) toast("Plugins illisibles", e.message, "err"); }
  clearTimeout(plT);                                                    // appels croisés : un seul relevé programmé
  if (plOn) plT = setTimeout(plPoll, PLUG && PLUG.job && PLUG.job.state === "running" ? 1000 : document.hidden ? 8000 : 2500);
}
async function plLog() {
  clearTimeout(plLogT);
  const open = $$(".plz .pllog[open]").filter(d => d.offsetParent);     // onglet affiché, carte dépliée
  for (const d of open) {
    const el = d.closest(".plz"), pre = $("pre", d);
    try {
      const r = await api("/api/plugins/log?id=" + encodeURIComponent(el.dataset.id));
      const atEnd = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 30;
      if (pre.textContent !== r.log) { pre.textContent = r.log || "(vide)"; if (atEnd) pre.scrollTop = pre.scrollHeight; }
    } catch (e) { pre.textContent = e.message; }
  }
  if (open.length) plLogT = setTimeout(plLog, 3000);
}
function plTab(on) {
  if (on === plOn) return;
  plOn = on;
  if (on) plPoll(); else clearTimeout(plT);
  plLog();
}
// Onglet Flux & réglages affiché : le plugin Bluetooth seul est relu
let flOn = false, flT = 0;
async function fluxPoll() {
  clearTimeout(flT);
  if (!flOn || document.hidden) return;
  try { const r = await api("/api/plugins?id=" + PL_FLUX); fluxRender(r.plugins.find(p => p.id === PL_FLUX)); } catch (_) { }
  clearTimeout(flT);
  if (flOn && !document.hidden) flT = setTimeout(fluxPoll, 2500);
}
window.fluxTabHook = on => { if (on !== flOn) { flOn = on; fluxPoll(); plLog(); } };
async function plInstall(body, what) {
  try {
    if (body instanceof Blob) {
      const r = await fetch("/api/plugins/upload", {method: "POST", headers: {"X-AudioPiTx": "1", "Content-Type": "application/zip"}, body});
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || "HTTP " + r.status);
    } else await api("/api/plugins", body);
    plJobSeen = -1;
    toast("Installation lancée", what, "ok");
  } catch (err) { toast("Installation refusée", err.message, "err"); }
  plPoll();
}
$("#plCat").onclick = e => {
  const b = e.target.closest("[data-cat]");
  if (!b) return;
  const name = b.closest(".cat").querySelector("b").firstChild.textContent, down = b.dataset.down;
  if (down && !confirm(`Revenir à ${name} ${b.closest(".cat").querySelector("b small").textContent} ? La version installée (${down}) est plus récente que celle du catalogue. Les réglages que l'ancienne version connaît sont gardés, les autres sont perdus.`)) return;
  b.disabled = true;
  plInstall({action: "install", id: b.dataset.cat, ...(down ? {downgrade: true} : {})}, name);
};
$("#plFile").onchange = () => { const f = $("#plFile").files[0]; $("#plFile").value = ""; if (f) plInstall(f, f.name); };
$("#plUrlBtn").onclick = () => { const u = $("#plUrl").value.trim(); if (!u) return $("#plUrl").focus(); plInstall({action: "install", url: u}, u); };
$("#plUrl").onkeydown = e => { if (e.key === "Enter") $("#plUrlBtn").click(); };
document.addEventListener("visibilitychange", () => { if (document.hidden) return; if (plOn) plPoll(); fluxPoll(); });
window.plTabHook = plTab;
plTab(location.hash.slice(1) === "plugins");
fluxTabHook(TABS.find(b => b.classList.contains("on"))?.dataset.t === "config");

