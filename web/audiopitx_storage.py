"""Clé ou disque USB pour les plugins (Enregistreur) : montage automatique, place libre, éjection.

Tourne dans la page web (root), sans paquet supplémentaire (mount, umount, blkid). Un seul support à la fois :
- monté dans /media/audiopitx/usb ; le dossier /media/audiopitx appartient à root et au groupe audiopitx-usb
  (0750) : seuls root et les plugins qui déclarent "storage": ["usb"] dans plugin.json (ajoutés à ce groupe,
  avec ce seul dossier en écriture) y entrent ;
- FAT32 et exFAT : fichiers donnés au groupe par les options de montage ; ext4 : dossier AudioPiTx du support
  au groupe, avec le bit setgid (ce qui y est créé garde le groupe) ;
- jamais exécutable (noexec, nosuid, nodev), sans date de lecture (noatime) ;
- un disque dont une partition est montée ailleurs (Pi démarré sur USB, montage à la main) n'est pas touché ;
- mount et umount lancés par systemd (systemd-run), pas par la page : les protections de son service (ProtectHome…)
  lui donnent sa propre vue des montages, d'où rien ne ressort. Montée par elle, la clé serait invisible des plugins.

État publié dans /run/audiopitx/usb.json (mémoire vive), relu par les plugins. Éjection : état « ejecting »
publié, les plugins ferment leurs fichiers, démontage retenté pendant 15 s ; le support reste ensuite à l'écart
jusqu'à ce qu'on le retire (ou « Monter de nouveau »).
"""
import grp, json, os, re, subprocess, threading, time

PARENT = os.environ.get("AUDIOPITX_USB_PARENT", "/media/audiopitx")
MOUNT = os.path.join(PARENT, "usb")
FOLDER = "AudioPiTx"                        # dossier des plugins sur le support
GROUP = "audiopitx-usb"
STATE_FILE = os.path.join(os.environ.get("AUDIOPITX_RUN", "/run/audiopitx"), "usb.json")
FS = {"vfat": "FAT32", "exfat": "exFAT", "ext4": "ext4", "ext3": "ext3", "ext2": "ext2"}
FS_NAMES = {"ntfs": "NTFS", "ntfs3": "NTFS", "hfsplus": "HFS+", "apfs": "APFS", "btrfs": "Btrfs", "xfs": "XFS",
            "f2fs": "F2FS", "iso9660": "CD/DVD", "udf": "UDF", "crypto_LUKS": "chiffré (LUKS)", "swap": "swap"}
EJECT_WAIT = 15                             # s : temps laissé aux plugins pour fermer leurs fichiers

LOCK = threading.Lock()
SCANNING = threading.RLock()                # un seul passage à la fois : surveillance, « Monter de nouveau »
ST = {"state": "none"}                      # état publié (voir info())
_SEEN = {}                                  # clé du support (nom, taille, n° de série) -> instant où il est apparu
_SET_ASIDE = set()                          # clés éjectées ou en échec : pas de nouvel essai tant qu'elles restent


