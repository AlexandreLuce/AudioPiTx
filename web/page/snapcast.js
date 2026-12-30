/* ---------- Snapcast ---------- */
const SC_CODEC = {flac: "FLAC", pcm: "PCM", opus: "Opus"};
const SCC_HTML = `<div class="rhead"><span class="zi">${$("#zSc .zi").innerHTML}</span>
  <div class="rinfo"><b class="rname" translate="no"></b><small class="rsub"></small></div>
  <span class="b rstate"></span>
  <button class="btn sm rmute" type="button">Couper</button></div>
  <div class="rctl"><input type="range" class="rvol" min="0" max="100" step="1" aria-label="Volume du lecteur"><span class="rvolv"></span>
  <label class="rlat" title="Retard propre de ce lecteur : compense son ampli, son DAC ou ses enceintes sans fil">Retard propre
  <input type="number" class="rlatv" min="0" max="1000" step="5" aria-label="Retard propre du lecteur (ms)"> ms</label></div>`;
let SC = null, SCEM = null, scBusy = false;
const scVol = {};                                       // volume réglé ici : [instant, valeur], le relevé suivant peut être en retard
const scTouch = {}, scTouched = id => Date.now() - (scTouch[id] || 0) < 4000;
const scFmt = f => f ? `${(f[0] / 1000).toLocaleString(LOC)} kHz · ${f[1]} bits · ${f[2] === 1 ? "mono" : "stéréo"}` : "—";

function scState(sc) {
  const c = sc.conf || {}, st = sc.status, live = sc.service === "active" && st;
  if (!sc.installed) return ["bad", "Non installé"];
  if (c.SNAPCAST_ENABLED !== "1") return ["", "Désactivé"];
  if (sc.service === "failed") return ["bad", "En défaut"];
  if (!live) return ["warn", "Démarrage…"];
  const n = st.clients.filter(k => k.connected).length, ls = `${n} lecteur${n > 1 ? "s" : ""} à l'écoute`;
  if (st.mode !== "remote") return !st.server || !st.server.running ? ["bad", "Serveur arrêté"] : n ? ["ok", ls] : ["acc", "Prêt"];
  if (!st.sink.open) return ["warn", "Serveur injoignable"];
  if (st.mismatch) return ["bad", "Format refusé"];
  if (st.control.ok && st.control.found === false) return ["warn", "Flux absent du serveur"];
  return ["ok", n ? `Envoi · ${ls}` : "Envoi en cours"];
}
function scModeView() {
  const remote = $("#scMode").value === "remote";
  for (const el of $$("#scForm .sclocal")) el.hidden = remote;
  for (const el of $$("#scForm .scremote")) el.hidden = !remote;
  $("#scHost").required = remote;
}

