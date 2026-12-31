/* ---------- Sampler (plugin) : sa carte dans la console tant qu'il est en marche ; façade : sampler-panneau.js ----------
 * Commandes par /api/sampler, que la page web transmet au plugin ; état relu deux fois par seconde, carte visible */
const SMP = {on: false, t: 0};
const smpBox = Mpc($("#smpBox"), {fail: e => toast("Sampler", e.message, "err"),
  send: c => api("/api/sampler", c).then(() => { if (!c.set && !c.pad && !c.hit && !c.cell && !("sel" in c)) smpPoll(120); return null; })});
function smpRender(p) {
  const was = SMP.on;
  SMP.on = !!p;
  $("#smpCard").hidden = !p;
  $("#smpWeb").hidden = !(p && p.web_port);
  if (p && p.web_port) $("#smpWeb").href = `${location.protocol}//${location.hostname}:${p.web_port}/`;
  if (was !== SMP.on) { renderEq(); smpPoll(0); }
}
function smpPoll(ms) {
  clearTimeout(SMP.t);
  SMP.t = setTimeout(async () => {
    if (!SMP.on) return;                                 // relancé par smpRender
    const see = !document.hidden && $("#t-console").classList.contains("on") && !$("#smpCard").classList.contains("folded");
    if (see) try { smpBox.update(await api("/api/sampler")); } catch (_) { /* plugin en cours de redémarrage */ }
    smpPoll(500);
  }, ms);
}
