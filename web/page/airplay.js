/* ---------- AirPlay ---------- */
const AIR_HTML = `<div class="rhead"><span class="zi">${$("#zAp .zi").innerHTML}</span>
  <div class="rinfo"><b class="rname" translate="no"></b><small class="rsub"></small><small class="rmsg"></small></div>
  <span class="b rstate"></span>
  <button class="btn sm rplay" type="button">Lire</button></div>
  <div class="rctl"><input type="password" class="rpw" maxlength="64" autocomplete="off" placeholder="Mot de passe de l'appareil" aria-label="Mot de passe de l'appareil">
  <input type="range" class="rvol" min="0" max="100" step="1" aria-label="Volume de l'appareil"><span class="rvolv"></span></div>`;
let AIR = null, airBusy = false, airSearching = false;
const airTouch = {}, airTouched = id => Date.now() - (airTouch[id] || 0) < 4000;

function airState(ap) {
  const c = ap.conf || {}, st = ap.status, live = ap.service === "active" && st;
  if (!ap.installed) return ["bad", "Non installé"];
  if (c.AIRPLAY_ENABLED !== "1") return ["", "Désactivé"];
  if (ap.service === "failed") return ["bad", "En défaut"];
  if (!live) return ["warn", "Démarrage…"];
  const n = st.playing;
  return n ? ["ok", n > 1 ? `${n} appareils en lecture` : "1 appareil en lecture"] : st.devices.some(d => d.desired) ? ["warn", "Connexion…"] : ["acc", "Prêt"];
}
function airBadge(d) {
  if (d.unsupported) return ["bmut", "Non pris en charge"];
  if (!d.desired) return ["bmut", "Disponible"];
  return {playing: ["bok", "Lit AudioPiTx"], retry: ["bbad", "Nouvel essai…"]}[d.state] || ["bwarn", "Connexion…"];
}

function renderAp(ap) {
  if (!ap) return;
  AIR = ap;
  const c = ap.conf || {}, st = ap.status, on = c.AIRPLAY_ENABLED === "1", live = ap.service === "active" && st;
  const form = $("#airForm");
  if (!form.classList.contains("dirty") && !airBusy) fillForm(form, {AIRPLAY_NAME: c.AIRPLAY_NAME || "AudioPiTx", AIRPLAY_DELAY: c.AIRPLAY_DELAY || "2000"});
  if (!airBusy) setApSwitch(on);
  $("#zAp").classList.toggle("zoff", !on);
  const state = airState(ap), badge = (cls, t) => `<span class="b ${cls}">${esc(t)}</span>`;
  pill("#pAp", state[0], state[1]);
  $("#pAp").hidden = !on;
  $("#pAp span").innerHTML = `<b>AirPlay</b> · ${esc(state[1].toLowerCase())}`;
  const devs = live ? st.devices : [], playing = devs.filter(d => d.state === "playing"), nd = devs.length;
  $("#fAp").textContent = !on ? "désactivé" : !live || playing.length ? state[1].toLowerCase()
    : nd > 1 ? `prêt · ${nd} appareils trouvés` : nd ? "prêt · 1 appareil trouvé" : "prêt · aucun appareil trouvé";
  $("#fApN").classList.toggle("off", !on);
  $(".dot", $("#fApN")).className = "dot " + state[0];
  renderApDevices(live ? st : null);

  const sum = k => playing.reduce((n, d) => n + d[k], 0);
  const rows = [["État", badge(state[0] === "ok" || state[0] === "acc" ? "bok" : state[0] === "bad" ? "bbad" : state[0] ? "bwarn" : "bmut", state[1])]];
  if (live) {
    rows.push(["Source", !st.native ? "—" : (st.native === 44100 ? "44,1 kHz → 16 bits" : `${nf(st.native / 1000, st.native % 1000 ? 1 : 0)} kHz → 44,1 kHz · 16 bits`)
      + (playing.length && !st.live ? " · " + badge("bwarn", "moteur audio muet : silence envoyé") : "")]);
    rows.push(["ffmpeg", st.ffmpeg ? "présent" + (st.soxr ? " · rééchantillonnage soxr" : "") + " · dither TPDF" : badge("bwarn", "absent") + " source à 44,1 kHz seulement"]);
    if (st.error) rows.push(["Conversion", badge("bbad", st.error)]);
    if (!playing.length) rows.push(["En lecture", "aucun appareil"]);
    for (const d of playing) rows.push([d.name, `${d.codec === "pcm" ? "PCM" : "ALAC"} · ${dur(Math.max(0, Math.round(Date.now() / 1000 - d.since)))}`
      + (d.resent ? ` · ${d.resent.toLocaleString(LOC)} paquet(s) renvoyé(s)` : "")
      + (d.missed ? ` · ${badge("bwarn", `${d.missed} paquet(s) perdu(s)`)}` : "") + ` <small>${esc(d.ip)}</small>`]);
  } else if (!ap.installed) rows.push(["Installation", "relancer <code>sudo ./install.sh</code>"]);
  $("#airKv").innerHTML = kv(rows);

  // onglet Statut
  $("#stApName").textContent = on ? "" : "désactivé";
  stFlow("#stApName", !on);
  $("#mApN").textContent = live ? String(playing.length) : "—";
  $("#mApND").textContent = !on ? "flux AirPlay désactivé (Flux & réglages)" : !live ? state[1]
    : playing.length ? playing.map(d => d.name).join(" · ")
    : nd > 1 ? `aucun · ${nd} appareils sur le réseau` : nd ? "aucun · 1 appareil sur le réseau" : "aucun appareil sur le réseau";
  $("#mApLat").innerHTML = (live ? st.delay.toLocaleString(LOC) : "—") + "<small>ms</small>";
  $("#mApLatD").textContent = live ? "de l'entrée aux enceintes, le même pour tous" : "—";
  $("#mApMiss").textContent = live ? String(sum("missed")) : "—";
  $("#mApMissD").textContent = live ? `${sum("resent").toLocaleString(LOC)} renvoyé(s) à temps` : "—";
}