function renderSc(sc, em) {
  if (!sc) return;
  SC = sc;
  if (em !== undefined) SCEM = em;                    // format de la source (ligne du serveur existant)
  em = SCEM;
  const c = sc.conf || {}, st = sc.status, on = c.SNAPCAST_ENABLED === "1", live = sc.service === "active" && st;
  const form = $("#scForm");
  if (!form.classList.contains("dirty") && !scBusy) {
    fillForm(form, {SNAPCAST_MODE: c.SNAPCAST_MODE === "remote" ? "remote" : "local", SNAPCAST_NAME: c.SNAPCAST_NAME || "AudioPiTx",
      SNAPCAST_CODEC: c.SNAPCAST_CODEC || "flac", SNAPCAST_BUFFER: c.SNAPCAST_BUFFER || "1000",
      SNAPCAST_CONTROL: c.SNAPCAST_CONTROL === "0" ? "0" : "1", SNAPCAST_HOST: c.SNAPCAST_HOST || "", SNAPCAST_PORT: c.SNAPCAST_PORT || "4953"});
    scModeView();
  }
  if (!scBusy) setScSwitch(on);
  $("#zSc").classList.toggle("zoff", !on);
  const state = scState(sc), badge = (cls, t) => `<span class="b ${cls}">${esc(t)}</span>`;
  pill("#pSc", state[0], state[1]);
  $("#pSc").hidden = !on;
  $("#pSc span").innerHTML = `<b>Snapcast</b> · ${esc(state[1].toLowerCase())}`;
  const remote = c.SNAPCAST_MODE === "remote";
  const clients = live ? st.clients : [], conn = clients.filter(k => k.connected);
  $("#fSc").textContent = !on ? "désactivé" : remote ? `→ ${c.SNAPCAST_HOST || "?"} · ${state[1].toLowerCase()}` : state[1].toLowerCase();
  $("#fScN").classList.toggle("off", !on);
  $(".dot", $("#fScN")).className = "dot " + state[0];

  // serveur existant : ligne à ajouter à sa configuration
  const sf = em ? `${em.rate}:${em.bus_bits || 24}:${em.bus_ch || 2}` : null;   // flux commun, pas le format VBAN
  const src = live && st.remote ? st.remote.source
    : sf ? `tcp://0.0.0.0:${c.SNAPCAST_PORT || 4953}?name=${c.SNAPCAST_NAME || "AudioPiTx"}&mode=server&sampleformat=${sf}` : "";
  $("#scSrcBox").hidden = !(remote && src);
  if (document.activeElement !== $("#scSrcLine")) $("#scSrcLine").value = "source = " + src;

  renderScClients(live ? st : null, on);

  const rows = [["État", badge(state[0] === "ok" || state[0] === "acc" ? "bok" : state[0] === "bad" ? "bbad" : state[0] ? "bwarn" : "bmut", state[1])]];
  if (live) {
    const srv = st.server, ctl = st.control, ses = st.session;
    if (st.mode !== "remote" && srv) {
      rows.push(["Serveur", srv.running ? `snapserver ${esc(ctl.version || "")} · lecteurs sur le port ${srv.stream_port}`
        + (srv.realtime ? "" : " · " + badge("bwarn", "sans priorité temps réel")) + (srv.restarts ? ` · ${srv.restarts} relance(s)` : "")
        : badge("bbad", srv.error || "arrêté")]);
      rows.push(["Contrôle", srv.control_lan ? `ouvert au réseau · ports ${srv.rpc_port} (JSON-RPC) et ${srv.http_port} (HTTP)`
        + (srv.snapweb ? ` · <a href="http://${esc(location.hostname)}:${srv.http_port}/" target="_blank" rel="noopener">Snapweb</a>` : "")
        : "réservé au Pi (cette page)"]);
      rows.push(["Flux", `${esc(SC_CODEC[srv.codec] || srv.codec)} · ${scFmt(st.format)}${srv.codec === "opus" ? " → 48 kHz · 16 bits" : ""}`
        + ` · retard ${srv.buffer} ms · ${st.feeding ? badge("bok", "en cours") : "au repos (aucun lecteur)"}`]);
    } else if (st.remote) {
      rows.push(["Serveur", `${esc(st.remote.host || "?")} · source TCP, port ${st.remote.port} · `
        + (st.sink.open ? badge("bok", "connecté") : badge("bwarn", st.sink.error || "injoignable"))]);
      rows.push(["Contrôle", !st.remote.rpc_port ? "non interrogé" : ctl.ok ? `snapserver ${esc(ctl.version || "?")}`
        + (ctl.found === false ? " · " + badge("bwarn", `pas de flux « ${st.name} » : ajoutez la ligne ci-dessus`) : "")
        : badge("bwarn", `API injoignable (port ${st.remote.rpc_port})`) + ` <small>${esc(ctl.error)}</small>`]);
      rows.push(["Flux", `PCM ${scFmt(st.format)} · ` + (st.mismatch ? badge("bbad", `le serveur attend ${st.mismatch} : envoi suspendu, corrigez la ligne`)
        : st.feeding ? badge("bok", "envoi en cours") : "en attente du serveur")]);
    }
    if (ses) rows.push(["Horloge de la carte", ses.drift_ppm == null ? "mesure… (1 min)"
      : `${ses.drift_ppm > 0 ? "+" : ""}${nf(ses.drift_ppm, 1)} ppm · ${(st.dropped_frames + st.inserted_frames).toLocaleString(LOC)} trame(s) corrigée(s)`]);
    if (st.lost || st.overflows || st.jumps)
      rows.push(["Incidents", badge("bwarn", `${st.lost} paquet(s) perdu(s) · ${st.overflows} bloc(s) abandonné(s) · ${st.jumps} saut(s)`)]);
    if (sc.debian_server && st.mode !== "remote") rows.push(["Attention", badge("bwarn", "le service snapserver du paquet Debian tourne aussi (mêmes ports)")]);
  } else if (!sc.installed) rows.push(["Installation", "relancer <code>sudo ./install.sh</code>"]);
  else if (!sc.server_installed && !remote) rows.push(["Installation", "snapserver absent : relancer <code>sudo ./install.sh</code>"]);
  $("#scKv").innerHTML = kv(rows);

  // onglet Statut
  const ses = live && st.session;
  $("#stScName").textContent = on ? `« ${c.SNAPCAST_NAME || "AudioPiTx"} »${remote ? " → " + (c.SNAPCAST_HOST || "?") : ""}` : "désactivé";
  stFlow("#stScName", !on);
  $("#mScN").textContent = live ? String(conn.length) : "—";
  $("#mScND").textContent = !on ? "flux Snapcast désactivé (Flux & réglages)" : !live ? state[1]
    : conn.length ? conn.map(k => k.name).join(" · ") : remote && !st.control.ok ? "inconnus (API du serveur injoignable)" : "aucun";
  $("#mScPpm").innerHTML = (ses && ses.drift_ppm != null ? (ses.drift_ppm > 0 ? "+" : "") + nf(ses.drift_ppm, 1) : "—") + "<small>ppm</small>";
  $("#mScPpmD").textContent = !live ? "—" : !ses ? "au repos : aucun son demandé" : ses.drift_ppm == null ? "mesure en cours (1 min)"
    : `${(st.dropped_frames + st.inserted_frames).toLocaleString(LOC)} trame(s) retirée(s) ou doublée(s)`;
  $("#mScErr").textContent = live ? String(st.lost + st.overflows + st.jumps) : "—";
  $("#mScErrD").textContent = live ? `${st.lost} paquet(s) perdu(s) · ${st.overflows} bloc(s) abandonné(s) · ${st.jumps} saut(s)` : "—";
}