def run(*cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def host(*cmd, timeout=30):
    """Commande lancée par systemd dans l'espace de montage du système (voir en tête) : même résultat que run()."""
    return run("systemd-run", "--wait", "--pipe", "--collect", "--quiet", "-p", f"RuntimeMaxSec={timeout}", "--", *cmd,
               timeout=timeout + 15)


def read(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return default


def gid():
    """Groupe des plugins qui écrivent sur le support (créé au besoin : page web mise à jour sans install.sh)."""
    try:
        return grp.getgrnam(GROUP).gr_gid
    except KeyError:
        run("groupadd", "--system", GROUP)
    try:
        return grp.getgrnam(GROUP).gr_gid
    except KeyError:
        raise RuntimeError(f"groupe {GROUP} absent et impossible à créer : relancer sudo ./install.sh") from None


def prepare_dirs(g):
    os.makedirs(MOUNT, exist_ok=True)
    os.chown(PARENT, 0, g)
    os.chmod(PARENT, 0o750)


def mounts():
    """(périphérique, point de montage) de /proc/mounts (espaces codés \\040)."""
    out = []
    for line in read("/proc/mounts").splitlines():
        f = line.split()
        if len(f) >= 3:
            out.append((f[0], f[1].replace("\\040", " "), f[2]))
    return out


def usb_disks():
    """Disques USB présents (sda, sdb…) : lecteur de cartes vide écarté (taille nulle)."""
    try:
        names = sorted(os.listdir("/sys/block"))
    except OSError:
        return []
    return [n for n in names if re.match(r"^sd[a-z]{1,2}$", n) and "/usb" in os.path.realpath(f"/sys/block/{n}")
            and read(f"/sys/block/{n}/size", "0") not in ("", "0")]


def disk_key(disk):
    """Identité du support : nom, taille et n° de série USB (pris dans le premier parent qui en a un)."""
    p, serial = os.path.realpath(f"/sys/block/{disk}"), ""
    while p.startswith("/sys/devices/") and not serial:
        p = os.path.dirname(p)
        if os.path.exists(os.path.join(p, "idVendor")):
            serial = read(os.path.join(p, "serial")) or read(os.path.join(p, "idVendor")) + ":" \
                + read(os.path.join(p, "idProduct"))
    return (disk, read(f"/sys/block/{disk}/size"), serial)


def model(disk):
    v = " ".join(read(f"/sys/block/{disk}/device/{k}") for k in ("vendor", "model")).split()
    return " ".join(v)


def partitions(disk):
    try:
        parts = sorted((p for p in os.listdir(f"/sys/block/{disk}") if p.startswith(disk)
                        and os.path.exists(f"/sys/block/{disk}/{p}/partition")),
                       key=lambda p: int(re.sub(r"\D", "", p[len(disk):]) or 0))
    except OSError:
        parts = []
    return parts or [disk]                  # pas de table de partitions (« superfloppy ») : disque entier


def probe(dev):
    code, out = run("blkid", "-p", "-o", "export", f"/dev/{dev}", timeout=15)
    kv = dict(l.split("=", 1) for l in out.splitlines() if "=" in l) if code == 0 else {}
    return kv


def choose(disk):
    """Partition à monter : la première de système de fichiers pris en charge ; sinon (None, raison)."""
    others = []
    for p in partitions(disk):
        kv = probe(p)
        t = kv.get("TYPE", "")
        if t in FS:
            return {"device": p, "fs": t, "label": kv.get("LABEL", ""), "uuid": kv.get("UUID", "")}, None
        if t:
            others.append(FS_NAMES.get(t, t))
    if others:
        return None, (f"format non pris en charge ({', '.join(dict.fromkeys(others))}) : "
                      "formatez-la en exFAT, FAT32 ou ext4")
    return None, "aucune partition lisible (support vierge ou non formaté)"


def free_space():
    try:
        s = os.statvfs(MOUNT)
        return s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize
    except OSError:
        return None, None


def publish(only_if=None, **kw):
    """Nouvel état, écrit dans /run/audiopitx/usb.json (lisible par tous : les plugins y lisent l'état). only_if :
    seulement si l'état est encore celui-ci (la surveillance et une éjection peuvent se croiser) ; False sinon."""
    with LOCK:
        if only_if and ST.get("state") != only_if:
            return False
        ST.clear()
        ST.update(kw, t=time.time(), path=MOUNT if kw.get("state") in ("mounted", "ejecting") else None,
                  dir=os.path.join(MOUNT, FOLDER) if kw.get("state") == "mounted" else None)
        txt = json.dumps(ST, ensure_ascii=False)
        try:                                          # sous LOCK : fichiers écrits dans l'ordre des états
            os.makedirs(os.path.dirname(STATE_FILE), mode=0o755, exist_ok=True)
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(txt)
            os.chmod(tmp, 0o644)
            os.replace(tmp, STATE_FILE)
        except OSError as e:
            print("Clé USB : état non publié :", e, flush=True)
    return True


def info():
    """État pour la page web : state (none, mounted, ejecting, ejected, removed, unsupported, error, busy),
    device, fs, label, model, total, free (octets), msg."""
    with LOCK:
        d = dict(ST)
    if d.get("state") == "mounted":
        d["total"], d["free"] = free_space()
    d["fs_name"] = FS.get(d.get("fs"), d.get("fs"))
    return d


def mounted_dev():
    for dev, mp, _ in mounts():
        if mp == MOUNT:
            return dev
    return None


def do_mount(c, g):
    dev = f"/dev/{c['device']}"
    opts = "nodev,nosuid,noexec,noatime"
    if c["fs"] in ("vfat", "exfat"):
        opts += f",uid=0,gid={g},fmask=0117,dmask=0007"
        if c["fs"] == "vfat":
            opts += ",utf8,shortname=mixed,flush"      # flush : données écrites sur la clé sans tarder
    code, out = host("mount", "-t", c["fs"], "-o", opts, dev, MOUNT, timeout=60)
    if code:
        if c["fs"] in ("ext4", "ext3", "ext2") and re.search(r"wrong fs type|bad superblock|needs journal", out):
            run("e2fsck", "-p", dev, timeout=600)       # journal à rejouer, ou retirée sans éjecter : réparation
            code, out = host("mount", "-t", c["fs"], "-o", opts, dev, MOUNT, timeout=60)
        if code:
            return out.splitlines()[-1] if out else f"erreur {code}"
    d = os.path.join(MOUNT, FOLDER)
    try:
        try:
            os.mkdir(d)
        except FileExistsError:
            pass
        # O_NOFOLLOW : sur une clé ext4, ce nom peut être un lien vers un dossier du système (/etc), dont root
        # changerait alors le groupe et les droits
        fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if c["fs"] not in ("vfat", "exfat"):
                os.fchown(fd, 0, g)
                os.fchmod(fd, 0o2770)
        finally:
            os.close(fd)
    except OSError as e:
        host("umount", MOUNT)
        return f"dossier {FOLDER} impossible à créer ({e.strerror}) : support en lecture seule ?"
    return None


def scan(g):
    """Un passage de la surveillance (chaque seconde)."""
    with SCANNING:
        _scan(g)


def _scan(g):
    with LOCK:
        cur = dict(ST)
    if cur.get("state") == "ejecting":
        return
    disks = usb_disks()
    keys = {d: disk_key(d) for d in disks}
    _SET_ASIDE.intersection_update(keys.values())   # support retiré : de nouveau monté s'il revient
    if cur.get("state") == "mounted":
        disk = cur.get("disk")
        if disk in keys and keys[disk] == cur.get("key") and mounted_dev():
            if time.time() - cur.get("t", 0) > 10:   # place libre rafraîchie pour les plugins
                total, free = free_space()
                publish(only_if="mounted", **dict(cur, total=total, free=free))
            return
        if info().get("state") != "mounted":          # éjection demandée entre-temps : c'est elle qui démonte
            return
        host("umount", "-l", MOUNT)                   # retirée sans éjecter : montage abandonné
        print(f"Clé USB {cur.get('label') or cur.get('device')} retirée sans être éjectée", flush=True)
        publish(state="removed", label=cur.get("label"), fs=cur.get("fs"), model=cur.get("model"),
                msg="retirée sans être éjectée : le dernier fichier écrit peut être incomplet")
        return
    now = time.monotonic()
    for k in list(_SEEN):
        if k not in keys.values():
            del _SEEN[k]
    for disk in disks:
        k = keys[disk]
        if k in _SET_ASIDE:
            if cur.get("key") == k:
                return                                # éjectée ou en échec : l'état affiché reste
            continue
        if now - _SEEN.setdefault(k, now) < 2:        # tout juste branchée : partitions pas encore toutes là
            continue
        mine = mounted_dev()
        if mine:                                      # montage resté d'une page web précédente
            host("umount", "-l", MOUNT)
        busy = [mp for dv, mp, _ in mounts() if re.match(rf"^/dev/{disk}\d*$", dv)]
        if busy:
            _SET_ASIDE.add(k)
            publish(state="busy", disk=disk, key=k, model=model(disk),
                    msg=f"déjà utilisée par le système ({busy[0]}) : laissée telle quelle")
            return
        c, why = choose(disk)
        if not c:
            _SET_ASIDE.add(k)
            publish(state="unsupported", disk=disk, key=k, model=model(disk), msg=why)
            return
        err = do_mount(c, g)
        if err:
            _SET_ASIDE.add(k)
            print(f"Clé USB {c['device']} : montage impossible : {err}", flush=True)
            publish(state="error", disk=disk, key=k, model=model(disk), fs=c["fs"], label=c["label"],
                    msg=f"montage impossible : {err}")
            return
        total, free = free_space()
        print(f"Clé USB {c['label'] or c['device']} ({FS[c['fs']]}) montée dans {MOUNT}", flush=True)
        publish(state="mounted", disk=disk, key=k, model=model(disk), total=total, free=free, msg="", **c)
        return
    if cur.get("state") not in ("none", "removed") or (cur.get("state") == "removed"
                                                        and time.time() - cur.get("t", 0) > 600):
        publish(state="none")


def adopt(g):
    """Au démarrage de la page web : support déjà monté (page redémarrée) repris tel quel."""
    dev = mounted_dev()
    if not dev:
        publish(state="none")
        return
    part = os.path.basename(os.path.realpath(dev))
    disk = re.sub(r"\d+$", "", part)
    if disk not in usb_disks():
        host("umount", "-l", MOUNT)
        publish(state="none")
        return
    kv = probe(part)
    total, free = free_space()
    publish(state="mounted", disk=disk, key=disk_key(disk), model=model(disk), total=total, free=free, msg="",
            device=part, fs=kv.get("TYPE", ""), label=kv.get("LABEL", ""), uuid=kv.get("UUID", ""))


def eject():
    """Démonte le support, après avoir laissé aux plugins le temps de fermer leurs fichiers."""
    with LOCK:
        cur = dict(ST)
    if cur.get("state") != "mounted" or not publish(
            only_if="mounted", **dict(cur, state="ejecting", msg="fermeture des fichiers en cours…")):
        raise ValueError("aucune clé USB montée")
    end, out = time.monotonic() + EJECT_WAIT, ""
    time.sleep(0.6)                                   # les plugins relisent l'état 4 fois par seconde
    while True:
        code, out = host("umount", MOUNT, timeout=60)  # écrit ce qui reste en mémoire, puis démonte
        if code == 0 or not mounted_dev():
            break
        if time.monotonic() > end:
            publish(**dict(cur, state="mounted", t=time.time(),
                           msg="éjection impossible : un plugin l'utilise encore, réessayez"))
            raise RuntimeError("clé USB encore utilisée (" + (out.splitlines()[-1] if out else "occupée") + ")")
        time.sleep(0.5)
    _SET_ASIDE.add(cur.get("key"))
    print(f"Clé USB {cur.get('label') or cur.get('device')} éjectée", flush=True)
    publish(state="ejected", disk=cur.get("disk"), key=cur.get("key"), label=cur.get("label"), fs=cur.get("fs"),
            model=cur.get("model"), device=cur.get("device"), msg="vous pouvez la retirer")


def remount():
    """Support éjecté (ou en échec) mais encore branché : nouvel essai de montage."""
    with LOCK:
        cur = dict(ST)
    if cur.get("state") not in ("ejected", "error"):
        raise ValueError("rien à monter")
    g = gid()                               # avant de changer l'état : un échec le laisse tel quel
    with SCANNING:                          # la surveillance (chaque seconde) monterait la clé en même temps
        _SET_ASIDE.discard(cur.get("key"))
        _SEEN[cur.get("key")] = time.monotonic() - 9   # branchée depuis longtemps, même si la page vient de redémarrer
        publish(state="none")
        _scan(g)
        st = info()
    if st.get("state") != "mounted":
        raise ValueError(st.get("msg") or "montage impossible")


def watch():
    """Surveillance des supports USB, chaque seconde (fil de la page web)."""
    try:
        g = gid()
        prepare_dirs(g)
        adopt(g)
    except Exception as e:
        print("Clé USB : surveillance impossible :", e, flush=True)
        publish(state="error", msg=f"surveillance impossible : {e}")
        return
    while True:
        try:
            scan(g)
        except Exception as e:                        # la page web ne doit pas s'arrêter pour une clé
            print("Clé USB :", e, flush=True)
        time.sleep(1)


def start():
    threading.Thread(target=watch, daemon=True).start()
