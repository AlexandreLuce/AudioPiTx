/* ---------- Écoute dans le navigateur ----------
   /api/listen renvoie les paquets VBAN bruts mis bout à bout ; ils sont décodés ici et joués par
   Web Audio, par blocs de 20 ms. Le contexte audio est à la fréquence du flux : les blocs s'enchaînent
   échantillon par échantillon, et le navigateur convertit le tout vers la carte son en une fois (à une autre
   fréquence, il convertirait chaque bloc à part, sans filtre : petits défauts 50 fois par seconde).
   Avance visée : 0,08 s, augmentée seulement après une coupure (réseau irrégulier, Wi-Fi) ; la dérive entre
   l'horloge du Pi et celle de l'ordinateur est rattrapée en jouant à peine plus vite ou plus lentement
   (0,2 %, inaudible, voir lsSlide), sans sauter de son. */
const VBAN_SR = [6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000, 256000, 512000,
  11025, 22050, 44100, 88200, 176400, 352800, 705600];
const LS_LAT = 0.08, LS_LAT_MAX = 0.6;
let LS = null;

function lsVol() { const v = +$("#lsVol").value; return v * v; }
$("#lsVol").value = stored("audiopitxVol") ?? 0.8;
$("#lsVol").oninput = () => { store("audiopitxVol", $("#lsVol").value); if (LS) LS.gain.gain.setTargetAtTime(lsVol(), LS.ctx.currentTime, 0.03); };
$("#lsBtn").onclick = () => LS ? lsStop() : lsStart();

function lsUi() {
  const on = !!LS;
  $("#lsBtn").classList.toggle("on", on);
  $("#lsBtn span").textContent = on ? "Arrêter l'écoute" : "Écouter";
  $("#lsVol").hidden = !on;
  $("#lsInfo").hidden = !on;
}
function lsInfo() {
  if (!LS) return;
  // le Pi envoie au moins un paquet par seconde : plus rien, connexion morte (courant coupé, Wi-Fi perdu)
  if (performance.now() - LS.seen > 8000) LS.ab.abort(new Error("le Raspberry Pi ne répond pas"));
  const ago = performance.now() - LS.lastAudio;
  $("#lsInfo").textContent = !LS.rate || ago > 1500 ? "Écoute : en attente du flux (moteur audio arrêté ou sans signal I2S ?)"
    : `Écoute : ${(LS.rate / 1000).toLocaleString(LOC)} kHz · ${LS.bits} bits · ${LS.ch === 1 ? "mono" : "stéréo"} · retard ≈ ${nf(Math.max(0, LS.next - LS.ctx.currentTime) + (LS.ctx.baseLatency || 0) + (LS.ctx.outputLatency || 0), 2)} s`
      + (LS.under ? ` · ${LS.under} coupure(s)` : "") + (LS.drop ? ` · ${LS.drop} bloc(s) sauté(s)` : "");
}