function renderScClients(st, on) {
  const box = $("#scList"), list = st ? st.clients : [];
  if (!list.length) {
    box.innerHTML = `<p class="hint">${!on ? "Flux Snapcast arrêté : activez-le (interrupteur de la zone)."
      : !st ? "Démarrage…" : st.mode === "remote" && !st.control.ok ? "Lecteurs inconnus : API de contrôle du serveur injoignable."
      : "Aucun lecteur pour l'instant : lancez snapclient (ou l'appli Snapcast) sur un appareil du réseau."}</p>`;
    return;
  }
  const hint = $(".hint", box);
  if (hint) hint.remove();
  const keep = new Set(list.map(k => k.id));
  for (const el of $$(".rnd", box)) if (!keep.has(el.dataset.id)) el.remove();
  list.forEach((k, i) => {
    let el = $$(".rnd", box).find(x => x.dataset.id === k.id);
    if (!el) {
      el = document.createElement("div");
      el.className = "rnd";
      el.dataset.id = k.id;
      el.innerHTML = SCC_HTML;
    }
    if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
    const t = scTouched(k.id), vol = $(".rvol", el), lat = $(".rlatv", el), mute = $(".rmute", el), muted = k.muted || k.group_muted;
    el.classList.toggle("on", k.connected && !muted);
    $(".rname", el).textContent = k.name;
    $(".rsub", el).textContent = [k.host && k.host !== k.name ? k.host : "", k.ip, k.os, k.version ? "snapclient " + k.version : "",
      !k.connected && k.last_seen ? "vu il y a " + dur(Math.max(0, Math.round(Date.now() / 1000 - k.last_seen))) : ""].filter(Boolean).join(" · ");
    $(".rstate", el).className = "b rstate " + (!k.connected ? "bmut" : muted ? "bwarn" : "bok");
    $(".rstate", el).textContent = !k.connected ? "Déconnecté" : muted ? "Coupé" : "À l'écoute";
    if (!t && document.activeElement !== vol) vol.value = k.volume ?? 100;
    $(".rvolv", el).textContent = `${vol.value} %`;
    if (!t && document.activeElement !== lat) lat.value = k.latency ?? 0;
    if (!t) mute.textContent = k.muted ? "Rétablir" : "Couper";
  });
}

