/* ---------- Basse acid (plugin) : sa carte dans la console tant qu'il est en marche ; façade : bass33-panneau.js ----------
 * Réglages, motifs et touches passent par /api/bass33, que la page web transmet au plugin ; état relu deux fois par seconde, carte visible */
const TBC = {on: false, t: 0};
const tbAcid = Acid($("#tbBox"), {pre: $("#tbPre"), fail: e => toast("Basse acid", e.message, "err"),
  send: c => api("/api/bass33", c).then(() => { if (!c.keys && !c.set && !c.edit) tbPoll(120); return null; })});
function tbRender(p) {
  const was = TBC.on;
  TBC.on = !!p;
  $("#tbCard").hidden = !p;
  $("#tbWeb").hidden = !(p && p.web_port);
  if (p && p.web_port) $("#tbWeb").href = `${location.protocol}//${location.hostname}:${p.web_port}/`;
  if (was !== TBC.on) { renderEq(); tbPoll(0); }
}
function tbPoll(ms) {
  clearTimeout(TBC.t);
  TBC.t = setTimeout(async () => {
    if (!TBC.on) return;                                 // relancé par tbRender
    if (!document.hidden && $("#t-console").classList.contains("on") && !$("#tbCard").classList.contains("folded")) try { tbAcid.update(await api("/api/bass33")); } catch (_) { /* plugin en cours de redémarrage */ }
    tbPoll(500);
  }, ms);
}
{                                                        // réglages par défaut : deux appuis, comme les autres cartes
  const b = $("#tbRst");
  let t = 0;
  const disarm = () => { clearTimeout(t); t = 0; b.classList.remove("arm"); };
  b.onclick = () => { if (!t) { b.classList.add("arm"); t = setTimeout(disarm, 3000); return; } disarm(); tbAcid.push({reset: 1}); };
  b.addEventListener("blur", disarm);
}
