#!/bin/sh
# Contrôles automatiques d'AudioPiTx (non-régression), les mêmes sur GitHub Actions et sur un Pi :
#   sh tools/verifier.sh [c] [strict] [python] [api] [fuzz] [services] [airplay] [html] [page] [liens] [contrat] [plugins] [shell]
#                        [release]      (rien : tout)
# c       : moteur audio et flux VBAN compilés avec les options d'install.sh, avertissements bloquants ; overlays
#           de la carte ADC (dtc) ; test_dsp, test_filtres (validation mathématique des filtres, indépendante du moteur : courbes,
#           pôles et zéros, phase et retard de groupe, cascades, valeurs extrêmes, changements rapides), test_bus et test_vban (réseau du Pi qui change). Réglables par l'environnement : CC (compilateur, croisé ou
#           non), CPU_FLAGS (sinon ceux d'install.sh), RUN (lanceur des tests, par exemple « qemu-arm -L / »).
# strict  : test_dsp, test_filtres, test_bus et test_vban avec le détecteur de comportements indéfinis du compilateur (débordements, décalages,
#           accès mal alignés) : arrêt à la première faute.
# python  : compilation de tous les fichiers Python, noms inconnus et imports inutiles (pyflakes, s'il est là), tests
#           sans matériel (flux commun, qualité des sorties, rapport anonyme, Bluetooth, infrarouge, attaques, santé des flux,
#           robustesse : pannes et demandes simultanées, boîte noire).
# api     : la page web démarrée sur une fausse arborescence, chaque route essayée (tools/test_api.py, sans root).
#           Puis les données de l'utilisateur (tools/test_donnees.py) : sauvegarde, clé USB, config.txt.
# fuzz    : données abîmées envoyées au hasard à toutes les routes de la page (tools/test_fuzz.py, 20 s).
# services : chaque plugin et chaque flux (DLNA, Snapcast, Sendspin, AirPlay) lancé avec un faux moteur audio : actions, pannes du
#           moteur, son comparé au bit près (tools/test_services.py, 45 s).
# airplay : protocole AirPlay contre des récepteurs d'essai : son au bit près, heure de lecture, paquets perdus, coupures,
#           mot de passe, réponses abîmées (tools/test_airplay.py, 25 s).
# html    : balises, identifiants, étiquettes et variables CSS des pages (tools/test_html.py) ; chaque texte de la page et des plugins
#           traduit en anglais et en allemand (tools/langues.py).
# page    : la même page dans un navigateur sans écran (Chromium, Chrome ou Edge) : chaque onglet, chaque carte, aucune
#           erreur JavaScript, aucun texte français en anglais ni en allemand (tools/test_page.py ; CAPTURES=dossier : une image par onglet), puis
#           les pages des plugins qui en ont une (tools/test_pages_plugins.py). Sauté sans navigateur.
# liens   : liens du wiki, de la page et des fichiers du dépôt : pages, ancres, fichiers (tools/test_liens.py ;
#           AUDIOPITX_WIKI=dossier du wiki, sinon AudioPiTx.wiki à côté du dépôt).
# contrat : chaque champ lu par l'appli Companion existe dans les réponses de la page (tools/test_contrat.py ;
#           AUDIOPITX_APPLI=dépôt de l'appli, sinon AudioPiTx-AndroidCompanion à côté). Sauté sans l'appli.
# plugins : plugins identiques à ceux déposés par AP-Plugins (tools/test_ap_plugins.py), puis
#           chaque plugin.json lu par le contrôle de la page, id identique au nom du dossier, catégorie connue.
# shell   : fichiers copiés par install.sh et services systemd (tools/test_install.py), shellcheck sur les scripts.
# release : release.json identique au manifeste régénéré (avant une release ; RELEASE_TAG=v… : tag = version).
set -eu
cd "$(dirname "$0")/.."
STEPS=${*:-"c strict python api fuzz services airplay html page liens contrat plugins shell release"}
CC=${CC:-gcc}
RUN=${RUN:-}
if [ -z "${OUT:-}" ]; then
  OUT=$(mktemp -d)
  trap 'rm -rf "$OUT"' EXIT             # OUT donné par l'appelant : gardé (journaux, programmes compilés)
