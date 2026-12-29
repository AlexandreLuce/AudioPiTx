/* ---------- Sendspin ---------- */
let SS = null, ssPrev = null;
function ssState(ss) {
  const c = ss.conf || {}, st = ss.status, on = c.SENDSPIN_ENABLED === "1", live = ss.service === "active" && st;
  return !ss.installed ? ["bad", "Non installé"] : !on ? ["", "Désactivé"]
    : ss.service === "failed" ? ["bad", "En défaut"] : !live ? ["warn", "Démarrage…"]
    : st.streaming ? ["ok", "Flux en cours"] : st.connected ? ["acc", "Connecté, au repos"] : ["warn", "En attente de MA"];
}
function renderSs(ss) {
  if (!ss) return;
  SS = ss;
  const c = ss.conf || {}, st = ss.status, on = c.SENDSPIN_ENABLED === "1", live = ss.service === "active" && st;
  const ssForm = $("#ssForm");
  if (!ssForm.classList.contains("dirty") && !ssBusy) fillForm(ssForm, {...c, SENDSPIN_NAME: c.SENDSPIN_NAME || "AudioPiTx",
    SENDSPIN_SIGNAL_DB: c.SENDSPIN_SIGNAL_DB || "-50", SENDSPIN_UNPAIRED: c.SENDSPIN_UNPAIRED === "0" ? "0" : "1"});
  if (!ssBusy) setSsSwitch(on);
  $("#zSs").classList.toggle("zoff", !on);
  const state = ssState(ss), badge = (cls, t) => `<span class="b ${cls}">${esc(t)}</span>`;
  pill("#pSs", state[0], state[1]);
  $("#pSs").hidden = !on;
  $("#pSs span").innerHTML = `<b>Sendspin</b> · ${esc(state[1].toLowerCase())}`;
  $("#fSs").textContent = !on ? "désactivé" : live && st.connected ? `${st.server || "Music Assistant"} · ${state[1].toLowerCase()}` : state[1].toLowerCase();
  $("#fSsN").classList.toggle("off", !on);
  $(".dot", $("#fSsN")).className = "dot " + state[0];

  // débit de blocs calculé entre deux relevés
  const now = Date.now(), chunks = live ? st.chunks : null;
  let cps = null;
  if (ssPrev && chunks !== null && ssPrev.chunks !== null && chunks >= ssPrev.chunks && now > ssPrev.t)
    cps = (chunks - ssPrev.chunks) * 1000 / (now - ssPrev.t);
  ssPrev = {t: now, chunks};
  const f = st && st.format;
  const fmt = f ? `PCM ${(f[0] / 1000).toLocaleString(LOC)} kHz · ${f[1]} bits · ${f[2] === 1 ? "mono" : "stéréo"}` : "";

  $("#ssKv").innerHTML = kv([
    ["État", badge(state[0] === "ok" || state[0] === "acc" ? "bok" : state[0] === "bad" ? "bbad" : "bwarn", state[1])],
    ...(live ? [
      ["Music Assistant", st.connected ? esc(st.server || "connecté") + (st.synced ? "" : " · synchronisation…") : `en attente (port ${st.port})`],
      ["Flux", st.streaming && f ? `${fmt}${cps !== null ? ` · ${nf(cps, 0)} blocs/s` : ""}` : "au repos (entrée non écoutée)"],
      ["Signal", (st.signal === "present" ? badge("bok", "présent") : badge("bwarn", "absent")) + ` <small>seuil ${st.signal_db} dBFS</small>`],
      ["Identifiant", `<span class="mono">${esc(st.client_id.slice(0, 16))}…</span>`],
      ...(st.error ? [["Dernière erreur", esc(st.error)]] : []),
    ] : ss.installed ? [] : [["Installation", "relancer <code>sudo ./install.sh</code> avec un accès internet"]]),
  ]);
  const box = $("#ssPairBox"), win = live && st.pairing_window, code = live && st.pairing_code;
  box.hidden = !live;
  $("#ssCode").hidden = !code;
  $("#ssCode").textContent = code || "";
  $("#ssPairTxt").textContent = code ? "Saisissez ce code dans Music Assistant :"
    : win ? "Appairage ouvert pour 5 minutes : lancez l'appairage de cet appareil depuis Music Assistant."
    : "Appairage (facultatif en accès sans appairage) : lie le Pi à votre Music Assistant par une clé propre (la liaison est chiffrée dans tous les cas).";
  $("#ssPair").hidden = !!(win || code);
  $("#ssCancel").hidden = !(win || code);

  // onglet Statut
  $("#stSsName").textContent = on ? `« ${c.SENDSPIN_NAME || "AudioPiTx"} »` : "désactivé";
  stFlow("#stSsName", !on);
  $("#mSsCon").textContent = !on ? "—" : live && st.connected ? "Connecté" : state[1];
  $("#mSsConD").textContent = !on ? "flux Sendspin désactivé (Flux & réglages)" : live && st.connected
    ? `${st.server || "Music Assistant"}${st.synced ? " · horloge synchronisée" : " · synchronisation…"}` : live ? `en attente sur le port ${st.port}` : "—";
  $("#mSsRate").innerHTML = (live && st.streaming && cps !== null ? nf(cps, 1) : "—") + "<small>/ s</small>";
  $("#mSsRateD").textContent = !on ? "—" : live && st.streaming ? `${fmt} · ${st.chunks.toLocaleString(LOC)} blocs depuis l'ouverture` : "au repos : aucun lecteur n'écoute l'entrée";
  $("#mSsSig").textContent = live ? (st.signal === "present" ? "Présent" : "Absent") : "—";
  $("#mSsSigD").textContent = live ? `seuil ${st.signal_db} dBFS (démarrage automatique dans Music Assistant)` : "—";
}

let ssBusy = false;
function setSsSwitch(on) {
  $("#ssEn").setAttribute("aria-checked", on);
  $("#ssEn span").textContent = on ? "Marche" : "Arrêt";
}
async function ssSave(enabled, btn) {
  const form = $("#ssForm");
  if (!form.reportValidity()) return false;
  ssBusy = true;
  if (btn) btn.disabled = true;
  let done = false;
  try {
    await api("/api/sendspin", {...Object.fromEntries(new FormData(form)), SENDSPIN_ENABLED: enabled ? "1" : "0"});
    markClean(form);
    done = true;
    toast(enabled ? "Flux Sendspin activé" : "Flux Sendspin désactivé", enabled ? "Music Assistant se connectera au Pi dans quelques secondes." : "", "ok");
  } catch (err) { toast("Réglage Sendspin refusé", err.message, "err"); }
  ssBusy = false;
  if (btn) btn.disabled = !form.classList.contains("dirty");
  setTimeout(poll, 1500);
  return done;
}
$("#ssEn").onclick = async () => {
  const on = $("#ssEn").getAttribute("aria-checked") !== "true";
  setSsSwitch(on);
  $("#ssEn").disabled = true;
  if (!await ssSave(on)) setSsSwitch(!on);
  $("#ssEn").disabled = false;
};
$("#ssForm").onsubmit = e => { e.preventDefault(); ssSave($("#ssEn").getAttribute("aria-checked") === "true", $("button[type=submit]", e.target)); };
$("#ssForm").addEventListener("reset", e => { e.preventDefault(); markClean(e.target); if (SS) renderSs(SS); });
async function ssPair(action) {
  try { await api("/api/sendspin/pair", {action}); setTimeout(poll, 1200); }
  catch (e) { toast("Commande refusée", e.message, "err"); }
}
$("#ssPair").onclick = () => ssPair("pair");
$("#ssCancel").onclick = () => ssPair("cancel");

