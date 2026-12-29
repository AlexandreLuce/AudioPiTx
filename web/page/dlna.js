/* ---------- DLNA ---------- */
const DL_KEYS = ["wav", "wav16", "lpcm", "l16", "flac", "mp3"];
const DL_PROF = {wav: "WAV natif", wav16: "WAV 16 bits", lpcm: "LPCM natif", l16: "LPCM 16 bits", flac: "FLAC", mp3: "MP3 320 kbit/s"};
const DL_LEN = {none: "sans taille (radio)", chunked: "par morceaux", u32: "4 Go (WAV classique)", huge: "très grande"};
const DL_STATE = {PLAYING: "En lecture", TRANSITIONING: "Démarrage…", PAUSED_PLAYBACK: "En pause", STOPPED: "Arrêté", NO_MEDIA_PRESENT: "Disponible"};
const RND_HTML = `<div class="rhead"><span class="zi">${$("#zDl .zi").innerHTML}</span>
  <div class="rinfo"><b class="rname" translate="no"></b><small class="rsub"></small><small class="rmsg"></small></div>
  <span class="b rstate"></span>
  <button class="btn sm rplay" type="button">Lire</button></div>
  <div class="rctl">
  <select class="rprof" aria-label="Format envoyé à ce lecteur" title="Format envoyé à ce lecteur"></select>
  <select class="rlen" aria-label="Taille annoncée à ce lecteur" title="Taille annoncée à ce lecteur"></select>
  <input type="range" class="rvol" min="0" max="100" step="1" aria-label="Volume du lecteur"></div>`;
let DL = null, dlBusy = false, dlSearching = false, dlPrev = {};
const dlTouch = {}, touched = udn => Date.now() - (dlTouch[udn] || 0) < 4000;

function dlState(dl) {
  const c = dl.conf || {}, st = dl.status, live = dl.service === "active" && st;
  if (!dl.installed) return ["bad", "Non installé"];
  if (c.DLNA_ENABLED !== "1") return ["", "Désactivé"];
  if (dl.service === "failed") return ["bad", "En défaut"];
  if (!live) return ["warn", "Démarrage…"];
  const n = st.clients.length;
  return n ? ["ok", `${n} lecteur${n > 1 ? "s" : ""} à l'écoute`] : ["acc", "Prêt"];
}
function rndBadge(r) {
  if (r.state == null) return ["bbad", "Injoignable"];
  if (r.desired) return r.state === "PLAYING" ? ["bok", "Lit AudioPiTx"] : ["bwarn", "Démarrage…"];
  if (r.ours && r.state === "PLAYING") return ["bok", "Lit AudioPiTx"];
  if (r.state === "PLAYING") return ["bwarn", "Autre source"];
  return ["bmut", DL_STATE[r.state] || r.state];
}
function dlFmt(n) { return n ? `${(n[0] / 1000).toLocaleString(LOC)} kHz · ${n[1]} bits · ${n[2] === 1 ? "mono" : "stéréo"}` : "—"; }

