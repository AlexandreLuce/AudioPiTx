/* ---------- Enregistreur (plugin) : sa carte dans la console tant que le plugin est en marche, qu'il
   enregistre ou non ; relue chaque seconde, seulement onglet Console affiché ---------- */
let recT = 0, recOn = false;
const hms = s => { s = Math.floor(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); };
const sizeTxt = b => b >= 1e9 ? nf(b / 1e9, 2) + " Go" : nf(b / 1e6, b < 1e7 ? 1 : 0) + " Mo";
function recRender(r) {
  const card = $("#recCard"), s = r && r.status;
  card.hidden = !s;
  if (!s) return;
  const d = s.data || {}, known = "recording" in d, on = !!d.recording, txt = $("#recTxt");
  card.classList.toggle("on", on);
  const thr = nf(d.threshold, 0).replace("-", "−");
  // statut : en cours (un fichier s'écrit), en attente (démarrera au son, ou dès que l'émetteur en fournit),
  // en pause (arrêté pendant le son en automatique : reprise au son suivant un silence), arrêt
  const [cls, lab] = !known ? ["bmut", "—"] : on ? ["bbad", "En cours"] : d.forced || (d.auto && !d.hold) ? ["bok", "En attente"]
    : d.hold ? ["bwarn", "En pause"] : ["bmut", "Arrêt"];
  $("#recSt").className = "b " + cls;
  $("#recSt").hidden = !known;
  $("#recSt span").textContent = lab;
  let t, tip = s.text;
  if (!known) t = esc(s.text);                                 // état sans détail (programme flac absent…)
  else if (on) {
    t = `${"seconds" in d ? `<b>${hms(d.seconds)}</b>` : ""}${"bytes" in d ? sizeTxt(d.bytes) + " · " : ""}${esc(d.file || "")}`;   // nom à la fin : seul coupé si la place manque
    tip = (d.forced ? "Démarré à la main" : "Démarré sur le son") + " · " + (d.file || "");
  } else if (d.emitter === false) t = "Moteur audio arrêté";         // clés absentes : plugin 1.1 ou plus ancien
  else if (d.forced) t = "Démarre dès que le son arrive";
  else if (d.hold) t = "Reprise au son après un silence";
  else if (d.auto) t = typeof d.threshold === "number" ? `Seuil ${thr} dBFS` : "Démarre au son";
  else t = "";
  if (known && d.note) { t = (t ? t + " · " : "") + esc(d.note); tip = d.note; }
  else if (known && !on && !d.hold && typeof d.free_gb === "number") t += `${t ? " · " : ""}${nf(d.free_gb, 1)} Go libres${d.storage === "usb" ? " sur la clé USB" : ""}`;
  txt.innerHTML = t;
  txt.title = tip;
  txt.classList.toggle("warn", s.ok === false || (known && !!d.note));
  const go = $("#recGo"), stop = on || !!d.forced, has = a => (r.actions || []).includes(a);
  go.classList.toggle("stop", stop);
  $("span", go).textContent = stop ? "Arrêter" : "Enregistrer";
  go.title = stop ? (d.auto ? "Termine le fichier ; en automatique, reprise au prochain son après un silence" : "Termine le fichier")
    : "Enregistre tout de suite, même sans son, jusqu'à « Arrêter »";
  go.disabled = !known || !has(stop ? "stop" : "start");
  $("#recSplit").disabled = !known || !on || !has("split");
  const au = $("#recAuto");
  au.setAttribute("aria-checked", !!d.auto);
  au.disabled = !known;
  au.title = d.auto ? `Démarrage sur le son en marche${typeof d.threshold === "number" ? ` (seuil ${thr} dBFS)` : ""} : cliquer pour le suspendre` : "Démarrage sur le son suspendu : cliquer pour le reprendre";
  const web = $("#recWeb");
  web.hidden = !r.web_port;
  if (r.web_port) web.href = `${location.protocol}//${location.hostname}:${r.web_port}/`;
}
async function recPoll() {
  clearTimeout(recT);
  if (!recOn || document.hidden) return;
  try { const c = await api("/api/console"); recRender(c.recorder); ["echo", "peq", "eq10", "filter", "delay", "siren", "mixer"].forEach(k => presetRender(k, c[k])); chipRender(c.siren); synRender(c.synth); tbRender(c.bass33); t8Render(c.beat88); smpRender(c.sampler); mpkRender(c.midi); } catch (_) {}
  clearTimeout(recT);
  if (recOn && !document.hidden) recT = setTimeout(recPoll, $("#recCard").hidden ? 3000 : 1000);
}
async function recCmd(c, what) {
  try { await api("/api/plugins", {action: "command", id: "recorder", command: c}); }
  catch (err) { toast(what, err.message, "err"); }
  setTimeout(recPoll, 600);                               // le plugin traite la demande en moins d'une demi-seconde
}
$("#recGo").onclick = () => recCmd($("#recGo").classList.contains("stop") ? "stop" : "start", "Enregistreur");
$("#recSplit").onclick = () => recCmd("split", "Nouveau fichier");
$("#recAuto").onclick = () => recCmd($("#recAuto").getAttribute("aria-checked") === "true" ? "auto_off" : "auto_on", "Automatique");
window.recTabHook = on => { if (on !== recOn) { recOn = on; on ? recPoll() : clearTimeout(recT); } };
document.addEventListener("visibilitychange", () => { if (!document.hidden) recPoll(); });
recTabHook(TABS.find(b => b.classList.contains("on"))?.dataset.t === "console");

