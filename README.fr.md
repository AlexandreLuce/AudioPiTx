<p align="center"><a href="README.md">English</a> · <b>Français</b> · <a href="README.de.md">Deutsch</a></p>

# AudioPiTx : une entrée ligne réseau haute résolution avec un Raspberry Pi

**Écoutez votre platine vinyle, votre lecteur CD, votre platine cassette ou votre TV sur tous les lecteurs de la maison** :
[Music Assistant](https://music-assistant.io/) et Home Assistant, lecteurs DLNA/UPnP, Snapcast dans plusieurs pièces, enceintes
AirPlay, navigateur et téléphone. Il suffit d'un Raspberry Pi, d'une carte ADC I2S à quelques euros et de cinq fils. Jusqu'à
**96 kHz / 24 bits**, au bit près si vous le voulez, avec égaliseurs et effets en direct sinon.

<p align="center">
  <a href="docs/img/interface-console.png"><img src="docs/img/en-situation.png" width="900" alt="Page web d'AudioPiTx sur un ordinateur et sur un téléphone pendant l'écoute : enregistreur en marche, vumètres d'entrée et de sortie, égaliseur paramétrique"></a>
</p>

<p align="center">
  <a href="https://github.com/AlexandreLuce/AudioPiTx/releases/latest"><img src="https://img.shields.io/github/v/release/AlexandreLuce/AudioPiTx?label=version" alt="Latest release"></a>
  <a href="https://github.com/AlexandreLuce/AudioPiTx/actions/workflows/controles.yml"><img src="https://img.shields.io/github/actions/workflow/status/AlexandreLuce/AudioPiTx/controles.yml?branch=main&label=tests" alt="Automated tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-blue" alt="MIT license"></a>
  <a href="https://github.com/AlexandreLuce/AudioPiTx/wiki/Accueil"><img src="https://img.shields.io/badge/documentation-wiki-2dd4bf" alt="Documentation: wiki"></a>
  <img src="https://img.shields.io/badge/Raspberry%20Pi-2%20%C2%B7%203%20%C2%B7%204%20%C2%B7%205-c51a4a?logo=raspberrypi&logoColor=white" alt="Raspberry Pi 2, 3, 4, 5">
  <img src="https://img.shields.io/badge/audio-96%20kHz%20%2F%2024%20bits-2dd4bf" alt="96 kHz / 24-bit audio">
</p>

<p align="center">
  <b><a href="#démarrage-rapide">Démarrage rapide</a></b> · <a href="#points-forts">Points forts</a> · <a href="#en-images">En images</a> ·
  <a href="#matériel-compatible">Matériel</a> · <a href="#documentation">Documentation</a>
</p>

> **Version 0.9 (préversion).** AudioPiTx tourne au quotidien sur les Pi de test, mais n'a pas encore été essayé sur
> assez de configurations différentes (modèles de Pi, cartes ADC, réseaux, lecteurs) pour être déclaré prêt pour la
> production. **Vos essais nous aident** : [faites un retour](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose),
> même si tout a marché. La 1.0 viendra avec ces essais et la fin de la [feuille de route](TODO.md).

## Points forts

<p align="center">
  <img src="docs/img/vumetres.png" width="900" alt="Vumètres animés de la console d'AudioPiTx : niveaux crête et RMS d'entrée et de sortie, gain d'entrée, gain général et limiteur">
</p>

- 🔀 **Une entrée, tous les lecteurs, en même temps** : VBAN et Sendspin pour Music Assistant, DLNA pour les PC
  Windows, Volumio, les amplis réseau et les TV, Snapcast pour jouer au même instant dans toutes les pièces (serveur
  intégré au Pi ou serveur existant), AirPlay (expérimental) pour les enceintes et amplis compatibles, écoute dans le
  navigateur et sur Android.
- 🎚️ **Haute résolution sans compromis** : jusqu'à 96 kHz / 24 bits, sans conversion. Sans traitement, le son est
  **identique au bit près** à ce que fournit la carte ADC : le voyant **BitPerfect** le confirme.
- 📈 **Mesuré, pas seulement annoncé** : avec une WM8782, réponse plate à 0,7 dB près de 20 Hz à 19 kHz, THD de −90 dB, diaphonie de −88 dB
  ([bilan sonore](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782)) ; avec une PCM1802, THD de −92 à
  −99 dB de 1 à 4 kHz, gigue de 5 à 9 ps ([bilan sonore](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-PCM1802)).
- 🎛️ **Le son en main** : gain d'entrée, gain de sortie et vumètres, puis, en plugins :
  - **égaliseurs** paramétrique 4 bandes et graphique 10 bandes, que l'égaliseur automatique règle d'après le son
    (expérimental) ;
  - **deux filtres résonants** en série (passe-bas, passe-haut ou passe-bande, 12 ou 24 dB par octave) ;
  - **délai analogique** à bande ou à BBD, **écho et réverbération**, **sirène dub** et **sons 8 bits** jouables en direct ;
  - **synthé analogique** dans l'esprit du Minimoog, joué au clavier d'un contrôleur MIDI USB (Akai MPK mini…) ou sur sa façade dans la console ;
  - **basse acid** dans l'esprit de la TB-303, avec séquenceur de 16 pas : motifs écrits sur sa façade dans la console, choisis par changement de programme MIDI ;
  - **boîte à rythmes** dans l'esprit de la TR-808, avec séquenceur de 16 pas, jouée depuis sa façade dans la console ou aux pads d'un contrôleur MIDI ;
  - **table de mixage** : départs et retours d'effets pour l'entrée son et les instruments.

  Tout se règle sans clic pendant l'écoute et se rappelle par préréglages, depuis le navigateur, le téléphone ou un
  **contrôleur MIDI**.
- 🧩 **Extensible** : enregistreur FLAC ou WAV (carte SD ou clé USB), analyse audio (spectre, bruit, distorsion,
  ronflement), télécommande infrarouge (l'ampli s'allume quand le son arrive), alertes et entités Home Assistant,
  rubans LED WLED au rythme de la musique, salon vocal Discord, émetteur Bluetooth, accès à distance
  par ZeroTier… ou vos propres plugins, chacun dans un service isolé.
- 🩺 **L'état du Pi d'un coup d'œil** : une pastille par flux activé, les incidents de la dernière minute et la qualité de la
  connexion, en tête de la page.
- 🌍 **En trois langues** : la page web et la documentation sont en français, en anglais et en allemand.
- 📱 **Dans la poche** : l'appli Android [AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion)
  écoute et règle tous vos émetteurs.
- 🛟 **Robuste et sans entretien** : point d'accès Wi-Fi de secours si le Pi perd son réseau, service figé relancé tout
  seul, configuration sauvegardée en un fichier, environ 5 Mo écrits par jour sur la carte SD.
- 🔒 **Sûr** : mises à jour signées, installées d'un clic, avec retour à la version précédente ; page protégée par mot
  de passe si vous le souhaitez ; flux réseau sans droits d'administration.
- 🪶 **Léger** : moteur audio en C, environ 15 % d'un cœur de Raspberry Pi 2, égaliseur compris (4 % de plus pour
  VBAN) ; son capté par blocs de 2,7 ms.