function renderApDevices(st) {
  const box = $("#airList");
  if (!airSearching) $("#airSearch").disabled = !st;
  const list = st ? st.devices : [];
  if (!list.length) {
    box.innerHTML = `<p class="hint">${st ? "Aucun appareil AirPlay trouvé pour l'instant : allumez-le, vérifiez qu'il est sur le même réseau, puis « Rechercher »."
      : "Service AirPlay arrêté : activez-le (interrupteur de la zone)."}</p>`;
    return;
  }
  const hint = $(".hint", box);
  if (hint) hint.remove();
  const keep = new Set(list.map(d => d.id));
  for (const el of $$(".rnd", box)) if (!keep.has(el.dataset.id)) el.remove();
  list.forEach((d, i) => {
    let el = $$(".rnd", box).find(x => x.dataset.id === d.id);
    if (!el) {
      el = document.createElement("div");
      el.className = "rnd";
      el.dataset.id = d.id;
      el.innerHTML = AIR_HTML;
    }
    if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
    el.classList.toggle("on", d.state === "playing");
    $(".rname", el).textContent = d.name;
    $(".rsub", el).textContent = [d.model, d.ip].filter(Boolean).join(" · ");
    const msg = $(".rmsg", el);
    msg.textContent = d.unsupported || d.error || d.note || (d.relaunches ? `${d.relaunches} reprise(s) automatique(s)` : "");
    msg.classList.toggle("err", !!d.error);
    msg.hidden = !msg.textContent;
    const [bc, bt] = airBadge(d);
    $(".rstate", el).className = "b rstate " + bc;
    $(".rstate", el).textContent = bt;
    // mot de passe : demandé s'il manque, ou s'il a été refusé
    const pw = $(".rpw", el), vol = $(".rvol", el), t = airTouched(d.id);
    pw.hidden = d.desired || !!d.unsupported || !((d.locked && !d.password) || /mot de passe/.test(d.error));
    vol.hidden = $(".rvolv", el).hidden = !(d.desired && d.volume != null);
    $(".rctl", el).hidden = pw.hidden && vol.hidden;
    if (!t && document.activeElement !== vol) vol.value = d.volume ?? 0;
    $(".rvolv", el).textContent = `${vol.value} %`;
    const btn = $(".rplay", el);
    if (!btn.dataset.busy) {
      btn.textContent = d.desired ? "Arrêter" : "Lire";
      btn.classList.toggle("danger", d.desired);
      btn.disabled = !!d.unsupported;
    }
  });
}

