"use strict";
// Langue de la page (cookie apx_lang, sinon celle du navigateur) : /lang.js, qui traduit ce que ce programme affiche en français
const LANG = window.APX_LANG || {lang: "fr"}, LOC = {en: "en-GB", de: "de-DE"}[LANG.lang] || "fr-FR";
LANG.start?.();
const $ = (s, e = document) => e.querySelector(s);
const $$ = (s, e = document) => [...e.querySelectorAll(s)];
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const nf = (v, d = 1) => typeof v === "number" ? v.toLocaleString(LOC, {minimumFractionDigits: d, maximumFractionDigits: d}) : "—";

// Réglage retenu dans ce navigateur ; stockage bloqué (cookies refusés) : la page marche sans lui
const stored = k => { try { return localStorage.getItem(k); } catch (_) { return null; } };
const store = (k, v) => { try { localStorage.setItem(k, v); } catch (_) {} };
// Contenu remplacé seulement s'il change : un bouton recréé entre l'appui et le relâchement perd le clic
function put(el, html) { if (el.put !== html) { el.put = html; el.innerHTML = html; } }
// Abandon d'une demande après ms (navigateur ancien : sans AbortSignal.timeout)
function within(ms) {
  if (AbortSignal.timeout) return AbortSignal.timeout(ms);
  const c = new AbortController();
  setTimeout(() => c.abort(), ms);
  return c.signal;
}

// Mot de passe posé ou changé depuis un autre appareil : seul le statut est encore demandé, son bandeau propose de se connecter
let noAuth = false;
const AUTH_TXT = "mot de passe demandé : rechargez la page";
async function api(path, body) {
  if (noAuth && !path.startsWith("/api/status")) throw new Error(AUTH_TXT);
  // Pi injoignable (Wi-Fi perdu) : abandon et nouvel essai, au lieu d'un relevé qui attend sans fin
  const wait = path === "/api/wifi/scan" ? 60000 : path.startsWith("/api/status") ? 8000 : 20000;
  // commandes : seules celles des réglages en direct sont abandonnées (les suivantes attendent leur tour derrière elles) ;
  // les autres peuvent être longues (services, clé USB à réparer) : abandonnées seulement si le Pi a disparu
  const live = {"/api/eq": 10000, "/api/siren": 5000, "/api/synth": 5000, "/api/bass33": 5000, "/api/beat88": 5000, "/api/sampler": 5000, "/api/storage": 660000}[path] || 180000;
  const opt = body === undefined ? {cache: "no-store", signal: within(wait)}
    : {method: "POST", headers: {"Content-Type": "application/json", "X-AudioPiTx": "1"}, body: JSON.stringify(body), signal: within(live)};
  let r;
  try { r = await fetch(path, {...opt, window: null}); }        // window: null : pas de fenêtre de mot de passe à chaque relevé
  catch (e) { throw ["TimeoutError", "AbortError"].includes(e.name) ? new Error("le Raspberry Pi ne répond pas") : e; }
  if (r.status === 401) { noAuth = true; throw new Error(AUTH_TXT); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "HTTP " + r.status);
  return j;
}

let toastT = 0;
function toast(title, detail, cls) {
  const t = $("#toast");
  t.innerHTML = esc(title) + (detail ? "<small>" + esc(detail) + "</small>" : "");
  t.className = "show " + (cls || "");
  clearTimeout(toastT);
  toastT = setTimeout(() => t.className = "", 4000);
}

// Écritures sur la carte SD : débit par jour (dernières 24 h, ou depuis le démarrage) et total depuis le démarrage
// Clé ou disque USB des plugins (Enregistreur) : monté tout seul, à éjecter avant de le retirer
function usbTxt(u) {
  if (!u) return "—";
  const name = esc(u.label || u.model || "sans nom"), go = (a, t) => ` <button class="btn sm" type="button" data-usb="${a}">${t}</button>`;
  switch (u.state) {
    case "none": return "aucun branché";
    case "mounted": return `« ${name} » · ${esc(u.fs_name || "")} · ${nf((u.free || 0) / 1e9, 1)} / ${nf((u.total || 0) / 1e9, 1)} Go libres`
      + (u.msg ? ` <span class="b bwarn">${esc(u.msg)}</span>` : "") + go("eject", "Éjecter");
    case "ejecting": return `« ${name} » · <span class="b bwarn">Éjection : fermeture des fichiers…</span>`;
    case "ejected": return `« ${name} » · <span class="b bok">Éjecté : vous pouvez le retirer</span>` + go("mount", "Monter de nouveau");
    case "removed": return `<span class="b bwarn">« ${name} » retiré sans être éjecté</span> <small>le dernier fichier écrit peut être incomplet</small>`;
    case "error": return `<span class="b bbad">${esc(u.msg || "erreur")}</span>` + (u.disk ? go("mount", "Réessayer") : "");
    default: return `${esc(u.model || "")} <span class="b bwarn">${esc(u.msg || u.state)}</span>`;
  }
}
function sdTxt(sd) {
  if (!sd) return "—";
  const sz = mb => mb >= 1024 ? `${nf(mb / 1024, 1)} Go` : `${nf(mb, 0)} Mo`;
  if (sd.day_mb == null) return `${sz(sd.boot_mb)} depuis le démarrage`;
  if (sd.since_boot) return `≈ ${sz(sd.day_mb)} par jour <small>(moyenne depuis le démarrage : ${sz(sd.boot_mb)})</small>`;
  const span = sd.span_h >= 23.5 ? "24 h" : sd.span_h < 1 ? `${Math.round(sd.span_h * 60)} min` : `${nf(sd.span_h, sd.span_h < 10 ? 1 : 0)} h`;
  return `≈ ${sz(sd.day_mb)} par jour <small>(dernières ${span})</small> · ${sz(sd.boot_mb)} depuis le démarrage`;
}
function dur(s) {
  if (typeof s !== "number") return "—";
  const d = Math.floor(s / 86400), h = Math.floor(s / 3600) % 24, m = Math.floor(s / 60) % 60;
  return d ? `${d} j ${h} h` : h ? `${h} h ${String(m).padStart(2, "0")}` : m ? `${m} min` : `${s} s`;
}

$("#langSel").value = LANG.lang;
$("#langSel").onchange = e => {
  document.cookie = `apx_lang=${e.target.value}; path=/; max-age=31536000; SameSite=Lax`;
  location.reload();
};