async function lsStart() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) { toast("Écoute impossible", "Ce navigateur ne gère pas Web Audio.", "err"); return; }
  const me = LS = {ctx: null, gain: null, ab: new AbortController(), seen: performance.now(), next: 0, slip: 0, rate: 0, ch: 0, bits: 0, L: null, R: null, n: 0, under: 0, drop: 0, lastAudio: 0, lat: LS_LAT,
                   timer: setInterval(lsInfo, 500)};
  lsCtx(me, FS);
  lsUi(); lsInfo();
  // coupée en cours de route (Wi-Fi, page ou Pi redémarrés) : reprise toute seule, jusqu'à l'arrêt demandé
  let heard = false, told = false;
  while (LS === me) {
    try {
      const r = await fetch("/api/listen", {signal: me.ab.signal, cache: "no-store", window: null});
      if (r.status === 401) { heard = false; throw new Error(AUTH_TXT); }
      if (!r.ok || !r.body) throw new Error("HTTP " + r.status);
      const rd = r.body.getReader();
      let acc = new Uint8Array(0);
      for (;;) {
        const {value, done} = await rd.read();
        if (done) throw new Error("flux terminé par le Pi");
        heard = true; told = false; me.seen = performance.now();
        const t = new Uint8Array(acc.length + value.length);
        t.set(acc); t.set(value, acc.length);
        acc = t.subarray(lsParse(me, t));
      }
    } catch (e) {
      if (LS !== me) return;                               // arrêtée par l'utilisateur
      if (!heard) { toast("Écoute interrompue", e.message, "err"); break; }
      if (!told) toast("Écoute interrompue", "Elle reprend seule dès que le Pi répond.", "err");
      told = true;
    }
    await new Promise(r => setTimeout(r, 2000));
    Object.assign(me, {ab: new AbortController(), seen: performance.now(), n: 0, next: 0, slip: 0});
  }
  if (LS === me) lsStop();
}
// (Re)crée la sortie audio, à la fréquence du flux si le navigateur l'accepte
function lsCtx(me, rate) {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (me.ctx) me.ctx.close().catch(() => {});
  try { me.ctx = new AC({latencyHint: "interactive", sampleRate: rate}); } catch { me.ctx = new AC({latencyHint: "interactive"}); }
  me.asked = rate;
  me.gain = me.ctx.createGain();
  me.gain.gain.value = lsVol();
  me.gain.connect(me.ctx.destination);
  me.ctx.resume();
}
function lsStop() {
  if (!LS) return;
  const me = LS;
  LS = null;
  clearInterval(me.timer);
  me.ab.abort();
  me.ctx.close().catch(() => {});
  lsUi();
}
// Découpe le tampon en paquets VBAN ; renvoie le nombre d'octets consommés
function lsParse(me, a) {
  let o = 0;
  while (a.length - o >= 28) {
    if (a[o] !== 0x56 || a[o + 1] !== 0x42 || a[o + 2] !== 0x41 || a[o + 3] !== 0x4E) { o++; continue; }   // resynchronisation
    const sr = a[o + 4], ns = a[o + 5] + 1, nc = a[o + 6] + 1, f = a[o + 7] & 7, bps = f === 1 ? 2 : f === 2 ? 3 : 0;
    if ((sr & 0xE0) || !bps) { o += 28; continue; }                    // paquet de service (maintien de connexion)
    const len = 28 + ns * nc * bps;
    if (a.length - o < len) break;
    lsAudio(me, a, o + 28, ns, nc, bps, VBAN_SR[sr & 0x1F]);
    o += len;
  }
  return o;
}
function lsAudio(me, a, o, ns, nc, bps, rate) {
  if (rate !== me.rate || nc !== me.ch || bps * 8 !== me.bits) {        // nouveau format : on repart de zéro
    if (rate !== me.asked) lsCtx(me, rate);
    Object.assign(me, {rate, ch: nc, bits: bps * 8, n: 0, next: 0, slip: 0});
    me.L = new Float32Array(Math.round(rate / 50)); me.R = new Float32Array(me.L.length);
  }
  me.lastAudio = performance.now();
  const L = me.L, R = me.R, step = nc * bps;
  for (let i = 0; i < ns; i++, o += step) {
    let l, r;
    if (bps === 3) {
      l = (a[o] | a[o + 1] << 8 | a[o + 2] << 16) << 8 >> 8;
      r = nc > 1 ? (a[o + 3] | a[o + 4] << 8 | a[o + 5] << 16) << 8 >> 8 : l;
      l /= 8388608; r /= 8388608;
    } else {
      l = (a[o] | a[o + 1] << 8) << 16 >> 16;
      r = nc > 1 ? (a[o + 2] | a[o + 3] << 8) << 16 >> 16 : l;
      l /= 32768; r /= 32768;
    }
    L[me.n] = l; R[me.n] = r;
    if (++me.n === L.length) { lsPlay(me); me.n = 0; }
  }
}
// Bloc raccourci (k > 0) ou allongé (k < 0) de k trames : la lecture y glisse peu à peu de k trames (interpolation de
// Lagrange sur 6 trames), sans marche ni au début ni à la fin ; le bloc suivant reprend ses échantillons tels quels
function lsSlide(x, k) {
  const n = x.length, a = 4, w = n - 8, m = w - k, out = new Float32Array(n - k);
  out.set(x.subarray(0, a));
  out.set(x.subarray(a + w), a + m);
  for (let i = 0; i < m; i++) {
    const u = (i + 1) / (m + 1), p = a + i + k * u * u * (3 - 2 * u), j = Math.floor(p), t = p - j;
    const t1 = t + 2, t2 = t + 1, t3 = t - 1, t4 = t - 2, t5 = t - 3;
    out[a + i] = -x[j - 2] * t2 * t * t3 * t4 * t5 / 120 + x[j - 1] * t1 * t * t3 * t4 * t5 / 24 - x[j] * t1 * t2 * t3 * t4 * t5 / 12
      + x[j + 1] * t1 * t2 * t * t4 * t5 / 12 - x[j + 2] * t1 * t2 * t * t3 * t5 / 24 + x[j + 3] * t1 * t2 * t * t3 * t4 / 120;
  }
  return out;
}
function lsPlay(me) {
  const ctx = me.ctx, now = ctx.currentTime;
  if (me.next < now + 0.005) {                    // démarrage ou réseau en retard : on reconstitue l'avance
    if (me.next) { me.under++; me.lat = Math.min(LS_LAT_MAX, me.lat + 0.05); }
    me.next = Math.ceil((now + me.lat) * ctx.sampleRate) / ctx.sampleRate;      // départ sur un échantillon juste
    me.slip = 0;
  } else if (me.next > now + me.lat + 0.4) {      // gros à-coup (onglet en veille…) : un bloc sauté
    me.drop++;
    return;
  }
  // dérive des horloges : corrigée au-delà de 30 ms d'écart, jusqu'à revenir à moins de 5 ms
  const dev = me.next - now - me.lat;
  if (Math.abs(dev) > 0.03) me.slip = Math.sign(dev);
  else if (dev * me.slip < 0.005) me.slip = 0;
  let {L, R} = me;
  if (me.slip) {
    const k = me.slip * Math.max(1, Math.round(L.length * 0.002));
    L = lsSlide(L, k); R = lsSlide(R, k);
  }
  const buf = ctx.createBuffer(2, L.length, me.rate);
  buf.getChannelData(0).set(L);
  buf.getChannelData(1).set(R);
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.connect(me.gain);
  src.start(me.next);
  me.next = Math.round((me.next + buf.duration) * ctx.sampleRate) / ctx.sampleRate;
}
