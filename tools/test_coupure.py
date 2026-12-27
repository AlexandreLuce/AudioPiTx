#!/usr/bin/env python3
"""Coupure de courant ou clé arrachée pendant un enregistrement, sur un vrai système de fichiers.

Un disque virtuel (fichier monté par « loop ») en FAT32, exFAT puis ext4 ; le vrai plugin Enregistreur y écrit le son
d'un faux moteur audio. En plein enregistrement, le disque est copié tel quel : la copie contient ce que le support
avait vraiment reçu à cet instant, rien de ce que Linux gardait encore en mémoire. Montée à son tour, elle doit
contenir le fichier, lisible, au bit près, à quelques secondes de la fin.
Contre-essai : le même enregistreur sans écriture forcée doit perdre le fichier (sinon l'essai ne prouve rien).

Usage : sudo python3 tools/test_coupure.py     (Linux, root ; flac, dosfstools, exfatprogs)"""
import os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.argv[1:] = []                                              # test_services lit les arguments
sys.path.insert(0, HERE)
import test_services as ts  # noqa: E402

RATE, RUN_S = 48000, 17
LATE = 8                    # s perdues au plus : 5 s entre deux écritures, tampons de flac, machine chargée
MAIN = os.path.join(ts.ROOT, "plugins", "recorder", "main.py")
NO_SYNC = f"import os, runpy; os.fsync = lambda fd: None; runpy.run_path({MAIN!r}, run_name='__main__')"
FS = {"vfat": ["mkfs.vfat", "-F", "32"], "exfat": ["mkfs.exfat"], "ext4": ["mkfs.ext4", "-q", "-F"]}


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def trial(T, eng, fs, fmt, sync):
    name = f"{fs} {fmt}{'' if sync else ', sans écriture forcée'}"
    d = os.path.join(T, name.replace(" ", "-").replace(",", ""))
    img, copy, mnt, mnt2, run = (os.path.join(d, x) for x in ("disque", "copie", "m", "m2", "run"))
    for x in (mnt, mnt2, run):
        os.makedirs(x)
    with open(img, "wb") as f:
        f.truncate(300 << 20)
    r = sh(*FS[fs], img)
    r = r if r.returncode else sh("mount", "-o", "loop", img, mnt)
    if r.returncode:
        ts.SKIPPED.append(f"{fs} ({r.stderr.strip()[-150:]})")
        return
    env = dict(os.environ, STATE_DIRECTORY=mnt, RUNTIME_DIRECTORY=run, AUDIOPITX_PLUGIN_ID="recorder", MODE="manual",
               FORMAT=fmt, MIN_FREE_MB="10", WEB_PORT=str(ts.test_api.free_port()), AUDIOPITX_SHM=eng.shm,
               AUDIOPITX_BUS=eng.path, PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1",
               PYTHONPATH=os.pathsep.join(os.path.join(ts.ROOT, x) for x in ("plugins/sdk", "engine")))
    p = ts.Proc("recorder", [sys.executable] + ([MAIN] if sync else ["-c", NO_SYNC]), env, d)
    try:
        ts.wait_for(lambda: os.path.exists(os.path.join(run, "status.json")), 20)
        with open(os.path.join(run, "cmd.t"), "w") as f:
            f.write("start")
        os.replace(os.path.join(run, "cmd.t"), os.path.join(run, "cmd"))
        rec = os.path.join(mnt, "enregistrements")
        ts.wait_for(lambda: os.path.isdir(rec) and os.listdir(rec), 10)
        time.sleep(RUN_S)
        shutil.copyfile(img, copy)                             # le courant tombe ici
        sound = (time.monotonic() - eng.t0)
    finally:
        p.end()
        sh("umount", mnt)
    r = sh("mount", "-o", "loop", copy, mnt2)
    if not ts.check(f"{name} : le disque se monte après la coupure", r.returncode == 0, r.stderr):
        return
    try:
        rec = os.path.join(mnt2, "enregistrements")
        files = [os.path.join(rec, x) for x in (os.listdir(rec) if os.path.isdir(rec) else [])]
        pcm = b""
        if files:
            with open(files[0], "rb") as f:
                data = f.read()
            if fmt == "wav":
                size = int.from_bytes(data[40:44], "little")   # ce qu'annonce l'en-tête : tout doit y être
                pcm = data[44:44 + size]
                if sync:
                    ts.check(f"{name} : en-tête juste", len(pcm) == size and data[:4] == b"RIFF", f"{size} {len(data)}")
            else:                                              # fichier coupé : flac rend tout ce qui est entier
                pcm = subprocess.run(["flac", "-d", "-s", "-c", "-F", "--force-raw-format", "--endian=little", "--sign=signed",
                                      files[0]], capture_output=True).stdout
        got = len(pcm) / (RATE * 6)
        print(f"{name:<34} {got:5.1f} s gardées sur {RUN_S} s", flush=True)
        if sync:
            ts.check(f"{name} : au plus {LATE} s perdues", got >= RUN_S - LATE, f"{got:.1f} s ; {files} ; {sound:.0f}")
            if pcm:
                ts.check(f"{name} : son gardé au bit près", ts.find_pcm24(pcm)[1])
        else:
            ts.check(f"{name} : l'essai voit bien la perte", got < RUN_S - LATE, f"{got:.1f} s")
    finally:
        sh("umount", mnt2)


def main():
    if sys.platform != "linux" or os.geteuid() != 0:
        print("Essai de coupure : Linux et root nécessaires (disques virtuels)")
        return 1
    T = tempfile.mkdtemp(prefix="apx-coupure-")
    try:
        os.makedirs(os.path.join(T, "bus"))
        eng = ts.Engine(os.path.join(T, "bus"), os.path.join(T, "bus"))
        eng.shm = os.path.join(T, "bus")
        eng.start(RATE)
        for fs in FS:
            for fmt in ("wav", "flac"):
                trial(T, eng, fs, fmt, True)
        trial(T, eng, "vfat", "wav", False)
        trial(T, eng, "ext4", "flac", False)
        eng.stop()
    finally:
        shutil.rmtree(T, ignore_errors=True)
    for x in ts.SKIPPED:
        print("Sauté : " + x)
    print(f"{len(ts.FAILS)} échec(s)" if ts.FAILS else "Coupure pendant un enregistrement : OK")
    return 1 if ts.FAILS or len(ts.SKIPPED) > 2 else 0


if __name__ == "__main__":
    sys.exit(main())
