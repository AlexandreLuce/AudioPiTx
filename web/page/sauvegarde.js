/* ---------- Sauvegarde de la configuration ---------- */
$("#bkExport").onclick = () => {
  const a = document.createElement("a");
  a.href = "/api/backup/export" + ($("#bkSecrets").checked ? "?secrets=1" : "");
  document.body.appendChild(a); a.click(); a.remove();
};
let bkData = null, bkT = 0;
$("#bkFile").onchange = async () => {
  const f = $("#bkFile").files[0]; $("#bkFile").value = "";
  if (!f) return;
  const box = $("#bkSum"); $("#bkRep").hidden = true;
  try {
    bkData = JSON.parse(await f.text());
    if (bkData.audiopitx !== "configuration") throw new Error("ce fichier n'est pas une sauvegarde AudioPiTx");
  } catch (e) { bkData = null; box.hidden = false; box.className = "wbox err"; box.textContent = "Fichier illisible : " + e.message; return; }
  const d = bkData, parts = [];
  if (d.emitter) parts.push(`Source audio et flux VBAN (${esc(d.emitter.VBAN_IP || "?")}, « ${esc(d.emitter.VBAN_STREAM || "?")} »)`);
  if (d.eq) parts.push("Égaliseur");
  if (d.sendspin) parts.push(`Sendspin (${d.sendspin.SENDSPIN_ENABLED === "1" ? "en marche" : "arrêté"})`);
  if (d.dlna) parts.push(`DLNA (${d.dlna.DLNA_ENABLED === "1" ? "en marche" : "arrêté"})`);
  if (d.snapcast) parts.push(`Snapcast (${d.snapcast.SNAPCAST_ENABLED === "1" ? "en marche" : "arrêté"})`);
  if (d.airplay) parts.push(`AirPlay (${d.airplay.AIRPLAY_ENABLED === "1" ? "en marche" : "arrêté"})`);
  if (d.wifi) parts.push(`Wi-Fi : point d'accès de secours, ${(d.wifi.networks || []).length} réseau(x) connu(s)`);
  if ((d.plugins || []).length) parts.push("Plugins : " + d.plugins.map(p => esc(p.name || p.id) + (p.enabled ? " (en marche)" : "")).join(", "));
  box.hidden = false; box.className = "wbox";
  box.innerHTML = `Sauvegarde de <b>${esc(d.from?.hostname || "?")}</b> (${esc(d.from?.model || "?")}), ${esc((d.exported || "").replace("T", " ").slice(0, 16))}, page ${esc(d.version || "?")} · ${d.secrets ? "avec" : "<b>sans</b>"} les mots de passe
    <ul>${parts.map(p => `<li>${p}</li>`).join("")}</ul>
    <div class="actions"><button class="btn sm" type="button" id="bkNo">Annuler</button><button class="btn primary" type="button" id="bkGo">Restaurer sur ce Pi</button></div>`;
  $("#bkNo").onclick = () => { bkData = null; box.hidden = true; };
  $("#bkGo").onclick = bkRestore;
};
async function bkRestore() {
  if (!bkData || !confirm("Remplacer la configuration de ce Pi par celle du fichier ? Les flux redémarrent (coupure de quelques secondes).")) return;
  $("#bkGo").disabled = true;
  try {
    const r = await api("/api/backup/import", bkData);
    const ul = $("#bkRep");
    ul.innerHTML = r.report.map(([lvl, msg]) => `<li class="${esc(lvl)}">${esc(msg)}</li>`).join("");
    ul.hidden = false; $("#bkSum").hidden = true; bkData = null;
    toast("Configuration restaurée", "Détail ci-dessous.", "ok");
    loadConfig(); api("/api/eq").then(e => { EQ = {...EQDEF, ...e}; renderEq(); }).catch(() => {});
    bkWatch();
  } catch (e) { toast("Restauration refusée", e.message, "err"); $("#bkGo").disabled = false; }
  setTimeout(poll, 1500); setTimeout(wfPoll, 2000);
}
async function bkWatch() {                         // plugins restaurés en arrière-plan
  clearTimeout(bkT);
  try {
    const j = await api("/api/backup");
    if (j.state === "running") { bkT = setTimeout(bkWatch, 3000); return; }
    if (j.state === "ok" && j.log && j.log.length) {
      $("#bkRep").insertAdjacentHTML("beforeend", j.log.map(m => `<li class="info">${esc(m)}</li>`).join(""));
    }
  } catch (_) { bkT = setTimeout(bkWatch, 3000); }   // page qui redémarre après la restauration : redemandé
}
window.sysTabHook(location.hash.slice(1) === "system");

