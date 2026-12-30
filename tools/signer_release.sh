#!/bin/sh
# Archive signée d'une release d'AudioPiTx, à lancer sur le PC qui garde la clé (jamais sur GitHub) :
#   sh tools/signer_release.sh vX.Y.Z [--envoyer]
# Fabrique AudioPiTx-X.Y.Z.tar.gz depuis le tag (git archive), la signe (ssh-keygen -Y sign, espace de noms
# audiopitx-release), vérifie la signature avec web/release-signers du tag et le numéro de version de l'archive ;
# Refuse de signer si release.json du tag n'est pas à jour, ou si les contrôles GitHub du tag ne sont pas tous réussis (gh).
# --envoyer : joint l'archive et sa signature à la release GitHub (gh release upload). Les Pi refusent d'installer
# une release sans elles. Clé : $AUDIOPITX_RELEASE_KEY, sinon ~/.keystores/audiopitx-release.
set -eu
TAG=${1:?usage : sh tools/signer_release.sh vX.Y.Z [--envoyer]}
V=${TAG#v}
KEY=${AUDIOPITX_RELEASE_KEY:-$HOME/.keystores/audiopitx-release}
cd "$(dirname "$0")/.."
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "tag $TAG introuvable"; exit 1; }
OUT=$(mktemp -d)
A="$OUT/AudioPiTx-$V.tar.gz"
git archive --format=tar --prefix="AudioPiTx-$V/" "$TAG" | gzip -n -9 > "$A"
REL=$(tar -xzOf "$A" "AudioPiTx-$V/web/audiopitx_web.py" | sed -n 's/^RELEASE = "\([^"]*\)".*/\1/p')
[ "$REL" = "$V" ] || { echo "RELEASE du tag = « $REL », attendu « $V »"; exit 1; }
# Fichiers du tag, pas ceux du dossier de travail
tar -xzf "$A" -C "$OUT"
python3 "$OUT/AudioPiTx-$V/web/audiopitx_update.py" --check-manifest || { echo "release.json du tag $TAG faux : rien n'est signé"; exit 1; }
rm -r "$OUT/AudioPiTx-$V"
# Contrôles lancés par l'envoi du tag, sur ce commit : une ligne par contrôle, « nom : état »
SHA=$(git rev-parse "$TAG^{commit}")
export TAG
RUNS=$(gh run list --commit "$SHA" --limit 100 --json name,headBranch,status,conclusion \
    --jq '.[] | select(.headBranch == env.TAG) | .name + " : " + (if .status == "completed" then .conclusion else .status end)') \
    || { echo "contrôles GitHub illisibles : rien n'est signé"; exit 1; }
[ -n "$RUNS" ] || { echo "aucun contrôle GitHub pour $TAG ($SHA) : tag envoyé ? rien n'est signé"; exit 1; }
if printf '%s\n' "$RUNS" | grep -v ' : success$'; then
    echo "contrôles GitHub de $TAG en cours ou en échec (ci-dessus) : rien n'est signé"
    exit 1
fi
ssh-keygen -Y sign -q -f "$KEY" -n audiopitx-release "$A"
git show "$TAG:web/release-signers" > "$OUT/signers"
ssh-keygen -Y verify -f "$OUT/signers" -I audiopitx-release -n audiopitx-release -s "$A.sig" < "$A"
ls -l "$A" "$A.sig"
if [ "${2:-}" = "--envoyer" ]; then
    gh release upload "$TAG" "$A" "$A.sig" --clobber
    echo "Archive et signature jointes à la release $TAG."
else
    echo "Fichiers prêts dans $OUT (--envoyer pour les joindre à la release)."
fi
