#!/bin/sh
# Contrôles automatiques d'AudioPiTx (non-régression), les mêmes sur GitHub Actions et sur un Pi :
#   sh tools/verifier.sh [c] [python] [api] [plugins] [shell] [release]      (rien : tout)
# c       : moteur audio et flux VBAN compilés avec les options d'install.sh, avertissements bloquants ; overlays
#           de la carte ADC (dtc) ; test_dsp et test_bus. Réglables par l'environnement : CC (compilateur, croisé ou
#           non), CPU_FLAGS (sinon ceux d'install.sh), RUN (lanceur des tests, par exemple « qemu-arm -L / »).
# python  : compilation de tous les fichiers Python, tests sans matériel (flux commun, rapport anonyme, Bluetooth,
#           infrarouge).
# api     : la page web démarrée sur une fausse arborescence, chaque route essayée (tools/test_api.py, sans root).
# plugins : chaque plugin.json lu par le contrôle de la page, id identique au nom du dossier.
# shell   : shellcheck sur install.sh et les scripts.
# release : release.json identique au manifeste régénéré (avant une release ; RELEASE_TAG=v… : tag = version).
set -eu
cd "$(dirname "$0")/.."
STEPS=${*:-"c python api plugins shell release"}
CC=${CC:-gcc}
RUN=${RUN:-}
OUT=${OUT:-$(mktemp -d)}
FAIL=0

step() { printf '\n== %s\n' "$1"; }
# Fichiers suivis par git ; hors dépôt (arbre copié sur un Pi), tous ceux du dossier
files() {
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git ls-files "$1"
  else
    find . -name .git -prune -o -name __pycache__ -prune -o -type f -name "$1" -print | sed 's|^\./||' | sort
  fi
}
bad() { printf 'ÉCHEC : %s\n' "$1"; FAIL=1; }

for s in $STEPS; do
  case $s in
  c)
    # Mêmes options qu'install.sh ; sur un Pi 2/3 en 32 bits, CPU_FLAGS active NEON comme install.sh
    if [ -z "${CPU_FLAGS+x}" ]; then
      case $($CC -dumpmachine) in
        arm*-linux-gnueabihf) CPU_FLAGS="-march=armv7-a -mfpu=neon-vfpv4" ;;
        *) CPU_FLAGS="" ;;
      esac
    fi
    step "Moteur audio et flux VBAN ($CC $CPU_FLAGS)"
    # shellcheck disable=SC2086  # CPU_FLAGS : plusieurs options
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/audiopitx-engine" engine/audiopitx_engine.c -lasound -lm || bad "moteur audio"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/audiopitx-vban" vban/audiopitx_vban.c -lm || bad "flux VBAN"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/test_dsp" engine/test_dsp.c -lasound -lm || bad "test_dsp (compilation)"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/test_bus" engine/test_bus.c || bad "test_bus (compilation)"
    if command -v dtc >/dev/null; then              # overlays de la carte ADC, comme install.sh
      for d in i2s-adc-slave i2s-adc-dual; do
        dtc -q -@ -I dts -O dtb -o "$OUT/$d.dtbo" "$d.dts" && echo "overlay $d : OK" || bad "overlay $d"
      done
    else
      echo "dtc absent : overlays non compilés (sudo apt install device-tree-compiler)"
    fi
    step "test_dsp"
    if [ -x "$OUT/test_dsp" ]; then
      # shellcheck disable=SC2086  # RUN : lanceur et ses options
      $RUN "$OUT/test_dsp" > "$OUT/test_dsp.log" 2>&1 || bad "test_dsp"
      grep 'ÉCHEC' "$OUT/test_dsp.log" || true
      printf '%s essais OK ; %s\n' "$(grep -c ' OK$' "$OUT/test_dsp.log" || true)" "$(tail -n 1 "$OUT/test_dsp.log")"
    fi
    step "test_bus"
    if [ -x "$OUT/test_bus" ]; then
      # shellcheck disable=SC2086
      (cd "$OUT" && $RUN ./test_bus) > "$OUT/test_bus.log" 2>&1 || bad "test_bus"
      grep -i 'échec\|erreur' "$OUT/test_bus.log" || true
      tail -n 1 "$OUT/test_bus.log"
    fi
    ;;
  python)
    step "Python : compilation de tous les fichiers"
    files '*.py' | python3 -c '
import sys
bad = 0
for p in sys.stdin.read().split("\n"):
    if p:
        try:
            compile(open(p, "rb").read(), p, "exec")
        except SyntaxError as e:
            print(f"{p}:{e.lineno}: {e.msg}"); bad = 1
sys.exit(bad)' || bad "fichier Python invalide"
    step "Python : tests sans matériel"
    for t in engine/test_bus.py tools/test_rapport.py tools/test_bt_codec.py tools/test_bt_connexion.py \
             tools/ir/test_irproto.py tools/test_signature.py; do
      if python3 "$t" > "$OUT/py.log" 2>&1; then
        printf '%-36s OK\n' "$t"
      else
        cat "$OUT/py.log"; bad "$t"
      fi
    done
    ;;
  api)
    step "API de la page web"
    python3 tools/test_api.py || bad "API de la page web"
    ;;
  plugins)
    step "Plugins : plugin.json"
    python3 - <<'EOF' || bad "plugin.json"
import os, sys
sys.path.insert(0, "web")
sys.path.insert(0, "engine")
import audiopitx_plugins as plugins
bad = 0
for d in sorted(os.listdir("plugins")):
    p = os.path.join("plugins", d)
    if d == "sdk" or not os.path.isdir(p):
        continue
    try:
        m = plugins.load_manifest(p)
        if m["id"] != d:
            raise ValueError(f"id « {m['id']} » différent du dossier")
        print(f"{d:<16} {m['version']:<8} OK")
    except ValueError as e:
        print(f"{d:<16} ÉCHEC : {e}"); bad = 1
sys.exit(bad)
EOF
    ;;
  shell)
    step "shellcheck"
    if command -v shellcheck >/dev/null; then
      # shellcheck disable=SC2046  # un fichier par mot
      shellcheck -S warning $(files '*.sh') || bad "shellcheck"
    else
      echo "shellcheck absent : sauté (sudo apt install shellcheck)"
    fi
    ;;
  release)
    step "release.json"
    if python3 web/audiopitx_update.py --check-manifest; then
      :
    elif [ -n "${RELEASE_TAG:-}" ] || [ "${RELEASE_STRICT:-0}" = 1 ]; then
      bad "release.json"
    else
      echo "(avertissement seulement : à régénérer avant la prochaine release)"
    fi
    if [ -n "${RELEASE_TAG:-}" ]; then
      want=v$(sed -n 's/^RELEASE = "\([^"]*\)".*/\1/p' web/audiopitx_web.py)
      [ "$RELEASE_TAG" = "$want" ] && echo "tag $RELEASE_TAG = version du projet" \
        || bad "tag $RELEASE_TAG différent de la version du projet ($want)"
    fi
    ;;
  *) echo "étape inconnue : $s"; exit 2 ;;
  esac
done

echo
if [ "$FAIL" = 0 ]; then echo "Contrôles : tout est bon"; else echo "Contrôles : ÉCHEC"; fi
exit "$FAIL"
