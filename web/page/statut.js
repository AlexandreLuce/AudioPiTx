/* ---------- Statut ---------- */
const SVC_TXT = {active: "En émission", activating: "Démarrage…", deactivating: "Arrêt…", inactive: "Arrêté", failed: "En défaut"};

// Santé des flux (incidents de la dernière minute, état de chaque flux en marche) et qualité de la connexion
// (liaison et signal Wi-Fi du Pi, ping vers la box, temps de réponse du Pi à cette page)
let RTT = [];
function renderHealth(s) {
  const h = s.health, n = s.network, ph = $("#pHealth"), pn = $("#pNet");
  ph.hidden = !h;
  if (h) {
    const bad = h.flows.filter(f => f.state !== "ok");
    pill("#pHealth", h.state, "");
    $("span", ph).innerHTML = `<b>Santé</b> · ${h.state === "ok" ? `${h.flows.length} flux ${h.flows.length > 1 ? "sains" : "sain"}`
      : esc(bad.map(f => f.name).join(", ")) + (h.state === "bad" ? " en défaut" : " : alerte")}`;
    ph.title = `Santé des flux (incidents des ${h.window_s} dernières s) :\n` + h.flows.map(f =>
      `${f.state === "ok" ? "✓" : f.state === "warn" ? "⚠" : "✗"} ${f.name} : ${f.issues.length ? f.issues.join(" ; ") : "aucun incident"}`).join("\n");
  }
  pn.hidden = !n;
  if (n) {
    // temps de réponse de la page : moyenne de 3 relevés au moins (le premier, au chargement, est toujours lent)
    const pg = n.ping || {}, rtt = RTT.length >= 3 ? RTT.reduce((a, b) => a + b, 0) / RTT.length : null;
    const link = {ethernet: "Ethernet", wifi: "Wi-Fi", ap: "Point d'accès", none: "Hors réseau"}[n.link] || n.link;
    const sig = n.link === "wifi" && n.signal != null ? ` ${n.signal} %` : "";
    let cls = n.state;
    if (cls === "ok" && rtt != null && rtt > 400) cls = "warn";              // page lente à joindre le Pi
    pill("#pNet", cls, "");
    $("span", pn).innerHTML = `<b>${esc(link)}</b>${esc(sig)}` + (pg.avg_ms != null ? ` · ${nf(pg.avg_ms, pg.avg_ms < 10 ? 1 : 0)} ms` : "")
      + (pg.loss_pct ? ` · ${pg.loss_pct} % perdus` : "");
    pn.title = [`Connexion du Pi : ${link}${n.interface ? " (" + n.interface + ")" : ""}`,
      n.link === "wifi" && n.signal != null ? `Signal Wi-Fi : ${n.signal} % (${n.level_dbm} dBm)` : "",
      pg.count ? `Ping vers la box ${n.gateway || ""} : moyenne ${nf(pg.avg_ms, 1)} ms, pointe ${nf(pg.max_ms, 1)} ms, ${pg.loss_pct} % perdus (${pg.count} essais)` : "Ping vers la box : mesure en cours",
      rtt != null ? `Réponse du Pi à cette page : ${Math.round(rtt)} ms` : ""].filter(Boolean).join("\n");
  }
}
function pill(id, cls, txt) { const p = $(id); $(".dot", p).className = "dot " + cls; $("span", p).textContent = txt; }
function setBar(id, frac, color) { const b = $(id); b.style.width = clamp(frac * 100, 0, 100) + "%"; b.style.background = color; }
// Même tableau, ligne par ligne : seules les valeurs qui changent sont récrites (boutons gardés)
function kvPut(el, rows) {
  put(el, rows.map(([k]) => `<tr><td>${esc(k)}</td><td></td></tr>`).join(""));
  rows.forEach(([, v], i) => put(el.rows[i].cells[1], String(v)));
}
function kv(rows) { return rows.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${v}</td></tr>`).join(""); }

function render(s) {
  try { pwRender(s.auth); } catch (e) { }                // zone du mot de passe pas encore prête (premier relevé)
  const sv = s.service || {}, em = s.emitter, h = s.host || {}, c = s.conf || {};
  const act = sv.ActiveState === "active", vs = s.vban_service || {};
  limModel(h.model);
  // flux VBAN : son propre service ; interrupteur = réglage (VBAN_ENABLED), état = service et son relevé
  const vbOn = c.VBAN_ENABLED !== "0";                                 // absent : en marche (comme à l'installation)
  const vbRun = !!(em && em.vban), vbStarting = vs.ActiveState === "activating" || vs.ActiveState === "active";
  const vbCls = act ? (!vbOn ? "" : !vbRun ? (vbStarting ? "warn" : "bad") : em.resolved === 0 || em.stall ? "warn" : "ok")
    : sv.ActiveState === "activating" ? "warn" : "bad";
  const vbTxt = act && !vbOn ? "Arrêté" : act && !vbRun ? (vbStarting ? "Démarrage" : "Service VBAN arrêté")
    : act && em.resolved === 0 ? "Destination introuvable" : act && em && em.stall ? "Pas de signal I2S"
    : SVC_TXT[sv.ActiveState] || sv.ActiveState || "inconnu";
  if (!vbBusy) setVbSwitch(vbOn);
  $("#zVban").classList.toggle("zoff", !vbOn);
  document.title = "AudioPiTx" + (h.hostname && h.hostname !== "audiopitx" ? " · " + h.hostname : "");
  $("#hostSub").textContent = [h.hostname, (h.model || "").replace(/^Raspberry Pi/, "Pi").replace(" Model ", " ").replace(/ Rev [\d.]+$/, ""), h.ip]
    .filter(Boolean).join(" · ");
  pill("#pVb", vbCls, vbTxt);
  $("#pVb").hidden = !vbOn;                              // en-tête : une pastille par flux activé
  $("#pVb span").innerHTML = `<b>VBAN</b> · ${esc(vbTxt.toLowerCase())}`;
  renderHealth(s);
  evSync(s.events);
  // format du flux commun (24 bits stéréo), celui que reçoivent tous les flux ; VBAN a le sien (tableau Système)
  const rate = em ? em.rate : +c.VBAN_RATE, bits = em && em.bus_bits ? em.bus_bits : 24, ch = em && em.bus_ch ? em.bus_ch : 2;
  const fmtTxt = rate ? `${(rate / 1000).toLocaleString(LOC)} kHz · ${bits} bits · ${ch === 1 ? "mono" : "stéréo"}` : "—";
  $("#fSrc").textContent = em && em.stall ? "pas de signal I2S" : fmtTxt;
  $("#zSrcB").className = "b " + (em ? (em.stall ? "bwarn" : "bok") : "bbad");
  $("#zSrcB").textContent = em ? (em.stall ? "Pas de signal I2S" : `Capture ${esc(em.fmt)}`) : "Moteur audio arrêté";
  const dest = `${c.VBAN_IP || "?"}:${c.VBAN_PORT || "?"} · « ${c.VBAN_STREAM || "?"} »`;
  $("#fVb").textContent = vbOn ? dest : "arrêté";
  $("#fVbN").classList.toggle("off", !vbOn);
  $(".dot", $("#fVbN")).className = "dot " + vbCls;
  $("#stVbDest").textContent = vbOn ? "→ " + dest : "arrêté";
  stFlow("#stVbDest", !vbOn);
  $("#zVbB").className = "b " + (vbCls === "ok" ? "bok" : vbCls === "warn" ? "bwarn" : vbCls ? "bbad" : "bmut");
  $("#zVbB").textContent = vbTxt;

  // métriques
  const exp = em && em.expected_pps, pps = s.pps;
  $("#mPps").innerHTML = (typeof pps === "number" ? nf(pps, 1) : "—") + "<small>/ s</small>";
  const ok = typeof pps === "number" && exp && Math.abs(pps - exp) <= exp * 0.05;
  const vbIss = (((s.health || {}).flows || []).find(f => f.id === "vban") || {}).issues || [];   // raison de l'alerte
  $("#mPpsD").textContent = act && !vbOn ? "flux VBAN arrêté (Flux & réglages)" : vbRun && vbIss.length ? "⚠ " + vbIss.join(" ; ") : exp ? `attendu ≈ ${nf(exp, 1)} / s${typeof pps === "number" ? (ok ? " ✓" : " ⚠") : ""} · ${em.fpp} trames par paquet` : act ? "mesure…" : "moteur audio arrêté";
  setBar("#mPpsB", exp && typeof pps === "number" ? pps / exp : 0, ok ? "var(--ok)" : "var(--warn)");
  const mbps = em && typeof pps === "number" ? pps * (em.packet_bytes + 28) * 8 / 1e6 : null;   // + en-têtes UDP/IP
  $("#mRate").innerHTML = (mbps === null ? "—" : nf(mbps, 2)) + "<small>Mbit/s</small>";
  $("#mRateD").textContent = em ? `paquets de ${em.packet_bytes} octets vers ${c.VBAN_IP}` : "—";
  $("#mCpu").innerHTML = (typeof s.cpu === "number" ? nf(s.cpu, 1) : "—") + "<small>%</small>";
  const cd = s.cpu_detail || {};
  $("#mCpuD").textContent = "d'un cœur" + (typeof cd.vban === "number" ? ` (VBAN ${nf(cd.vban, 1)})` : "") + " · charge système " + (h.load || []).join("  ");
  setBar("#mCpuB", (s.cpu || 0) / 100, (s.cpu || 0) > 60 ? "var(--warn)" : "var(--acc)");
  const t = h.temp_c;
  $("#mTemp").innerHTML = (typeof t === "number" ? nf(t, 1) : "—") + "<small>°C</small>";
  $("#mTempD").textContent = typeof t !== "number" ? "—" : t < 60 ? "Normale" : t < 75 ? "Élevée" : "Critique : le Pi ralentit vers 80 °C";
  setBar("#mTempB", typeof t === "number" ? (t - 20) / 65 : 0, t < 60 ? "var(--ok)" : t < 75 ? "var(--warn)" : "var(--bad)");
  $("#mUp").textContent = dur(s.since_s);
  $("#mUpD").textContent = +sv.NRestarts ? `${sv.NRestarts} redémarrage(s) automatique(s)` : act ? "sans redémarrage automatique" : "—";
  const drop = em ? em.drop || 0 : 0;                                  // paquets abandonnés : réseau saturé
  $("#mErr").textContent = em ? em.err + em.xrun + drop : "—";
  $("#mErrD").textContent = em ? `${drop} paquet(s) perdu(s), réseau lent · ${em.err} envoi(s) UDP refusé(s) · ${em.xrun} débordement(s) ALSA${em.lost ? ` · ${em.lost} trame(s) sautée(s) par VBAN, Pi surchargé` : ""}` : "—";
  $("#zvPps").textContent = typeof pps === "number" ? nf(pps, 1) + (exp ? (ok ? " ✓" : " ⚠") : "") : "—";
  $("#zvRate").textContent = mbps === null ? "—" : nf(mbps, 2) + " Mbit/s";
  $("#zvErr").textContent = em ? String(em.err + em.xrun + drop) : "—";
  $("#sCapture").textContent = s.capture && s.capture.length
    ? s.capture.map(x => `[${x.card}]\n${x.hw_params}`).join("\n\n")
    : "Aucune capture en cours.\n\n" + (s.cards || "");
  const lg = $("#sLog"), atEnd = lg.scrollHeight - lg.scrollTop - lg.clientHeight < 30;
  if ("log" in s && lg.textContent !== (s.log || "—")) {                // relevé sans journal : hors onglet Système
    lg.textContent = s.log || "—";
    if (atEnd) lg.scrollTop = lg.scrollHeight;                         // lignes récentes en bas
  }
  $("#sEmit").innerHTML = em ? kv([
    ["Programme", `audiopitx-engine ${esc(em.version)}` + (em.vban_version ? ` · audiopitx-vban ${esc(em.vban_version)}` : "")],
    ["Capture", `${esc(em.fmt)} · ${em.rate} Hz · stéréo`],
    ["Flux commun", `${esc(em.bus || "/run/audiopitx/audio")} · ${em.bus_bits || 24} bits · stéréo`],
    ["Carte ADC", em.adc === 1 ? "à quartz : elle fournit ses horloges" : em.adc === 2 ? `sans quartz : horloge SCKI ${nf(em.rate * 256 / 1e6, 4)} MHz fournie par le Pi (GPIO4)`
      : em.mclk ? "non reconnue (horloge SCKI en essai sur GPIO4)" : "non reconnue"],
    ...(em.lr_fix == null ? [] : [["Trame I2S", em.lr_fix ? "décalée d'un échantillon par le Pi : voies remises en ordre"
      : "alignée" + (em.lr_switches ? ` (corrigée ${em.lr_switches} fois depuis le démarrage)` : "")]]),
    ["Transmis en VBAN", (em.vban ? "" : "(arrêté) ") + `${em.bits} bits · ${em.ch === 1 ? "mono" : "stéréo"} · ${em.fpp} trames/paquet`],
    ["Tampon ALSA", `${em.buffer} trames · période ${em.period} (${nf(em.period / em.rate * 1000, 1)} ms)`],
    ["Paquets envoyés", em.pk.toLocaleString(LOC)],
    ["Réglage égaliseur", {live: "en cours", saved: "enregistré", default: "par défaut"}[em.eq_src] || esc(em.eq_src)],
    ["Erreurs UDP du système", esc(s.udp_sndbuf_errors ?? "—")],
  ]) : kv([["État", "moteur audio arrêté"]]);
  $("#devices").innerHTML = (s.devices || []).map(d => `<option value="${esc(d)}">`).join("");

  // système
  $("#sSvc").innerHTML = kv([
    ["État", `<span class="b ${act ? "bok" : sv.ActiveState === "activating" ? "bwarn" : "bbad"}">${esc(SVC_TXT[sv.ActiveState] || sv.ActiveState)}</span>`],
    ["Sous-état", esc(sv.SubState || "—")],
    ["PID", esc(+sv.MainPID ? sv.MainPID : "—")],
    ["Démarré le", esc(sv.ActiveEnterTimestamp || "—")],
    ["Redémarrages auto.", esc(sv.NRestarts ?? "—")],
  ]);
  const th = h.throttled;
  const thTxt = th == null ? "—" : (th & 1) ? '<span class="b bbad">Sous-tension en cours</span>'
    : (th & 0x50000) ? '<span class="b bwarn">Sous-tension constatée depuis le démarrage</span>' : '<span class="b bok">Correcte</span>';
  kvPut($("#sHost"), [
    ["Modèle", esc(h.model)], ["Système", esc(h.os)], ["Noyau", esc(h.kernel)],
    ["Nom · adresse", `<span translate="no">${esc(h.hostname)}</span> · ${esc(h.ip)}`],
    ["Allumé depuis", dur(h.uptime_s)],
    ["Mémoire disponible", `${h.mem_avail_mb} / ${h.mem_total_mb} Mo`],
    ["Carte SD libre", `${nf(h.disk_free_gb, 1)} / ${nf(h.disk_total_gb, 1)} Go`],
    ["Écritures sur la carte", sdTxt(h.sd)],
    ["Clé ou disque USB", usbTxt(h.usb)],
    ["Alimentation", thTxt],
  ]);
  const ssv = s.sendspin && s.sendspin.status && s.sendspin.status.version;
  const dlv = s.dlna && s.dlna.status && s.dlna.status.version;
  const scv = s.snapcast && s.snapcast.status && s.snapcast.status.version;
  const apv = s.airplay && s.airplay.status && s.airplay.status.version;
  upFromStatus(s.update);
  $("#foot").textContent = `AudioPiTx${s.release ? " " + s.release : ""} · page ${s.version} · ${em ? "audiopitx-engine " + em.version : "moteur audio arrêté"}${ssv ? " · passerelle Sendspin " + ssv : ""}${dlv ? " · DLNA " + dlv : ""}${scv ? " · Snapcast " + scv : ""}${apv ? " · AirPlay " + apv : ""} · ${h.model || "Raspberry Pi"}`;
  renderSs(s.sendspin);
  renderDl(s.dlna);
  renderSc(s.snapcast, em);
  renderAp(s.airplay);
}