function renderDl(dl) {
  if (!dl) return;
  DL = dl;
  const c = dl.conf || {}, st = dl.status, on = c.DLNA_ENABLED === "1", live = dl.service === "active" && st;
  const form = $("#dlForm");
  if (!form.classList.contains("dirty") && !dlBusy) fillForm(form, {DLNA_NAME: c.DLNA_NAME || "AudioPiTx",
    DLNA_SERVER: c.DLNA_SERVER === "0" ? "0" : "1", DLNA_PROFILE: c.DLNA_PROFILE || "wav", DLNA_LENGTH: c.DLNA_LENGTH || "none"});
  if (!dlBusy) setDlSwitch(on);
  $("#zDl").classList.toggle("zoff", !on);
  const state = dlState(dl), badge = (cls, t) => `<span class="b ${cls}">${esc(t)}</span>`;
  pill("#pDl", state[0], state[1]);
  $("#pDl").hidden = !on;
  $("#pDl span").innerHTML = `<b>DLNA</b> · ${esc(state[1].toLowerCase())}`;
  const clients = live ? st.clients : [], nr = live ? st.renderers.length : 0;
  $("#fDl").textContent = !on ? "désactivé" : !live ? state[1].toLowerCase()
    : clients.length ? `${clients.length} à l'écoute` : `prêt · ${nr} lecteur${nr > 1 ? "s" : ""} trouvé${nr > 1 ? "s" : ""}`;
  $("#fDlN").classList.toggle("off", !on);
  $(".dot", $("#fDlN")).className = "dot " + state[0];

  // débit de chaque connexion, calculé entre deux relevés
  const now = Date.now(), rate = {};
  let total = 0, drops = 0;
  for (const k of clients) {
    const p = dlPrev[k.id];
    if (p && k.bytes >= p.bytes && now > p.t) rate[k.id] = (k.bytes - p.bytes) * 8 / (now - p.t) / 1000;
    total += rate[k.id] || 0;
    drops += k.drops;
  }
  dlPrev = Object.fromEntries(clients.map(k => [k.id, {t: now, bytes: k.bytes}]));
  renderRenderers(live ? st : null);

  const rows = [["État", badge(state[0] === "ok" || state[0] === "acc" ? "bok" : state[0] === "bad" ? "bbad" : state[0] ? "bwarn" : "bmut", state[1])]];
  if (live) {
    rows.push(["Serveur de médias", !st.server ? "masqué (envoi depuis cette page seulement)"
      : st.ssdp ? `visible : « ${esc(st.name)} » <small>(${esc(st.ip)}:${st.port})</small>` : badge("bbad", "annonces impossibles (pas de réseau, ou port 1900 occupé)")]);
    rows.push(["Source", dlFmt(st.native) + (clients.length && !st.live ? " · " + badge("bwarn", "moteur audio muet : silence envoyé") : "")]);
    rows.push(["ffmpeg", st.ffmpeg ? "présent : FLAC, MP3, 16 bits jusqu'à 48 kHz" + (st.soxr ? " · rééchantillonnage soxr" : "") + " · dither TPDF en 16 bits"
      : badge("bwarn", "absent") + " WAV et LPCM au format de la source seulement"]);
    if (!clients.length) rows.push(["À l'écoute", "aucun lecteur"]);
    for (const k of clients) rows.push([`${k.who}${k.dms ? " (serveur de médias)" : ""}`,
      `${esc(k.label)} · ${dur(Math.round(Date.now() / 1000 - k.since))}${rate[k.id] !== undefined ? ` · ${nf(rate[k.id], 2)} Mbit/s` : ""}${k.drops ? ` · ${badge("bwarn", `${k.drops} paquet(s) perdu(s)`)}` : ""} <small>${esc(k.ip)}</small>`]);
  } else if (!dl.installed) rows.push(["Installation", "relancer <code>sudo ./install.sh</code>"]);
  $("#dlKv").innerHTML = kv(rows);

  // onglet Statut
  $("#stDlName").textContent = on ? `« ${c.DLNA_NAME || "AudioPiTx"} »` : "désactivé";
  stFlow("#stDlName", !on);
  $("#mDlN").textContent = live ? String(clients.length) : "—";
  $("#mDlND").textContent = !on ? "flux DLNA désactivé (Flux & réglages)" : !live ? state[1]
    : clients.length ? clients.map(k => k.who).join(" · ") : `aucun · ${nr} lecteur${nr > 1 ? "s" : ""} sur le réseau`;
  $("#mDlRate").innerHTML = (live && clients.length ? nf(total, 2) : "—") + "<small>Mbit/s</small>";
  $("#mDlRateD").textContent = live && clients.length ? `${clients.length} connexion${clients.length > 1 ? "s" : ""} HTTP` : "—";
  $("#mDlDrop").textContent = live ? String(drops) : "—";
  $("#mDlDropD").textContent = live ? "lecteur plus lent que la source (dérive d'horloge, réseau)" : "—";
}

