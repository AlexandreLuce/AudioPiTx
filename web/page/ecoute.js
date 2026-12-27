/* ---------- Écoute dans le navigateur ----------
   /api/listen renvoie les paquets VBAN bruts mis bout à bout ; ils sont décodés ici et joués par
   Web Audio, par blocs de 20 ms. Avance visée : 0,08 s, augmentée seulement après une coupure (réseau
   irrégulier, Wi-Fi) ; la dérive entre l'horloge du Pi et celle de l'ordinateur est rattrapée en
   jouant à peine plus vite ou plus lentement (±0,2 %, inaudible), sans sauter de son. */
const VBAN_SR = [6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000, 256000, 512000,
  11025, 22050, 44100, 88200, 176400, 352800, 705600];
const LS_LAT = 0.08, LS_LAT_MAX = 0.6;
let LS = null;

function lsVol() { const v = +$("#lsVol").value; return v * v; }
$("#lsVol").value = localStorage.getItem("audiopitxVol") ?? 0.8;
$("#lsVol").oninput = () => { localStorage.setItem("audiopitxVol", $("#lsVol").value); if (LS) LS.gain.gain.setTargetAtTime(lsVol(), LS.ctx.currentTime, 0.03); };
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
  const ago = performance.now() - LS.lastAudio;
  $("#lsInfo").textContent = !LS.rate || ago > 1500 ? "Écoute : en attente du flux (moteur audio arrêté ou sans signal I2S ?)"
    : `Écoute : ${(LS.rate / 1000).toLocaleString(LOC)} kHz · ${LS.bits} bits · ${LS.ch === 1 ? "mono" : "stéréo"} · retard ≈ ${nf(Math.max(0, LS.next - LS.ctx.currentTime) + (LS.ctx.baseLatency || 0) + (LS.ctx.outputLatency || 0), 2)} s`
      + (LS.under ? ` · ${LS.under} coupure(s)` : "") + (LS.drop ? ` · ${LS.drop} bloc(s) sauté(s)` : "");
}

async function lsStart() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) { toast("Écoute impossible", "Ce navigateur ne gère pas Web Audio.", "err"); return; }
  const ctx = new AC({latencyHint: "interactive"});
  const gain = ctx.createGain();
  gain.gain.value = lsVol();
  gain.connect(ctx.destination);
  const ab = new AbortController();
  const me = LS = {ctx, gain, ab, next: 0, rate: 0, ch: 0, bits: 0, L: null, R: null, n: 0, under: 0, drop: 0, lastAudio: 0, lat: LS_LAT,
                   timer: setInterval(lsInfo, 500)};
  lsUi(); lsInfo();
  ctx.resume();
  try {
    const r = await fetch("/api/listen", {signal: ab.signal, cache: "no-store"});
    if (!r.ok || !r.body) throw new Error("HTTP " + r.status);
    const rd = r.body.getReader();
    let acc = new Uint8Array(0);
    for (;;) {
      const {value, done} = await rd.read();
      if (done) throw new Error("flux terminé par le Pi");
      const t = new Uint8Array(acc.length + value.length);
      t.set(acc); t.set(value, acc.length);
      acc = t.subarray(lsParse(me, t));
    }
  } catch (e) {
    if (LS === me && e.name !== "AbortError") toast("Écoute interrompue", e.message, "err");
  }
  if (LS === me) lsStop();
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
    Object.assign(me, {rate, ch: nc, bits: bps * 8, n: 0, next: 0});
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
function lsPlay(me) {
  const ctx = me.ctx, now = ctx.currentTime;
  if (me.next < now + 0.005) {                    // démarrage ou réseau en retard : on reconstitue l'avance
    if (me.next) { me.under++; me.lat = Math.min(LS_LAT_MAX, me.lat + 0.05); }
    me.next = now + me.lat;
  } else if (me.next > now + me.lat + 0.4) {      // gros à-coup (onglet en veille…) : un bloc sauté
    me.drop++;
    return;
  }
  const ahead = me.next - now;                    // dérive des horloges : vitesse corrigée en douceur
  const speed = ahead > me.lat + 0.03 ? 1.002 : ahead < me.lat - 0.03 ? 0.998 : 1;
  const buf = ctx.createBuffer(2, me.L.length, me.rate);
  buf.getChannelData(0).set(me.L);
  buf.getChannelData(1).set(me.R);
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.playbackRate.value = speed;
  src.connect(me.gain);
  src.start(me.next);
  me.next += buf.duration / speed;
}

