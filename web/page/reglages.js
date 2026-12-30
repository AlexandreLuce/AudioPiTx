/* ---------- Flux VBAN : marche / arrêt de son service, sans toucher au moteur audio ---------- */
let vbBusy = false;
function setVbSwitch(on) {
  $("#vbEn").setAttribute("aria-checked", on);
  $("#vbEn span").textContent = on ? "Marche" : "Arrêt";
}
$("#vbEn").onclick = async () => {
  const on = $("#vbEn").getAttribute("aria-checked") !== "true";
  vbBusy = true;
  setVbSwitch(on);
  $("#vbEn").disabled = true;
  try {
    await api("/api/vban", {enabled: on ? 1 : 0});
    toast(on ? "Flux VBAN en marche" : "Flux VBAN arrêté", on ? "Envoi vers Music Assistant repris." : "Le moteur audio, l'écoute, Sendspin, DLNA, Snapcast, AirPlay et les plugins continuent.", "ok");
  } catch (err) { setVbSwitch(!on); toast("Commande refusée", err.message, "err"); }
  $("#vbEn").disabled = false;
  setTimeout(() => { vbBusy = false; poll(); }, 600);
};

/* ---------- Formulaires : suivi des modifications ---------- */
function fillForm(form, values) {
  for (const el of form.elements) if (el.name && values[el.name] !== undefined) el.value = values[el.name];
}
function markClean(form) {
  form.classList.remove("dirty");
  $("button[type=submit]", form).disabled = true;
}
for (const f of $$("#cfgSrc, #cfgVban, #ssForm, #dlForm, #scForm, #airForm"))
  f.addEventListener("input", () => { f.classList.add("dirty"); $("button[type=submit]", f).disabled = false; });

let pollT = 0, pageVer = null;
$("#offline").onclick = e => { if (e.target.closest("button")) location.reload(); };   // le navigateur demande le mot de passe
// Rechargement possible sans rien faire perdre : aucune saisie, fenêtre, écoute ni installation suivie en cours
const pageIdle = () => !LS && !dragging && !bkData && upWas !== "running" && !$("form.dirty") && !$("dialog[open]")
  && !document.activeElement?.matches("input:not([type=range]), select, textarea");
async function poll() {
  clearTimeout(pollT);
  const asked = noAuth;
  try {
    // journal du moteur : demandé seulement pour l'onglet Système (le relire coûte au Pi à chaque relevé)
    const t0 = performance.now(), st = await api("/api/status" + ($("#t-system").classList.contains("on") ? "" : "?log=0"));
    RTT = [...RTT.slice(-4), performance.now() - t0];                      // 5 dernières réponses
    noAuth = false;
    if (asked) connectLevel();
    render(st); $("#offline").hidden = true;
    // page mise à jour depuis un autre appareil : ce programme est l'ancien
    if (!pageVer) pageVer = st.version;
    else if (st.version !== pageVer && pageIdle()) location.reload();
  }
  catch (e) {
    const auth = e.message === AUTH_TXT;
    put($("#offline"), auth ? 'Cette page demande maintenant un mot de passe. <button class="btn sm" type="button">Saisir le mot de passe</button>'
      : "Page web injoignable : nouvelle tentative…");
    $("#offline").hidden = false; pill("#pVb", "bad", auth ? "Mot de passe demandé" : "Hors ligne");
  }
  clearTimeout(pollT);                                                  // un seul relevé programmé, même après deux appels croisés
  pollT = setTimeout(poll, document.hidden ? 6000 : 2000);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && $("#halt").hidden) poll(); });

/* ---------- Réglages : source audio et flux VBAN ---------- */
let CONF = {};
async function loadConfig() {
  try {
    CONF = await api("/api/config");
    for (const f of $$("#cfgSrc, #cfgVban")) if (!f.classList.contains("dirty")) fillForm(f, CONF);
  } catch (e) { toast("Configuration illisible", e.message, "err"); }
}
for (const f of $$("#cfgSrc, #cfgVban")) {
  f.onsubmit = async e => {
    e.preventDefault();
    const btn = $("button[type=submit]", f);
    btn.disabled = true;
    try {
      await api("/api/config", Object.fromEntries(new FormData(f)));
      markClean(f);
      toast(f.id === "cfgSrc" ? "Source audio appliquée" : "Flux VBAN appliqué",
            f.id === "cfgSrc" ? "Moteur audio redémarré : les flux reprennent seuls." : "Seul le flux VBAN a redémarré.", "ok");
      loadConfig();
    } catch (err) { toast("Réglage refusé", err.message, "err"); btn.disabled = false; }
    setTimeout(poll, 800);
  };
  f.addEventListener("reset", e => { e.preventDefault(); fillForm(f, CONF); markClean(f); });
}