function renderRenderers(st) {
  const box = $("#dlList");
  if (!dlSearching) $("#dlSearch").disabled = !st;
  const list = st ? st.renderers : [];
  if (!list.length) {
    box.innerHTML = `<p class="hint">${st ? "Aucun lecteur DLNA trouvé pour l'instant : allumez-le, vérifiez qu'il est sur le même réseau, puis « Rechercher »."
      : "Service DLNA arrêté : activez-le (interrupteur de la zone)."}</p>`;
    return;
  }
  const hint = $(".hint", box);
  if (hint) hint.remove();
  const keep = new Set(list.map(r => r.udn));
  for (const el of $$(".rnd", box)) if (!keep.has(el.dataset.udn)) el.remove();
  const sig = st.profiles.map(p => p.key + p.label).join("|");
  const genLen = DL_LEN[st.length] || st.length;
  list.forEach((r, i) => {
    let el = $$(".rnd", box).find(x => x.dataset.udn === r.udn);
    if (!el) {
      el = document.createElement("div");
      el.className = "rnd";
      el.dataset.udn = r.udn;
      el.innerHTML = RND_HTML;
      $(".rlen", el).innerHTML = `<option value=""></option>` + Object.entries(DL_LEN).map(([k, v]) => `<option value="${k}">Taille : ${v}</option>`).join("");
    }
    if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
    const t = touched(r.udn), prof = $(".rprof", el), len = $(".rlen", el), vol = $(".rvol", el);
    el.classList.toggle("on", r.desired);
    const accepts = ["wav", "flac", "l16", "l24", "mp3"].filter(k => r.sink[k]).map(k => k.toUpperCase()).join(", ");
    $(".rname", el).textContent = r.name;
    $(".rname", el).title = r.sink.known ? "Formats annoncés : " + (accepts || "aucun format connu") : "Formats annoncés inconnus";
    const playing = r.desired && st.profiles.find(p => p.key === r.playing);
    $(".rsub", el).textContent = [[r.manufacturer, r.model].filter(Boolean).join(" "), r.ip].filter(Boolean).join(" · ")
      + (playing ? ` · ${playing.label}` : "");
    const msg = $(".rmsg", el);
    msg.textContent = r.error || r.note || (r.relaunches ? `${r.relaunches} relance(s) automatique(s)` : "");
    msg.classList.toggle("err", !!r.error);
    msg.hidden = !msg.textContent;
    const [bc, bt] = rndBadge(r);
    $(".rstate", el).className = "b rstate " + bc;
    $(".rstate", el).textContent = bt;
    const autoLbl = (st.profiles.find(p => p.key === r.auto) || {}).label || DL_PROF[r.auto];
    if (prof.dataset.sig !== sig + r.auto && document.activeElement !== prof) {
      prof.innerHTML = `<option value="auto">Auto · ${esc(autoLbl)}</option>` + DL_KEYS.map(k => {
        const p = st.profiles.find(x => x.key === k);
        return `<option value="${k}"${p ? "" : " disabled"}>${esc(p ? p.label : DL_PROF[k] + (st.missing.includes(k) ? " (ffmpeg absent)" : ""))}</option>`;
      }).join("");
      prof.dataset.sig = sig + r.auto;
    }
    $("option", len).textContent = `Taille : générale · ${genLen}`;
    if (!t && document.activeElement !== prof) prof.value = r.pref;
    if (!t && document.activeElement !== len) len.value = r.length || "";
    const showVol = r.can_volume && r.volume != null && (r.desired || r.ours);
    vol.hidden = !showVol;
    if (showVol && !t && document.activeElement !== vol) vol.value = r.volume;
    vol.title = `Volume du lecteur : ${r.volume ?? "—"}`;
    const btn = $(".rplay", el);
    if (!btn.dataset.busy) {
      btn.textContent = r.desired ? "Arrêter" : "Lire";
      btn.classList.toggle("danger", r.desired);
      btn.disabled = r.state == null && !r.desired;
    }
  });
}

