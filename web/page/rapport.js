// ---------------------------------------------------------------- rapport anonyme (rien n'est envoyé par le Pi)
$("#rpShow").onclick = async () => {
  const b = $("#rpShow"); b.disabled = true; b.textContent = "Préparation…";
  try {
    const r = await api("/api/report");
    const ta = $("#rpText");
    ta.value = r.text; ta.hidden = false;
    rpFit();
    $("#rpIssue").href = r.issue_url; $("#rpIssue").hidden = false;
    $("#rpCopy").hidden = false;
    b.textContent = "Actualiser";
  } catch (e) { toast("Rapport impossible", e.message, "err"); b.textContent = "Préparer le rapport"; }
  b.disabled = false;
};
function rpFit() {                                     // tout le rapport visible (600 px au plus)
  const ta = $("#rpText");
  if (ta.hidden || !ta.offsetParent) return;           // zone repliée ou autre onglet : refait en réapparaissant
  ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight + 4, 600) + "px";
}
let rpW = 0;                                           // largeur vue : refait quand elle change ou que le texte réapparaît
new ResizeObserver(([e]) => {
  const w = Math.round(e.contentRect.width);
  if (!w) { rpW = 0; return; }
  if (w !== rpW) { rpW = w; rpFit(); }
}).observe($("#rpText"));
$("#rpCopy").onclick = async () => {
  const ta = $("#rpText");
  ta.select();
  let ok = false;
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(ta.value); ok = true; } } catch (e) { ok = false; }
  if (!ok) try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  toast(ok ? "Rapport copié" : "Copie impossible", ok ? "" : "Sélectionnez le texte et copiez-le à la main.", ok ? "ok" : "err");
};
$("#upAuto").onchange = async e => {
  try { UPD = await api("/api/update", {action: "settings", enabled: e.target.checked}); upRender(); }
  catch (err) { toast("Réglage refusé", err.message, "err"); }
};
async function upStart(action, msg) {
  if (!confirm(msg)) return;
  try { UPD = await api("/api/update", {action}); upWas = "running"; upRender(); upT = setTimeout(upLoad, 1500); }
  catch (e) { toast("Refusé", e.message, "err"); }
}
$("#upInstall").onclick = () => upStart("install", `Installer ${UPD?.latest?.name || "la nouvelle version"} ? Les flux sont coupés une à deux minutes pendant l'installation ; les réglages sont gardés.`);
$("#upBack").onclick = () => upStart("rollback", `Réinstaller la version précédente (${upComp(UPD?.previous)}) ? Les flux sont coupés une à deux minutes ; les réglages sont gardés.`);
let upHint = null, upAsk = false;
async function upFromStatus(h) {                           // indice du relevé de statut : rafraîchit la zone s'il change
  const k = JSON.stringify(h || null);
  if (k === upHint || upAsk) return;
  upAsk = true;
  if (await upLoad()) upHint = k;                          // demande ratée : refaite au relevé suivant
  upAsk = false;
}

