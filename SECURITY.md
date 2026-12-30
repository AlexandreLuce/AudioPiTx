# Security policy

*[En français](#sécurité)*

**Supported versions**: only the [latest release](https://github.com/AlexandreLuce/AudioPiTx/releases/latest) receives
security fixes. Please update first and check that the problem is still there.

**Reporting a vulnerability**: please use the
[private reporting form](https://github.com/AlexandreLuce/AudioPiTx/security/advisories/new) (*Security* tab, *Report a
vulnerability*; a GitHub account is required). Only you and the maintainer can see the report and the discussion. Do not
open a public issue for a vulnerability. Include the AudioPiTx and web page versions (page footer), the Pi model, the steps to reproduce, what the vulnerability
allows, where it can be exploited from (local network, plugin, USB drive, backup file…) and whether the page had a
password. English is fine.

AudioPiTx is a personal project with no guaranteed response time. A confirmed vulnerability is fixed in a new release and
described in its notes; tell us if you want to be credited.

**Scope**: everything in this repository, including the plugin sandbox and the signed updates. The Android app has
[its own repository](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion). Vulnerabilities in third-party software
(Snapcast, FFmpeg, ZeroTier…) should be reported to their authors.

**Known limits, not vulnerabilities**: AudioPiTx is meant for a **local network**. The web page uses plain HTTP and must
not be exposed to the internet; without a password (offered on first visit), any device on the local network can control
the Pi; DLNA, VBAN, Snapcast and AirPlay streams are not encrypted; a plugin can use the network and read the audio, so only install
plugins you trust.

**Protections in place**: updates are signed, and the Pi checks the signature of the archive before installing it with the public key
[`web/release-signers`](web/release-signers), fingerprint `SHA256:hrzybS7eLbvYVMhfgZZEVic7cPh3TF68B+10WxXnXAo`; an older version is refused
even if properly signed (only the previous version kept on the Pi can be restored). The page password is stored as a hash, with limited
attempts. Network streams and plugins run without administrator rights, each plugin in its sandbox. Port by port:
[Security](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Security) in the wiki.

---

# Sécurité

*[In English](#security-policy)*

## Versions corrigées

Seule la [dernière version publiée](https://github.com/AlexandreLuce/AudioPiTx/releases/latest) reçoit les corrections de
sécurité. Avant de signaler une faille, mettez le Pi à jour (**Système → Mises à jour**) et vérifiez qu'elle est toujours
là.

| Version                 | Corrections de sécurité |
|-------------------------|:-----------------------:|
| Dernière version 0.9.x  | ✅                      |
| Versions précédentes    | ❌                      |

## Signaler une faille

**Utilisez le [formulaire de signalement privé](https://github.com/AlexandreLuce/AudioPiTx/security/advisories/new)**
(onglet *Security* du dépôt, *Report a vulnerability* ; il faut un compte GitHub). Vous et le mainteneur êtes seuls à voir le
signalement et la discussion. N'ouvrez pas d'issue publique pour une faille.

Indiquez :
- la version d'AudioPiTx et de la page web (pied de page) et le modèle de Pi ;
- les étapes pour reproduire, et ce que la faille permet ;
- d'où elle s'exploite : réseau local, plugin installé, clé USB, fichier de sauvegarde… ;
- si la page était protégée par un mot de passe.

AudioPiTx est un projet personnel, sans délai de réponse garanti. Une faille confirmée est corrigée dans une nouvelle
version, dont les notes la décrivent ; dites si vous voulez y être cité.

## Ce qui est concerné

- le contenu de ce dépôt : moteur audio, flux réseau, page web, service Wi-Fi, `install.sh`, plugins fournis et bac à sable
  des plugins, mises à jour signées ;
- l'appli Android a [son propre dépôt](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion).

Les failles des logiciels installés depuis Debian ou ailleurs (Snapcast, FFmpeg, ZeroTier…) se signalent à leurs
auteurs ; dites-le ici aussi si AudioPiTx les expose plus qu'il ne devrait.

**Limites connues**, qui ne sont pas des failles :
- AudioPiTx est prévu pour un **réseau local** : la page est en HTTP, sans chiffrement, et ne doit pas être ouverte sur
  internet ;
- sans mot de passe, choix proposé au premier affichage, tout appareil du réseau local peut régler le Pi ;
- les flux DLNA, VBAN, Snapcast et AirPlay circulent en clair ;
- un plugin peut utiliser le réseau et lire le son : n'installez que des plugins de confiance.

## Protections en place

- **Mises à jour signées** : le Pi vérifie la signature de l'archive avant de l'installer, avec la clé publique
  [`web/release-signers`](web/release-signers), empreinte `SHA256:hrzybS7eLbvYVMhfgZZEVic7cPh3TF68B+10WxXnXAo`.
  Une ancienne version, même bien signée, est refusée ; seul le retour à la version précédente gardée sur le Pi est
  possible.
- **Mot de passe** de la page gardé sous forme d'empreinte, essais limités.
- **Flux réseau et plugins sans droits d'administration**, chaque plugin dans son bac à sable.

Le détail, port par port : page [Sécurité](https://github.com/AlexandreLuce/AudioPiTx/wiki/Sécurité) du wiki.
