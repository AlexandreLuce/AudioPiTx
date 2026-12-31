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
/* ---------- MPK mini : programme Synthé, Sirène, TB-303 + TR-808 ou Sampler appelé depuis la carte ----------
 * Données du plugin Surface de contrôle MIDI (/api/console) : mpk_prog, programme choisi ; mpk_main, le principal ;
 * mpk_synth, mpk_siren, mpk_acid et mpk_sampler, leur emplacement (négatif : pas encore écrit, il le serait là ; 0 : plus de place).
 * Bouton caché sans MPK mini. */
const MPK = {d: null}, MPK_NAMES = {synth: "Synthé", siren: "Sirène", acid: "TB-303 + TR-808", sampler: "Sampler"};
/* Bouton d'une carte : at, son emplacement ; by, joué par « Jouer avec » (mpk_play), qui passe devant le programme choisi ;
 * soft, le Sampler tant qu'il n'est pas dans le MPK mini : son bouton lance « Jouer avec » et n'écrit rien. */
function mpkOf(b) {
  const k = b.dataset.mpk, d = MPK.d || {}, at = d["mpk_" + k], by = d.mpk_play === k;
  return {k, at, by, on: by || !d.mpk_play && at > 0 && at === d.mpk_prog, soft: k === "sampler" && at <= 0};
}
function mpkRender(p) {
  const d = p && p.status && p.status.data;
  MPK.d = d && d.mpk_prog ? d : null;
  $$("[data-mpk]").forEach(b => {
    const {k, at, on, soft, by} = mpkOf(b);
    b.hidden = !at && !soft;
    b.setAttribute("aria-pressed", on);
    b.title = b.hidden ? "" : by ? `Le MPK mini joue ${MPK_NAMES[k]} par « Jouer avec » ; appuyer pour revenir à ses associations`
      : soft ? `Jouer ${MPK_NAMES[k]} avec le MPK mini, sans rien y écrire`
      : on ? `Le MPK mini est sur son programme ${MPK_NAMES[k]} (${at}) ; appuyer pour revenir au programme principal (${MPK.d.mpk_main})`
      : at > 0 ? `Appeler le programme ${MPK_NAMES[k]} (${at}) sur le MPK mini` : `Écrire le programme ${MPK_NAMES[k]} dans le MPK mini, puis l'appeler`;
  });
}
$$("[data-mpk]").forEach(b => b.onclick = async () => {
  const {k, at, on, soft} = mpkOf(b);
  if (!at && !soft) return;
  if (at < 0 && !on && !soft && !confirm(`Écrire le programme ${MPK_NAMES[k]} dans le programme ${-at} du MPK mini ? L'original est sauvegardé ; la page du plugin Surface de contrôle MIDI peut le remettre.`)) return;
  b.disabled = true;
  try { await api("/api/plugins", {action: "command", id: "midi", command: on && !soft ? "mpk_main" : "mpk_" + k}); }
  catch (e) { toast("MPK mini", e.message, "err"); }
  setTimeout(() => { b.disabled = false; recPoll(); }, at < 0 && !soft ? 2500 : 700);
});