- 🔌 **Simple à monter** : cinq fils (six pour une PCM1802), carte ADC reconnue automatiquement, un script
  d'installation.

## Comment ça marche

![Chaîne audio d'AudioPiTx : source au niveau ligne, carte ADC WM8782 ou PCM1802 reliée en I2S au Raspberry Pi 2 à 5 (moteur audio : gain, égaliseurs, effets, flux commun), puis VBAN (UDP 6980) et Sendspin (TCP 8928) vers Music Assistant, DLNA (TCP 8930) vers les lecteurs DLNA, Snapcast (TCP 1704) vers des lecteurs synchronisés, AirPlay vers les enceintes et amplis compatibles, écoute dans le navigateur et l'appli Android, plugins (enregistreur, analyse, Discord)](docs/img/schema-chaine.svg)

## Démarrage rapide

1. **Matériel** : un Raspberry Pi 2 à 5, une carte ADC **WM8782** (avec quartz) ou **PCM1802** (sans quartz, pas sur
   Pi 5), cinq fils Dupont, de préférence un câble Ethernet.
2. **Branchement** : VCC broche 2, GND broche 6, BCK broche 12, LRCK broche 35, DOUT broche 38 (et SCK broche 7 pour
   la PCM1802) ; carte réglée en *Master*, *I2S*.