async function airCmd(cmd, btn, okMsg, okSub = "") {
  if (btn) { btn.disabled = true; btn.dataset.busy = "1"; }
  try { await api("/api/airplay/cmd", cmd); if (okMsg) toast(okMsg, okSub, "ok"); }
  catch (e) { toast("Commande AirPlay refusée", e.message, "err"); }
  if (btn) { delete btn.dataset.busy; btn.disabled = false; }
  setTimeout(poll, 500);
}
const airFind = el => AIR && AIR.status && AIR.status.devices.find(x => x.id === el.dataset.id);
function airPlay(el, d) {
  const b = $(".rplay", el), pw = $(".rpw", el);
  if (d.desired) return airCmd({action: "stop", id: d.id}, b, `${d.name} : arrêté`);
  b.textContent = "…";
  airCmd({action: "play", id: d.id, ...(pw.hidden || !pw.value ? {} : {password: pw.value})}, b,
        `${d.name} : lecture demandée`, "Le son arrive après le retard de lecture (2 s par défaut).");
  pw.value = "";
}
$("#airList").addEventListener("click", e => {
  const el = e.target.closest(".rplay") && e.target.closest(".rnd"), d = el && airFind(el);
  if (d) airPlay(el, d);
});
$("#airList").addEventListener("keydown", e => {
  const el = e.key === "Enter" && e.target.matches(".rpw") && e.target.closest(".rnd"), d = el && airFind(el);
  if (d) airPlay(el, d);
});
$("#airList").addEventListener("input", e => {
  const el = e.target.matches(".rvol") && e.target.closest(".rnd");
  if (!el) return;
  airTouch[el.dataset.id] = Date.now();
  $(".rvolv", el).textContent = `${e.target.value} %`;
});
$("#airList").addEventListener("change", e => {
  const el = e.target.matches(".rvol") && e.target.closest(".rnd");
  if (el) airCmd({action: "volume", id: el.dataset.id, volume: +e.target.value});
});
$("#airSearch").onclick = async () => {
  const b = $("#airSearch");
  airSearching = true;
  b.disabled = true;
  b.textContent = "Recherche…";
  await airCmd({action: "search"});
  setTimeout(() => { airSearching = false; b.textContent = "Rechercher"; b.disabled = false; poll(); }, 4000);
};

function setApSwitch(on) {
  $("#airEn").setAttribute("aria-checked", on);
  $("#airEn span").textContent = on ? "Marche" : "Arrêt";
}
async function airSave(enabled, btn) {
  const form = $("#airForm");
  if (!form.reportValidity()) return false;
  airBusy = true;
  if (btn) btn.disabled = true;
  let done = false;
  try {
    await api("/api/airplay", {...Object.fromEntries(new FormData(form)), AIRPLAY_ENABLED: enabled ? "1" : "0"});
    markClean(form);
    done = true;
    toast(enabled ? (btn ? "Flux AirPlay appliqué" : "Flux AirPlay activé") : "Flux AirPlay désactivé",
          enabled ? "Les appareils AirPlay du réseau apparaissent en quelques secondes." : "Les appareils en cours ont été arrêtés.", "ok");
  } catch (err) { toast("Réglage AirPlay refusé", err.message, "err"); }
  airBusy = false;
  if (btn) btn.disabled = !form.classList.contains("dirty");
  setTimeout(poll, 1500);
  return done;
}
$("#airEn").onclick = async () => {
  const on = $("#airEn").getAttribute("aria-checked") !== "true";
  setApSwitch(on);
  $("#airEn").disabled = true;
  if (!await airSave(on)) setApSwitch(!on);
  $("#airEn").disabled = false;
};
$("#airForm").onsubmit = e => { e.preventDefault(); airSave($("#airEn").getAttribute("aria-checked") === "true", $("button[type=submit]", e.target)); };
$("#airForm").addEventListener("reset", e => { e.preventDefault(); markClean(e.target); if (AIR) renderAp(AIR); });

