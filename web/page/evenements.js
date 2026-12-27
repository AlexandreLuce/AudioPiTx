/* ---------- Boîte noire : redémarrages, coupures de courant, services relancés… (gardés par le Pi) ---------- */
const EV = {rev: null, list: [], all: false, busy: false}, EV_SHOWN = 6;
const EV_WHY = {watchdog: "il ne répondait plus", "exit-code": "il s'était arrêté sur une erreur", signal: "il avait été tué",
  "core-dump": "il avait planté", "oom-kill": "mémoire du Pi pleine", timeout: "démarrage ou arrêt trop long",
  "start-limit-hit": "trop de relances de suite"};
const evTime = t => new Date(t * 1000).toLocaleString(LOC, {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
function evText(e) {                                        // [couleur, phrase, précisions]
  const why = EV_WHY[e.why] || "";
  switch (e.kind) {
    case "boot": return ["ok", "Raspberry Pi démarré, après un arrêt normal"];
    case "cut": return ["bad", "Raspberry Pi démarré, après un arrêt sans prévenir", e.last
      ? `courant coupé ou système bloqué, après le ${evTime(e.last)}` : "courant coupé ou système bloqué"];
    case "service": return ["warn", e.n > 1 ? `${e.name} : relancé ${e.n} fois` : `${e.name} : relancé`,
      why, e.t2 ? `dernière fois le ${evTime(e.t2)}` : ""];
    case "failed": return ["bad", `${e.name} : arrêté, trop d'échecs de suite`, why];
    case "power": return ["bad", "Alimentation trop faible (sous-tension)", "bloc secteur ou câble à remplacer"];
    case "hot": return ["warn", "Raspberry Pi trop chaud : processeur ralenti"];
    case "release": return ["ok", `AudioPiTx ${e.new} installé`, `à la place de la version ${e.old}`];
  }
  return null;
}
function evRender() {
  const rows = EV.list.map(e => [e, evText(e)]).filter(r => r[1]);
  $("#evCard").hidden = !rows.length;
  $("#evList").innerHTML = (EV.all ? rows : rows.slice(0, EV_SHOWN)).map(([e, [state, text, ...more]]) =>
    `<li><i class="dot ${state}"></i><time>${esc(evTime(e.t))}</time><div><b>${esc(text)}</b>${more.filter(Boolean).map(m => `<small>${esc(m)}</small>`).join("")}</div></li>`).join("");
  $("#evMore").hidden = EV.all || rows.length <= EV_SHOWN;
}
$("#evMore").onclick = () => { EV.all = true; evRender(); };
async function evSync(info) {                               // relu seulement si le Pi a noté quelque chose
  if (!info || info.rev === EV.rev || EV.busy) return;
  EV.busy = true;
  try { EV.list = (await api("/api/events")).events || []; EV.rev = info.rev; evRender(); } catch { }
  EV.busy = false;
}

