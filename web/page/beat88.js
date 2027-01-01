/* ---------- Boîte à rythmes Beat88 (plugin) : sa carte dans la console tant qu'elle est en marche ; façade : beat88-panneau.js ----------
 * Commandes par /api/beat88, que la page web transmet au plugin ; état relu deux fois par seconde, carte visible */
const T8 = {on: false, t: 0};
const t8Box = Beat88($("#t8Box"), {fail: e => toast("Boîte à rythmes Beat88", e.message, "err"),
  send: c => api("/api/beat88", c).then(() => { if (!c.set && !c.row && !c.hit) t8Poll(120); return null; })});
function t8Render(p) {
  const was = T8.on;
  T8.on = !!p;
  $("#t8Card").hidden = !p;
  $("#t8Web").hidden = !(p && p.web_port);
  if (p && p.web_port) $("#t8Web").href = `${location.protocol}//${location.hostname}:${p.web_port}/`;
  if (was !== T8.on) { renderEq(); t8Poll(0); }
}
function t8Poll(ms) {
  clearTimeout(T8.t);
  T8.t = setTimeout(async () => {
    if (!T8.on) return;                                  // relancé par t8Render
    const see = !document.hidden && $("#t-console").classList.contains("on") && !$("#t8Card").classList.contains("folded");
    if (see) try { t8Box.update(await api("/api/beat88")); } catch (_) {}
    t8Poll(500);
  }, ms);
}
