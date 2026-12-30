/* ---------- Mises à jour ---------- */
let UPD = null, upT = 0, upWas = null;
const upDate = t => t ? new Date(typeof t === "number" ? t * 1000 : t).toLocaleString(LOC, {dateStyle: "medium", timeStyle: "short"}) : "—";
const upComp = m => m ? Object.entries(m.components || {}).filter(([k]) => ["page", "engine"].includes(k)).map(([k, v]) => `${m.names?.[k] || k} ${v}`).join(" · ") : "";
function upRender() {
  const u = UPD; if (!u) return;
  const inst = u.installed || {}, l = u.latest, j = u.job, run = j?.state === "running";
  const ups = (u.changes || []).filter(c => c.kind !== "down");
  $("#upKv").innerHTML = kv([
    ["Installé", esc(`AudioPiTx ${inst.release || "?"} · ${upComp(inst)}`)],
    ["Dernière version publiée", l ? `${esc(l.name)}${l.prerelease ? " (préversion)" : ""} · ${esc(upDate(l.published))}${l.url ? ` · <a href="${esc(l.url)}" target="_blank" rel="noopener">notes</a>` : ""}` : "—"],
    ...(u.previous ? [["Version précédente gardée", esc(`AudioPiTx ${u.previous.release || "?"} · ${upComp(u.previous)}`)]] : []),
    ["Dernière vérification", u.checked ? esc(upDate(u.checked)) + (u.error ? ` <span class="b bwarn">${esc(u.error)}</span>` : "") : (u.enabled ? "dans les 2 min qui suivent le démarrage" : "jamais (vérification désactivée)")],
  ]);
  const b = $("#zUpB");
  b.className = "b " + (run ? "bwarn" : u.available ? "bok" : u.error ? "bwarn" : "bmut");
  b.textContent = run ? "Installation…" : u.available ? "Nouvelle version" : l ? "À jour" : "—";
  $("#pUpd").hidden = !u.available && !run;
  const nw = $("#upNew");
  nw.hidden = !u.available;
  if (u.available) nw.innerHTML = `<b>${esc(l?.name || "Nouvelle version")}</b> : ${ups.length ? ups.map(c => `${esc(c.name)} ${esc(c.local || "absent")} → <b>${esc(c.remote)}</b>`).join(", ") : "nouveau numéro de version"}.`
      + (ups.some(c => c.id.startsWith("plugin:")) ? " Les plugins installés se mettent à jour ensuite dans l'onglet Plugins." : "")
      + (u.signed ? "" : " <b>Cette version n'a pas d'archive signée : elle ne s'installe pas depuis la page</b> (mise à jour à la main, voir « Installation et mise à jour » dans le wiki).")
      + (l?.body ? `<details><summary>Notes de version</summary><pre class="upnotes">${esc(l.body)}</pre></details>` : "");
  const jb = $("#upJob");
  jb.hidden = !j;
  if (j) {
    const what = j.action === "rollback" ? "Réinstallation de la version précédente" : "Installation de la mise à jour";
    jb.className = "wbox" + (j.state === "error" ? " err" : "");
    jb.innerHTML = (run ? `${what} : ${esc(j.step || "…")}` : j.state === "ok" ? `${what} : terminé${j.finished ? " (" + esc(upDate(j.finished)) + ")" : ""}.${j.reboot ? " <b>Redémarrez le Pi pour finir</b> (configuration de démarrage modifiée)." : ""}`
        : `${what} : <b>échec</b> — ${esc(j.error || "")}`)
      + (j.log ? `<details${j.state === "error" ? " open" : ""}><summary>Journal</summary><pre class="upnotes">${esc(j.log)}</pre></details>` : "");
  }
  $("#upInstall").hidden = !u.available || run || !u.signed;
  $("#upBack").hidden = !u.previous || run;
  $("#upCheck").disabled = run;
  $("#upAuto").checked = !!u.enabled;
}
async function upLoad() {
  clearTimeout(upT);
  try {
    UPD = await api("/api/update");
    const run = UPD.job?.state === "running";
    if (upWas === "running" && !run && UPD.job) {          // installation finie : la page a peut-être changé
      toast(UPD.job.state === "ok" ? "Mise à jour installée" : "Mise à jour : échec", UPD.job.state === "ok" ? "La page se recharge." : (UPD.job.error || ""), UPD.job.state === "ok" ? "ok" : "err");
      if (UPD.job.state === "ok") setTimeout(() => location.reload(), 2500);
    }
    upWas = UPD.job?.state || null;
    upRender();
    if (run) upT = setTimeout(upLoad, 2000);
    return true;
  } catch (e) {
    if (upWas === "running") { $("#upJob").innerHTML = "Installation : redémarrage de la page…"; upT = setTimeout(upLoad, 3000); }
  }
}
$("#upCheck").onclick = async () => {
  const b = $("#upCheck"); b.disabled = true; b.textContent = "Vérification…";
  try { UPD = await api("/api/update", {action: "check"}); upRender(); toast(UPD.error ? "Vérification impossible" : UPD.available ? "Nouvelle version disponible" : "AudioPiTx est à jour", UPD.error || (UPD.latest?.name || ""), UPD.error ? "err" : "ok"); }
  catch (e) { toast("Vérification refusée", e.message, "err"); }
  b.disabled = false; b.textContent = "Vérifier maintenant";
};