async function dlCmd(cmd, btn, okMsg) {
  if (btn) { btn.disabled = true; btn.dataset.busy = "1"; }
  let ok = false;
  try { await api("/api/dlna/cmd", cmd); ok = true; if (okMsg) toast(okMsg, "", "ok"); }
  catch (e) { toast("Commande DLNA refusée", e.message, "err"); }
  if (btn) { delete btn.dataset.busy; btn.disabled = false; }
  setTimeout(poll, 500);
  return ok;
}
const dlFind = el => DL && DL.status && DL.status.renderers.find(x => x.udn === el.dataset.udn);
$("#dlList").addEventListener("click", e => {
  const b = e.target.closest(".rplay"), el = b && b.closest(".rnd"), r = el && dlFind(el);
  if (!r) return;
  if (r.desired) dlCmd({action: "stop", udn: r.udn}, b, `${r.name} : arrêt demandé`);
  else {
    b.textContent = "…";
    dlCmd({action: "play", udn: r.udn, profile: $(".rprof", el).value, length: $(".rlen", el).value}, b)
      .then(ok => { if (ok) toast(`${r.name} : lecture demandée`, "Le son arrive après la mise en mémoire tampon du lecteur (1 à 10 s).", "ok"); });
  }
});
$("#dlList").addEventListener("change", e => {
  const el = e.target.closest(".rnd"), r = el && dlFind(el);
  if (!r) return;
  dlTouch[r.udn] = Date.now();
  if (e.target.matches(".rvol")) dlCmd({action: "volume", udn: r.udn, volume: +e.target.value});
  else if (e.target.matches(".rprof, .rlen"))
    dlCmd({action: "pref", udn: r.udn, profile: $(".rprof", el).value, length: $(".rlen", el).value}, null,
          r.desired ? `${r.name} : relancé avec ce format` : "");
});
$("#dlSearch").onclick = async () => {
  const b = $("#dlSearch");
  dlSearching = true;
  b.disabled = true;
  b.textContent = "Recherche…";
  await dlCmd({action: "search"});
  setTimeout(() => { dlSearching = false; b.textContent = "Rechercher"; b.disabled = false; poll(); }, 4000);
};

function setDlSwitch(on) {
  $("#dlEn").setAttribute("aria-checked", on);
  $("#dlEn span").textContent = on ? "Marche" : "Arrêt";
}
async function dlSave(enabled, btn) {
  const form = $("#dlForm");
  if (!form.reportValidity()) return false;
  dlBusy = true;
  if (btn) btn.disabled = true;
  let done = false;
  try {
    await api("/api/dlna", {...Object.fromEntries(new FormData(form)), DLNA_ENABLED: enabled ? "1" : "0"});
    markClean(form);
    done = true;
    toast(enabled ? (btn ? "Flux DLNA appliqué" : "Flux DLNA activé") : "Flux DLNA désactivé",
          enabled ? "Les lecteurs DLNA du réseau apparaissent en quelques secondes." : "Les lecteurs en cours ont été arrêtés.", "ok");
  } catch (err) { toast("Réglage DLNA refusé", err.message, "err"); }
  dlBusy = false;
  if (btn) btn.disabled = !form.classList.contains("dirty");
  setTimeout(poll, 1500);
  return done;
}
$("#dlEn").onclick = async () => {
  const on = $("#dlEn").getAttribute("aria-checked") !== "true";
  setDlSwitch(on);
  $("#dlEn").disabled = true;
  if (!await dlSave(on)) setDlSwitch(!on);
  $("#dlEn").disabled = false;
};
$("#dlForm").onsubmit = e => { e.preventDefault(); dlSave($("#dlEn").getAttribute("aria-checked") === "true", $("button[type=submit]", e.target)); };
$("#dlForm").addEventListener("reset", e => { e.preventDefault(); markClean(e.target); if (DL) renderDl(DL); });