fi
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
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/audiopitx-engine" engine/audiopitx_engine.c -pthread -lasound -lm || bad "moteur audio"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/audiopitx-vban" vban/audiopitx_vban.c -lm || bad "flux VBAN"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/test_dsp" engine/test_dsp.c -pthread -lasound -lm || bad "test_dsp (compilation)"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/test_filtres" engine/test_filtres.c -pthread -lasound -lm || bad "test_filtres (compilation)"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/test_bus" engine/test_bus.c || bad "test_bus (compilation)"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/test_vban" vban/test_vban.c -lm -pthread || bad "test_vban (compilation)"
    # shellcheck disable=SC2086
    $CC -O2 -Wall -Werror $CPU_FLAGS -o "$OUT/test_sampler_reader" engine/test_sampler_reader.c -lm -pthread || bad "test_sampler_reader (compilation)"
    if command -v dtc >/dev/null; then              # overlay de la carte ADC, comme install.sh
      dtc -q -@ -I dts -O dtb -o "$OUT/i2s-adc-slave.dtbo" i2s-adc-slave.dts && echo "overlay i2s-adc-slave : OK" \
        || bad "overlay i2s-adc-slave"
    else
      echo "dtc absent : overlays non compilés (sudo apt install device-tree-compiler)"
    fi
    # Les deux plus longs à la fois (minutes sous QEMU)
    PID=''
    if [ -x "$OUT/test_filtres" ]; then
      # shellcheck disable=SC2086
      $RUN "$OUT/test_filtres" > "$OUT/test_filtres.log" 2>&1 &
      PID=$!
    fi
    step "test_dsp"
    if [ -x "$OUT/test_dsp" ]; then
      # shellcheck disable=SC2086  # RUN : lanceur et ses options
      $RUN "$OUT/test_dsp" > "$OUT/test_dsp.log" 2>&1 || bad "test_dsp"
      grep 'ÉCHEC' "$OUT/test_dsp.log" || true
      printf '%s essais OK ; %s\n' "$(grep -c ' OK$' "$OUT/test_dsp.log" || true)" "$(tail -n 1 "$OUT/test_dsp.log")"
    fi
    step "test_filtres"
    if [ -n "$PID" ]; then
      wait "$PID" || bad "test_filtres"
      grep -B 1 'ÉCHEC' "$OUT/test_filtres.log" || true
      printf '%s essais OK ; %s\n' "$(grep -c ' OK$' "$OUT/test_filtres.log" || true)" "$(tail -n 1 "$OUT/test_filtres.log")"
    fi
    step "test_bus"
    if [ -x "$OUT/test_bus" ]; then
      # shellcheck disable=SC2086
      (cd "$OUT" && $RUN ./test_bus) > "$OUT/test_bus.log" 2>&1 || bad "test_bus"
      grep -i 'échec\|erreur' "$OUT/test_bus.log" || true
      tail -n 1 "$OUT/test_bus.log"
    fi
    step "test_vban"
    if [ -x "$OUT/test_vban" ]; then
      # shellcheck disable=SC2086
      $RUN "$OUT/test_vban" > "$OUT/test_vban.log" 2>&1 || bad "test_vban"
      grep 'ÉCHEC' "$OUT/test_vban.log" || true
      tail -n 1 "$OUT/test_vban.log"
    fi
    step "test_sampler_reader"
    if [ -x "$OUT/test_sampler_reader" ]; then
      # shellcheck disable=SC2086
      $RUN "$OUT/test_sampler_reader" > "$OUT/test_sampler_reader.log" 2>&1 || bad "test_sampler_reader"
      grep 'ÉCHEC' "$OUT/test_sampler_reader.log" || true
      tail -n 1 "$OUT/test_sampler_reader.log"
    fi
    ;;
  strict)
    step "Comportements indéfinis (test_dsp, test_filtres, test_bus, test_vban, test_sampler_reader)"
    # Compilateur de la machine, sans CPU_FLAGS : le code C ordinaire est vérifié (celui de NEON l'est par l'étape c)
    for t in test_dsp test_filtres test_bus test_vban test_sampler_reader; do
      case $t in test_vban) src=vban ;; *) src=engine ;; esac
      if gcc -O1 -g -Wall -fsanitize=undefined -fno-sanitize-recover=all -o "$OUT/$t-strict" "$src/$t.c" -lasound -lm -pthread \
         && (cd "$OUT" && "./$t-strict") > "$OUT/$t-strict.log" 2>&1; then
        printf '%-36s OK\n' "$t"
      else
        grep 'runtime error\|ÉCHEC' "$OUT/$t-strict.log" 2>/dev/null || true
        bad "$t (strict)"
      fi
    done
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
    if python3 -c 'import pyflakes' 2>/dev/null; then
      files '*.py' > "$OUT/py.lst"
      # shellcheck disable=SC2046  # un fichier par mot
      python3 -m pyflakes $(cat "$OUT/py.lst") || bad "pyflakes"
    else
      echo "pyflakes absent : noms inconnus non cherchés (sudo apt install python3-pyflakes)"
    fi
    step "Python : tests sans matériel"
    for t in engine/test_bus.py tools/test_rapport.py tools/test_bt_codec.py tools/test_bt_connexion.py tools/test_bt_appareils.py \
             tools/ir/test_irproto.py tools/test_signature.py tools/test_wifi.py tools/test_robustesse.py \
             tools/test_securite.py tools/test_sante.py tools/test_events.py tools/test_sorties.py tools/test_autoeq.py; do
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
    python3 tools/test_donnees.py || bad "données de l'utilisateur"
    ;;
  fuzz)
    step "Données abîmées"
    python3 tools/test_fuzz.py || bad "données abîmées"
    ;;
  services)
    step "Plugins et flux, avec un faux moteur audio"
    python3 tools/test_services.py || bad "plugins et flux"
    ;;
  airplay)
    step "Flux AirPlay"
    python3 tools/test_airplay.py || bad "flux AirPlay"
    ;;
  html)
    step "Pages HTML"
    python3 tools/test_html.py || bad "pages HTML"
    python3 tools/langues.py || bad "langues de la page"
    ;;
  page)
    step "Page web dans un navigateur"
    if command -v chromium >/dev/null || command -v chromium-browser >/dev/null || command -v google-chrome >/dev/null; then
      # la page et celles des plugins à la fois, chacune son navigateur : les plus longues d'abord
      PIDS=''
      for t in "page" "pages_plugins midi" "pages_plugins ir analyzer recorder"; do
        n=$(printf '%s' "$t" | tr ' ' '_')
        # shellcheck disable=SC2046,SC2086  # nom du test, puis plugins
        python3 tools/test_${t%% *}.py $( [ "$t" = "${t#* }" ] || printf '%s' "${t#* }" ) ${CAPTURES:+--captures "$CAPTURES"} > "$OUT/$n.log" 2>&1 &
        PIDS="$PIDS $!:$n"
      done
      for p in $PIDS; do
        wait "${p%%:*}" || bad "pages dans le navigateur (${p#*:})"
        cat "$OUT/${p#*:}.log"
      done
    else
      echo "navigateur absent : sauté (sudo apt install chromium)"
    fi
    ;;
  liens)
    step "Liens du wiki et du dépôt"
    python3 tools/test_liens.py || bad "liens"
    ;;
  contrat)
    step "Contrat de l'API avec l'appli Companion"
    python3 tools/test_contrat.py || bad "contrat de l'API avec l'appli"
    ;;
  plugins)
    step "Plugins : identiques à AP-Plugins"
    python3 tools/test_ap_plugins.py || bad "plugins modifiés ici"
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
        if m["category"] == plugins.OTHER:
            raise ValueError(f"« category » absente ou inconnue ({', '.join(plugins.CATEGORIES)})")
        print(f"{d:<16} {m['version']:<8} OK")
    except ValueError as e:
        print(f"{d:<16} ÉCHEC : {e}"); bad = 1
sys.exit(bad)
EOF
    ;;
  shell)
    step "Installation"
    python3 tools/test_install.py || bad "installation"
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
