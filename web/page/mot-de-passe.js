/* ---------- Mot de passe de la page : proposé au premier affichage, changé ou retiré dans l'onglet Système ---------- */
let AUTH = null, pwAsked = false;
const pwWait = v => { try { if (v) sessionStorage.setItem("pwLater", v); return sessionStorage.getItem("pwLater"); } catch (_) { return null; } };
const pwDlg = $("#pwDlg");
function pwRender(a) {
  if (!a) return;
  AUTH = a;
  const on = a.mode === "password", b = $("#zPwB");
  b.className = "b " + (on ? "bok" : "bwarn");
  b.textContent = on ? "Protégée" : a.mode === "none" ? "Ouverte" : "À choisir";
  $("#pwState").innerHTML = (on ? "La page, l'appli Companion et les pages des plugins demandent le mot de passe."
      : a.mode === "none" ? "Page ouverte à tout le réseau local, par votre choix : tout appareil du réseau peut la régler."
      : "Aucun choix fait : la page est ouverte à tout le réseau local.")
    + (a.legacy ? " <b>L'ancienne variable <code>AUDIOPITX_WEB_PASSWORD</code> est encore réglée dans le service : elle est lisible par tous sur le Pi. Retirez-la (<code>sudo systemctl edit audiopitx-web</code>) ; une mise à jour le fait aussi.</b>" : "");
  $("#pwChange").textContent = on ? "Changer le mot de passe" : "Choisir un mot de passe";
  $("#pwRemove").hidden = !on;
  if (a.mode === "unset" && !pwAsked && !pwWait() && !pwDlg.open && !$("#dlg").open) { pwAsked = true; pwAsk(true); }
}
function pwAsk(first) {
  const on = AUTH?.mode === "password";
  $("#pwDlgT").textContent = first ? "Protéger la page par un mot de passe ?" : on ? "Changer le mot de passe" : "Choisir un mot de passe";
  $("#pwRisk").hidden = on && !first;
  $("#pwOpen").hidden = !first;
  $("#pwLater").textContent = first ? "Plus tard" : "Annuler";
  $("#pwNew1").value = $("#pwNew2").value = "";
  $("#pwErr").textContent = "";
  pwDlg.showModal();
  $("#pwNew1").focus();
}
function pwLater() { if (AUTH?.mode === "unset") pwWait("1"); }   // reproposé au prochain onglet ouvert
pwDlg.addEventListener("cancel", pwLater);
$("#pwChange").onclick = () => pwAsk(false);
$("#pwLater").onclick = () => { pwLater(); pwDlg.close(); };
$("#pwOpen").onclick = async () => {
  try { pwRender(await api("/api/password", {action: "open"})); pwDlg.close(); toast("Page laissée ouverte", "Un mot de passe peut être choisi à tout moment dans l'onglet Système.", "ok"); }
  catch (e) { $("#pwErr").textContent = e.message; }
};
$("#pwSet").onclick = async () => {
  const a = $("#pwNew1").value, min = AUTH?.min || 8;
  if (a.length < min) { $("#pwErr").textContent = `${min} caractères au moins.`; return; }
  if (a !== $("#pwNew2").value) { $("#pwErr").textContent = "Les deux saisies ne sont pas identiques."; return; }
  $("#pwSet").disabled = true;
  try { await api("/api/password", {action: "set", password: a}); }
  catch (e) { $("#pwErr").textContent = e.message; $("#pwSet").disabled = false; return; }
  pwDlg.close();
  $("#pwSet").disabled = false;
  toast("Mot de passe enregistré", "La page se recharge : le navigateur va le demander.", "ok");
  setTimeout(() => location.reload(), 1800);
};
$("#pwRemove").onclick = async () => {
  if (!confirm("Retirer le mot de passe ? La page sera ouverte à tout appareil du réseau local.")) return;
  try { pwRender(await api("/api/password", {action: "open"})); toast("Mot de passe retiré", "Page ouverte à tout le réseau local.", "ok"); }
  catch (e) { toast("Retrait refusé", e.message, "err"); }
};

