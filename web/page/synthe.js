/* ---------- Synthé (plugin) : sa carte dans la console tant qu'il est en marche ; façade : synthe-panneau.js ----------
 * Réglages et touches passent par /api/synth, que la page web transmet au plugin ; état relu deux fois par seconde, carte visible */
const SYN = {on: false, t: 0};
const synMoog = Moog($("#synBox"), {pre: $("#synPre"), fail: e => toast("Synthé", e.message, "err"),
  send: c => api("/api/synth", c).then(() => { if (!c.keys && !c.set && !("bend" in c)) synPoll(120); return null; })});
function synRender(p) {
  const was = SYN.on;
  SYN.on = !!p;
  $("#synCard").hidden = !p;
  $("#synWeb").hidden = !(p && p.web_port);
  if (p && p.web_port) $("#synWeb").href = `${location.protocol}//${location.hostname}:${p.web_port}/`;
  if (was !== SYN.on) { renderEq(); synPoll(0); }
}
function synPoll(ms) {
  clearTimeout(SYN.t);
  SYN.t = setTimeout(async () => {
    if (!SYN.on) return;                                 // relancé par synRender
    const see = !document.hidden && $("#t-console").classList.contains("on") && !$("#synCard").classList.contains("folded");
    if (see) try { synMoog.update(await api("/api/synth")); } catch (_) {}
    synPoll(500);
  }, ms);
}
(() => {                                                 // réglages par défaut : deux appuis, comme les autres cartes
  const b = $("#synRst");
  let t = 0;
  const disarm = () => { clearTimeout(t); t = 0; b.classList.remove("arm"); };
  b.onclick = () => { if (!t) { b.classList.add("arm"); t = setTimeout(disarm, 3000); return; } disarm(); synMoog.push({reset: 1}); };
  b.addEventListener("blur", disarm);
})();
/* ---------- MPK mini mk2 : programme Synthé, Sirène ou TB-303 + TR-808 appelé depuis la carte ----------
 * Données du plugin Surface de contrôle MIDI (/api/console) : mpk_prog, programme choisi ; mpk_main, le principal ;
 * mpk_synth, mpk_siren et mpk_acid, leur emplacement (négatif : pas encore écrit, il le serait là). Bouton caché sans MPK mini. */
const MPK = {d: null}, MPK_NAMES = {synth: "Synthé", siren: "Sirène", acid: "TB-303 + TR-808"};
function mpkRender(p) {
  const d = p && p.status && p.status.data;
  MPK.d = d && d.mpk_prog ? d : null;
  $$("[data-mpk]").forEach(b => {
    const k = b.dataset.mpk, at = MPK.d ? MPK.d["mpk_" + k] : 0, on = !!at && at === MPK.d.mpk_prog;
    b.hidden = !at;
    b.setAttribute("aria-pressed", on);
    b.title = !at ? "" : on ? `Le MPK mini est sur son programme ${MPK_NAMES[k]} (${at}) ; appuyer pour revenir au programme principal (${MPK.d.mpk_main})`
      : at > 0 ? `Appeler le programme ${MPK_NAMES[k]} (${at}) sur le MPK mini` : `Écrire le programme ${MPK_NAMES[k]} dans le MPK mini, puis l'appeler`;
  });
}
$$("[data-mpk]").forEach(b => b.onclick = async () => {
  const k = b.dataset.mpk, at = MPK.d && MPK.d["mpk_" + k];
  if (!at) return;
  const on = at === MPK.d.mpk_prog;
  if (at < 0 && !confirm(`Écrire le programme ${MPK_NAMES[k]} dans le programme ${-at} du MPK mini ? L'original est sauvegardé ; la page du plugin Surface de contrôle MIDI peut le remettre.`)) return;
  b.disabled = true;
  try { await api("/api/plugins", {action: "command", id: "midi", command: on ? "mpk_main" : "mpk_" + k}); }
  catch (e) { toast("MPK mini", e.message, "err"); }
  setTimeout(() => { b.disabled = false; recPoll(); }, at < 0 ? 2500 : 700);
});
