#!/bin/sh
# Archive signée d'une release d'AudioPiTx, à lancer sur le PC qui garde la clé (jamais sur GitHub) :
#   sh tools/signer_release.sh vX.Y.Z [--envoyer]
# Fabrique AudioPiTx-X.Y.Z.tar.gz depuis le tag (git archive), la signe (ssh-keygen -Y sign, espace de noms
# audiopitx-release), vérifie la signature avec web/release-signers du tag et le numéro de version de l'archive ;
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