async function scClient(body) {
  try { await api("/api/snapcast/client", body); }
  catch (e) { toast("Commande Snapcast refusée", e.message, "err"); }
  setTimeout(poll, 800);
}
const scFind = el => SC && SC.status && SC.status.clients.find(x => x.id === el.dataset.id);
$("#scList").addEventListener("input", e => {
  const el = e.target.closest(".rnd");
  if (!el || !e.target.matches(".rvol")) return;
  scTouch[el.dataset.id] = Date.now();
  $(".rvolv", el).textContent = `${e.target.value} %`;
});
$("#scList").addEventListener("change", e => {
  const el = e.target.closest(".rnd"), k = el && scFind(el);
  if (!k) return;
  scTouch[k.id] = Date.now();
  if (e.target.matches(".rvol")) {
    scVol[k.id] = [Date.now(), +e.target.value];
    scClient({id: k.id, volume: +e.target.value, muted: k.muted});
  }
  else if (e.target.matches(".rlatv")) {
    const v = Math.round(+e.target.value);
    if (!(v >= 0 && v <= 1000)) return toast("Retard propre : 0 à 1000 ms", "", "err");
    scClient({id: k.id, latency: v});
  }
});
$("#scList").addEventListener("click", e => {
  const b = e.target.closest(".rmute"), el = b && b.closest(".rnd"), k = el && scFind(el);
  if (!k) return;
  scTouch[k.id] = Date.now();
  k.muted = !k.muted;                                  // affiché tout de suite, confirmé au relevé suivant
  b.textContent = k.muted ? "Rétablir" : "Couper";
  // volume du lecteur, pas la position du curseur : un autre appareil a pu le changer
  const [t, v] = scVol[k.id] || [0];
  scClient({id: k.id, volume: Date.now() - t < 4000 ? v : k.volume ?? 100, muted: k.muted});
});
$("#scCopy").onclick = async () => {
  const i = $("#scSrcLine");
  i.select();
  let ok = false;
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(i.value); ok = true; } } catch (e) { ok = false; }
  if (!ok) try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  toast(ok ? "Ligne copiée" : "Copie impossible", ok ? "" : "Sélectionnez la ligne et copiez-la à la main.", ok ? "ok" : "err");
};
$("#scMode").addEventListener("change", scModeView);

function setScSwitch(on) {
  $("#scEn").setAttribute("aria-checked", on);
  $("#scEn span").textContent = on ? "Marche" : "Arrêt";
}
async function scSave(enabled, btn) {
  const form = $("#scForm");
  if (!form.reportValidity()) return false;
  scBusy = true;
  if (btn) btn.disabled = true;
  let done = false;
  try {
    const v = Object.fromEntries(new FormData(form));
    await api("/api/snapcast", {...v, SNAPCAST_ENABLED: enabled ? "1" : "0"});
    markClean(form);
    done = true;
    toast(enabled ? (btn ? "Flux Snapcast appliqué" : "Flux Snapcast activé") : "Flux Snapcast désactivé",
          !enabled ? "" : v.SNAPCAST_MODE === "remote" ? `Envoi vers ${v.SNAPCAST_HOST} dans quelques secondes.`
          : "Les lecteurs Snapcast du réseau trouvent le Pi en quelques secondes.", "ok");
  } catch (err) { toast("Réglage Snapcast refusé", err.message, "err"); }
  scBusy = false;
  if (btn) btn.disabled = !form.classList.contains("dirty");
  setTimeout(poll, 1500);
  return done;
}
$("#scEn").onclick = async () => {
  const on = $("#scEn").getAttribute("aria-checked") !== "true";
  setScSwitch(on);
  $("#scEn").disabled = true;
  if (!await scSave(on)) setScSwitch(!on);
  $("#scEn").disabled = false;
};
$("#scForm").onsubmit = e => { e.preventDefault(); scSave($("#scEn").getAttribute("aria-checked") === "true", $("button[type=submit]", e.target)); };
$("#scForm").addEventListener("reset", e => { e.preventDefault(); markClean(e.target); if (SC) renderSc(SC); });