/* ---------- Service ---------- */
const SVC_DONE = {start: "Moteur audio démarré", stop: "Moteur audio arrêté", restart: "Moteur audio redémarré"};
$$("[data-svc]").forEach(b => b.onclick = async () => {
  try { await api("/api/service", {action: b.dataset.svc}); toast(SVC_DONE[b.dataset.svc], "", "ok"); }
  catch (e) { toast("Commande refusée", e.message, "err"); }
  setTimeout(poll, 800);
});

/* ---------- Clé ou disque USB (ligne de la carte Raspberry Pi, recréée à chaque relevé) ---------- */
$("#sHost").addEventListener("click", async e => {
  const b = e.target.closest("[data-usb]");
  if (!b) return;
  const eject = b.dataset.usb === "eject", cell = b.closest("td");
  b.disabled = true;
  b.textContent = eject ? "Éjection…" : "Montage…";
  try {
    const u = await api("/api/storage", {action: b.dataset.usb});
    toast(eject ? "Clé USB éjectée" : "Clé USB montée", eject ? "Vous pouvez la retirer." : `« ${u.label || u.model || "sans nom"} »`, "ok");
  } catch (err) { toast(eject ? "Éjection impossible" : "Montage impossible", err.message, "err"); }
  cell.put = null;                                       // état peut-être inchangé (refus) : bouton remis au relevé suivant
  poll();
});

/* ---------- Extinction / redémarrage ---------- */
const dlg = $("#dlg");
function askPower(only) {
  $("#dlgT").textContent = only === "reboot" ? "Redémarrer le Raspberry Pi ?" : only === "poweroff" ? "Éteindre le Raspberry Pi ?" : "Éteindre ou redémarrer le Raspberry Pi ?";
  $("#dlgReboot").hidden = only === "poweroff";
  $("#dlgOff").hidden = only === "reboot";
  $("#dlgP2").hidden = only === "reboot";
  dlg.showModal();
  $("#dlgNo").focus();
}
$("#pwrBtn").onclick = () => askPower();
$$("[data-power]").forEach(b => b.onclick = () => askPower(b.dataset.power));
$("#dlgNo").onclick = () => dlg.close();
$("#dlgReboot").onclick = () => power("reboot");
$("#dlgOff").onclick = () => power("poweroff");

async function power(action) {
  dlg.close();
  try { await api("/api/power", {action}); }
  catch (e) { toast("Commande refusée", e.message, "err"); return; }
  clearTimeout(pollT);
  const halt = $("#halt"), reboot = action === "reboot";
  halt.hidden = false;
  halt.className = "wait";
  $("#haltT").textContent = reboot ? "Redémarrage du Raspberry Pi…" : "Arrêt du Raspberry Pi…";
  $("#haltP").textContent = reboot ? "La page se rechargera d'elle-même dès que le Pi aura redémarré (environ une minute)."
    : "Fermeture du système en cours : ne coupez pas encore l'alimentation.";
  let down = false;
  const t0 = Date.now();
  const check = async () => {
    let up = false;
    try { up = (await fetch("/api/eq", {cache: "no-store", signal: within(2500), window: null})).ok; } catch (_) {}
    if (!up && !down) {
      down = true;
      if (!reboot) {
        halt.className = "off";
        $("#haltT").textContent = "Raspberry Pi éteint";
        $("#haltP").textContent = "Attendez quelques secondes que la LED verte du Pi ne clignote plus, puis débranchez l'alimentation si besoin. Pour le rallumer, rebranchez-la : cette page se rechargera d'elle-même.";
      }
    }
    if (up && (down || Date.now() - t0 > 90000)) { location.reload(); return; }
    setTimeout(check, down && !reboot ? 5000 : 2000);
  };
  setTimeout(check, 2500);
}