3. **Système** : Raspberry Pi OS Lite *trixie* avec Raspberry Pi Imager (nom `audiopitx`, SSH activé).
4. **Installation**, sur le Pi :
   ```bash
   sudo apt update && sudo apt full-upgrade -y && sudo apt install -y git
   git clone https://github.com/AlexandreLuce/AudioPiTx.git
   cd AudioPiTx && sudo ./install.sh && sudo reboot
   ```
5. **C'est prêt** : ouvrez **http://audiopitx.local**, les vumètres bougent avec la source ; activez Sendspin, VBAN,
   DLNA, Snapcast ou AirPlay selon vos lecteurs.

Le pas à pas complet, avec les schémas : **[Démarrage rapide](https://github.com/AlexandreLuce/AudioPiTx/wiki/Démarrage-rapide)**.

## En images

*La vraie page, avec des valeurs d'exemple.*

<table>
  <tr valign="top">
    <td width="50%"><img src="docs/img/plugin-sirene.png" alt="Carte Sirène dub : courbe de hauteur à glisser, réglages de l'oscillateur, de la modulation et de l'enveloppe, huit sons 8 bits"><br><b>Sirène dub et sons 8 bits</b> : joués en direct, depuis la page, le téléphone ou des pads MIDI</td>
    <td width="50%"><img src="docs/img/plugin-mixage.png" alt="Carte Mixage : voies de l'entrée son et des instruments avec départs d'effets, retours du filtre, du délai, de l'écho et de la réverbération"><br><b>Mixage</b> : départs et retours d'effets, un fader et un vumètre par voie</td>
  </tr>
  <tr valign="top">
    <td><a href="docs/img/interface-flux.png"><img src="docs/img/apercu-flux.png" alt="Onglet Flux & réglages : chaîne audio, source audio, flux VBAN, Sendspin et DLNA"></a><br><b>Flux & réglages</b> : chaîne audio, chaque flux en marche ou à l'arrêt en un clic</td>
    <td><img src="docs/img/plugin-analyse.png" alt="Page du plugin Analyse audio : niveaux, sonie EBU R128, image stéréo, rapport signal/bruit, spectre"><br><b>Analyse audio</b> : niveaux, sonie, image stéréo, bruit, ronflement, spectre</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/interface-plugins.png" alt="Onglet Plugins : plugins illustrés et rangés par catégorie, carte dépliée d'Écho et réverbération"><br><b>Plugins</b> : installés d'un clic, isolés, réglables depuis la page</td>
    <td><img src="docs/img/interface-statut.png" alt="Onglet Statut : flux VBAN et DLNA en marche, Raspberry Pi, derniers événements"><br><b>Statut</b> : débit, paquets, lecteurs à l'écoute, température, derniers événements du Pi</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/plugin-midi.png" alt="Page du plugin Surface de contrôle MIDI : dessin de l'Akai MPK mini avec la fonction de chaque bouton et de chaque pad"><br><b>Surface de contrôle MIDI</b> : un Akai MPK mini règle l'égaliseur et pilote l'enregistreur</td>
    <td><img src="docs/img/plugin-ir.png" alt="Page du plugin Télécommande infrarouge : touches de l'ampli et du lecteur CD, séquences quand le son arrive et après un silence"><br><b>Télécommande infrarouge</b> : l'ampli s'allume quand le son arrive, entités Home Assistant</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/branchement-gpio.svg" alt="Branchement de la carte WM8782 sur le connecteur GPIO : VCC broche 2, GND broche 6, BCK broche 12, LRCK broche 35, DOUT broche 38"><br><b>Branchement</b> : cinq fils, mêmes broches sur tous les Pi</td>
    <td><a href="https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782"><img src="docs/img/bilan-wm8782.png" alt="Bilan sonore de la carte WM8782 : réponse en fréquence, bruit de fond, distorsion, diaphonie"></a><br><b>Mesuré</b> : bilan sonore complet de la WM8782</td>
  </tr>
</table>

## Formats pris en charge

| Étape                  | Formats                                                                                   |
|------------------------|-------------------------------------------------------------------------------------------|
| **Entrée**             | Niveau ligne, stéréo ; carte ADC I2S **WM8782** (48 ou 96 kHz) ou **PCM1802** (44,1, 48, 88,2 ou 96 kHz) ; 16 ou 24 bits |
| **VBAN**               | PCM 16 ou 24 bits, stéréo ou mono, paquets VBAN standard (UDP 6980)                       |
| **Sendspin**           | PCM 24 bits, liaison chiffrée (Music Assistant 2.11 et plus)                              |
| **DLNA / UPnP**        | **WAV** et **LPCM** natifs ou 16 bits, **FLAC** sans perte, **MP3** 320 kbit/s ; choix automatique du meilleur format pour chaque lecteur |
| **Snapcast**           | **FLAC** sans perte, PCM ou Opus, 24 bits ; lecteurs synchronisés (snapclient, appli Android, Snapweb, Home Assistant) |
| **AirPlay** (expérimental) | AirPlay 1 : 44,1 kHz / 16 bits sans perte (ALAC ou PCM), appareils synchronisés ; pas encore les HomePod ni les Apple TV récentes |
| **Navigateur, Android**| PCM 24 bits                                                                               |
| **Enregistreur**       | **FLAC** (niveau 0 à 8) ou **WAV**, 24 bits ; carte SD ou clé USB (FAT32, exFAT, ext4)    |
| **Discord**            | Opus 48 kHz, 64 à 384 kbit/s, chiffrement de bout en bout DAVE                            |

## Matériel compatible

| Raspberry Pi                                      | WM8782 avec quartz | PCM1802 sans quartz |
|---------------------------------------------------|:------------------:|:-------------------:|
| Pi 2, Pi 3, Pi 4, Pi 400, Zero 2 W, CM3, CM4      | ✅                 | ✅                  |
| Pi 5, Pi 500, CM5                                 | ✅                 | ❌                  |

Essayé : Pi 2 avec PCM1802, Pi 3 avec WM8782 et PCM1802. Les autres combinaisons suivent le même principe, mais n'ont pas encore
été essayées : [dites-nous](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose) si elles marchent chez vous.

## Documentation

Toute la documentation est dans le **[wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki/Accueil)**, aussi [en anglais](https://github.com/AlexandreLuce/AudioPiTx/wiki)
et [en allemand](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Startseite) :

| Partie        | Pages                                                                                     |
|---------------|-------------------------------------------------------------------------------------------|
| **Démarrer**  | [Démarrage rapide](https://github.com/AlexandreLuce/AudioPiTx/wiki/Démarrage-rapide) · [Matériel](https://github.com/AlexandreLuce/AudioPiTx/wiki/Matériel) (Pi, cartes ADC, comparatif) · [Branchement WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-WM8782) · [Branchement PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-PCM1802) · [Branchement infrarouge](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-infrarouge) · [Installation et mise à jour](https://github.com/AlexandreLuce/AudioPiTx/wiki/Installation-et-mise-à-jour) |
| **Utiliser**  | [Page web](https://github.com/AlexandreLuce/AudioPiTx/wiki/Page-web) (console, écoute, onglets) · [Wi-Fi](https://github.com/AlexandreLuce/AudioPiTx/wiki/WiFi) (point d'accès de secours) · [Sauvegarde et entretien](https://github.com/AlexandreLuce/AudioPiTx/wiki/Sauvegarde-et-entretien) (carte SD) · [Sécurité](https://github.com/AlexandreLuce/AudioPiTx/wiki/Sécurité) · [Appli Android](https://github.com/AlexandreLuce/AudioPiTx/wiki/Appli-Android) |
| **Flux**      | [VBAN](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-VBAN) et [Sendspin](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-Sendspin) (Music Assistant) · [DLNA](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-DLNA) (formats, retards, lecteurs testés) · [Snapcast](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-Snapcast) (multipièce synchronisé) · [AirPlay](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-AirPlay) (expérimental) |
| **Plugins**   | [Présentation](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugins) · [Alerte de signal](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Alerte-de-signal) · [Enregistreur](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Enregistreur) · [Analyse audio](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Analyse-audio) · [Égaliseur paramétrique](https://github.com/AlexandreLuce/AudioPiTx/wiki/Égaliseur) · [Égaliseur 10 bandes](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Égaliseur-10-bandes) · [Égaliseur automatique](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Égaliseur-automatique) · [Filtre résonant](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Filtre-résonant) · [Délai analogique](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Délai-analogique) · [Écho et réverbération](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Écho-et-réverbération) · [Sirène dub](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Sirène-dub) · [Mixage](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Mixage) · [Surface de contrôle MIDI](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Surface-de-contrôle-MIDI) · [Télécommande infrarouge](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Télécommande-infrarouge) · [Discord](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Discord) · [WLED Audio Sync](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-WLED-Audio-Sync) · [Émetteur Bluetooth](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Émetteur-Bluetooth) · [Accès à distance ZeroTier](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Accès-à-distance-ZeroTier) · [Écrire un plugin](https://github.com/AlexandreLuce/AudioPiTx/wiki/Écrire-un-plugin) |
| **Aide**      | [Dépannage](https://github.com/AlexandreLuce/AudioPiTx/wiki/Dépannage) · [Questions fréquentes](https://github.com/AlexandreLuce/AudioPiTx/wiki/Questions-fréquentes) · [Glossaire](https://github.com/AlexandreLuce/AudioPiTx/wiki/Glossaire) |
| **Projet**    | [Mesures](https://github.com/AlexandreLuce/AudioPiTx/wiki/Mesures) (bilans [WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782) et [PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-PCM1802)) · [Fonctionnement interne](https://github.com/AlexandreLuce/AudioPiTx/wiki/Fonctionnement-interne) (services, API) · [Participer](https://github.com/AlexandreLuce/AudioPiTx/wiki/Participer) · [Feuille de route](TODO.md) |

## Participer

Essais sur votre matériel, problèmes, idées, plugins, en français, en anglais ou en allemand : voir
[Participer](https://github.com/AlexandreLuce/AudioPiTx/wiki/Participer). La suite du projet est dans la
[feuille de route](TODO.md).

Les plugins fournis et leur SDK se développent dans [AP-Plugins](https://github.com/AlexandreLuce/AP-Plugins), commun avec le récepteur [AudioPiRx](https://github.com/AlexandreLuce/AudioPiRx) ; les copies de
`plugins/` sont générées.

Une faille de sécurité ? Signalez-la en privé, pas dans une issue : voir [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE). Bibliothèques utilisées, installées sur le Pi par `install.sh` (non incluses dans le dépôt) :
[alsa-lib](https://github.com/alsa-project/alsa-lib) (LGPL-2.1) ; [aiosendspin](https://github.com/Sendspin/aiosendspin)
(Apache-2.0) et ses dépendances, dont `cpace` (Apache-2.0), `noiseprotocol` (MIT), `aiohttp` et `zeroconf` ;
[FFmpeg](https://ffmpeg.org/) (paquet Debian, LGPL/GPL), pour les formats DLNA FLAC, MP3 et 16 bits, et pour AirPlay ;
[Snapcast](https://github.com/badaix/snapcast) (`snapserver`, paquet Debian, GPL-3.0), pour le serveur Snapcast intégré.
