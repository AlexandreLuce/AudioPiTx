# AudioPiTx : émetteur audio réseau VBAN, Sendspin, DLNA et Snapcast (Raspberry Pi + ADC I2S)

[![Release](https://img.shields.io/github/v/release/AlexandreLuce/AudioPiTx?label=version)](https://github.com/AlexandreLuce/AudioPiTx/releases/latest)
[![Contrôles](https://github.com/AlexandreLuce/AudioPiTx/actions/workflows/controles.yml/badge.svg?branch=main)](https://github.com/AlexandreLuce/AudioPiTx/actions/workflows/controles.yml)
[![Licence MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)
[![Documentation](https://img.shields.io/badge/documentation-wiki-2dd4bf)](https://github.com/AlexandreLuce/AudioPiTx/wiki)
![Raspberry Pi 2 à 5](https://img.shields.io/badge/Raspberry%20Pi-2%20%C2%B7%203%20%C2%B7%204%20%C2%B7%205-c51a4a?logo=raspberrypi&logoColor=white)
![Raspberry Pi OS trixie](https://img.shields.io/badge/Raspberry%20Pi%20OS-trixie%20%C2%B7%2032%20%2F%2064%20bits-a22846)
![Music Assistant](https://img.shields.io/badge/Music%20Assistant-VBAN%20%C2%B7%20Sendspin-18bcf2)
![DLNA / UPnP](https://img.shields.io/badge/DLNA%20%2F%20UPnP-WAV%20%C2%B7%20FLAC%20%C2%B7%20MP3-f472b6)
![Snapcast](https://img.shields.io/badge/Snapcast-multipi%C3%A8ce%20synchronis%C3%A9-fb923c)
![96 kHz / 24 bits](https://img.shields.io/badge/audio-96%20kHz%20%2F%2024%20bits-2dd4bf)

**Le couteau suisse de la diffusion analogique sur le réseau.** Un Raspberry Pi, une carte ADC à quelques euros, et
votre platine vinyle, votre lecteur CD, votre platine cassette ou votre TV deviennent une source écoutable partout
dans la maison : dans [Music Assistant](https://music-assistant.io/), sur les lecteurs DLNA, dans plusieurs pièces à la
fois avec Snapcast, dans le navigateur, sur le téléphone, dans un salon Discord. En haute résolution, réglée en direct, enregistrable et mesurable.

<p align="center">
  <img src="docs/img/interface-console.png" width="780" alt="AudioPiTx, onglet Console : gain d'entrée, vumètres d'entrée et de sortie sur de la musique, égaliseur paramétrique avec l'indicateur de niveau de chaque bande, égaliseur 10 bandes (plugin) avec ses indicateurs">
</p>

> **Version 0.9 (préversion).** AudioPiTx tourne au quotidien sur les Pi de test, mais n'a pas encore été essayé sur
> assez de configurations différentes (modèles de Pi, cartes ADC, réseaux, lecteurs) pour être déclaré prêt pour la
> production. **Vos essais nous aident** : [faites un retour](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose),
> même si tout a marché. La 1.0 viendra avec ces essais et la fin de la [feuille de route](TODO.md).

## Points forts

- 🔀 **Une entrée, tous les lecteurs, en même temps** : VBAN et Sendspin pour Music Assistant, DLNA pour les PC
  Windows, Volumio, amplis réseau et TV, Snapcast pour jouer au même instant dans toutes les pièces (serveur intégré
  au Pi ou serveur existant), écoute dans le navigateur et sur Android, diffusion Discord.
- 🎚️ **Haute résolution sans compromis** : jusqu'à 96 kHz / 24 bits, transmis sans conversion ; traitements en
  bypass, le son est **identique au bit près** à ce que fournit la carte, et le voyant **BitPerfect** le confirme.
- 📈 **Mesuré** : avec une WM8782, réponse plate à 0,7 dB près de 20 Hz à 19 kHz, THD de −90 dB, diaphonie de −88 dB,
  aucun paquet perdu ([bilan sonore](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782)) ; avec une PCM1802,
  THD de −92 à −99 dB de 1 à 4 kHz et gigue de 5 à 9 ps ([bilan sonore](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-PCM1802)).
- 🎛️ **Le son en main** : gain d'entrée et vumètres, puis, en plugins, égaliseur paramétrique 4 bandes (kill et
  bypass par bande), égaliseur graphique 10 bandes et **deux filtres résonants** en série (passe-bas, passe-haut,
  passe-bande, 12 ou 24 dB, jusqu'à +21,6 dB de résonance, un **kill** chacun), chacun avec trois préréglages et Rec,
  **délai analogique** à bande ou à BBD (tap tempo, répétitions jusqu'à l'auto-oscillation), **écho et réverbération**
  (ping-pong, cinq préréglages, traîne qui s'éteint d'elle-même au bypass) et une **sirène dub** jouable au pad, qui
  part dans les répétitions ; tout se règle en direct, sans clic, depuis le navigateur, le téléphone ou un
  **contrôleur MIDI** (balayage de filtre « DJ » sur un seul bouton).
- 🩺 **L'état des flux d'un coup d'œil** : en tête de la page, une pastille par flux, la **santé** des flux (incidents
  de la dernière minute) et la **qualité de la connexion** du Pi (signal Wi-Fi, temps de réponse de la box).
- 🧩 **Extensible** : enregistreur FLAC (sur la carte SD ou une clé USB), analyse audio (spectre, rapport signal/bruit, distorsion, ronflement,
  diaphonie), télécommande infrarouge (l'ampli s'allume quand le son arrive, entités Home Assistant), alerte vers
  Home Assistant, rubans LED WLED au rythme de la musique, Discord, émetteur Bluetooth (expérimental), accès à
  distance par un réseau privé ZeroTier… ou vos propres plugins, chacun dans un service isolé.
- 🌍 **En trois langues** : la page web s'affiche en français, en anglais ou en allemand.
- 🛟 **Robuste et sans entretien** : point d'accès Wi-Fi de secours si le Pi perd son réseau, service figé relancé tout
  seul, sauvegarde de la configuration en un fichier, environ 5 Mo écrits par jour sur la carte SD, services exposés
  sans droits.
- 🪶 **Léger** : moteur audio en C, environ 15 % d'un cœur d'un Raspberry Pi 2, égaliseur compris (VBAN : 4 % de plus) ; 2,7 ms de retard de
  capture.
- 🔌 **Simple à monter** : cinq fils, carte ADC reconnue automatiquement (WM8782 avec quartz ou PCM1802 sans quartz),
  un script d'installation.

## Formats pris en charge

| Étape                  | Formats                                                                                   |
|------------------------|-------------------------------------------------------------------------------------------|
| **Entrée**             | Niveau ligne, stéréo ; carte ADC I2S **WM8782** (48 ou 96 kHz) ou **PCM1802** (44,1, 48, 88,2 ou 96 kHz) ; 16 ou 24 bits |
| **VBAN**               | PCM 16 ou 24 bits, stéréo ou mono, paquets VBAN standard (UDP 6980)                       |
| **Sendspin**           | PCM 24 bits, liaison chiffrée (Music Assistant 2.11 et plus)                              |
| **DLNA / UPnP**        | **WAV** et **LPCM** natifs ou 16 bits, **FLAC** sans perte, **MP3** 320 kbit/s ; choix automatique du meilleur format pour chaque lecteur |
| **Snapcast**           | **FLAC** sans perte, PCM ou Opus, 24 bits ; lecteurs synchronisés (snapclient, appli Android, Snapweb, Home Assistant) |
| **Navigateur, Android**| PCM 24 bits                                                                               |
| **Enregistreur**       | **FLAC** (niveau 0 à 8) ou **WAV**, 24 bits ; carte SD ou clé USB (FAT32, exFAT, ext4)    |
| **Discord**            | Opus 48 kHz, 64 à 384 kbit/s, chiffrement de bout en bout DAVE                            |

## Comment ça marche

![Chaîne audio d'AudioPiTx : source au niveau ligne, carte ADC WM8782 ou PCM1802 reliée en I2S au Raspberry Pi 2 à 5 (moteur audio : gain, égaliseurs, effets, flux commun), puis VBAN (UDP 6980) et Sendspin (TCP 8928) vers Music Assistant, DLNA (TCP 8930) vers les lecteurs DLNA, Snapcast (TCP 1704) vers des lecteurs synchronisés, écoute dans le navigateur et l'appli Android, plugins (enregistreur, analyse, Discord)](docs/img/schema-chaine.svg)

## En images

<table>
  <tr valign="top">
    <td width="50%"><a href="docs/img/interface-flux.png"><img src="docs/img/apercu-flux.png" alt="Onglet Flux & réglages : chaîne audio, zones Source audio, Flux VBAN, Flux Sendspin et Flux DLNA"></a><br><b>Flux & réglages</b> : chaîne audio, chaque flux en marche ou à l'arrêt en un clic</td>
    <td width="50%"><img src="docs/img/plugin-analyse.png" alt="Page du plugin Analyse audio : niveaux, rapport signal/bruit, équilibre des canaux, spectre de la musique"><br><b>Analyse audio</b> : niveaux, spectre, rapport signal/bruit, ronflement</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/interface-plugins.png" alt="Onglet Plugins : Analyse audio, Égaliseur 10 bandes, Surface de contrôle MIDI et Enregistreur installés"><br><b>Plugins</b> : installés d'un clic, isolés, réglables depuis la page</td>
    <td><img src="docs/img/interface-statut.png" alt="Onglet Statut : une rangée par flux (VBAN, Sendspin, DLNA) et Raspberry Pi"><br><b>Statut</b> : débit, paquets, lecteurs à l'écoute, température</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/plugin-midi.png" alt="Page du plugin Surface de contrôle MIDI : dessin de l'Akai MPK mini avec la fonction de chaque bouton et de chaque pad"><br><b>Surface de contrôle MIDI</b> : un Akai MPK mini règle l'égaliseur et pilote l'enregistreur</td>
    <td><img src="docs/img/plugin-ir.png" alt="Page du plugin Télécommande infrarouge : préampli Rotel et lecteur CD Yamaha, séquences quand le son arrive et après un silence, derniers envois"><br><b>Télécommande infrarouge</b> : l'ampli s'allume quand le son arrive, entités Home Assistant</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/branchement-gpio.svg" alt="Branchement de la carte WM8782 sur le connecteur GPIO : VCC broche 2, GND broche 6, BCK broche 12, LRCK broche 35, DOUT broche 38"><br><b>Branchement</b> : cinq fils, mêmes broches sur tous les Pi</td>
    <td><a href="https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782"><img src="docs/img/bilan-wm8782.png" alt="Bilan sonore de la carte WM8782 : réponse en fréquence, bruit de fond, distorsion, diaphonie"></a><br><b>Mesuré</b> : bilan sonore complet de la WM8782</td>
  </tr>
</table>

<p align="center">
  <img src="https://raw.githubusercontent.com/AlexandreLuce/AudioPiTx-AndroidCompanion/main/docs/img/direct.png" width="220" alt="Appli Android Companion, onglet Direct : enregistreur en cours, vumètres d'entrée et de sortie, écoute sur le téléphone">
  <br><b>Appli Android <a href="https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion">AudioPiTx Companion</a></b> : tous vos émetteurs dans la poche
</p>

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
   DLNA ou Snapcast selon vos lecteurs.

Le pas à pas complet, avec les schémas : **[Démarrage rapide](https://github.com/AlexandreLuce/AudioPiTx/wiki/Démarrage-rapide)**.

## Documentation

Toute la documentation est dans le **[wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki)** :

| Partie        | Pages                                                                                     |
|---------------|-------------------------------------------------------------------------------------------|
| **Démarrer**  | [Démarrage rapide](https://github.com/AlexandreLuce/AudioPiTx/wiki/Démarrage-rapide) · [Matériel](https://github.com/AlexandreLuce/AudioPiTx/wiki/Matériel) (Pi, cartes ADC, comparatif) · [Branchement WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-WM8782) · [Branchement PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-PCM1802) · [Branchement infrarouge](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-infrarouge) · [Installation et mise à jour](https://github.com/AlexandreLuce/AudioPiTx/wiki/Installation-et-mise-à-jour) |
| **Utiliser**  | [Page web](https://github.com/AlexandreLuce/AudioPiTx/wiki/Page-web) (console, écoute, onglets) · [Wi-Fi](https://github.com/AlexandreLuce/AudioPiTx/wiki/WiFi) (point d'accès de secours) · [Sauvegarde et entretien](https://github.com/AlexandreLuce/AudioPiTx/wiki/Sauvegarde-et-entretien) (carte SD) · [Sécurité](https://github.com/AlexandreLuce/AudioPiTx/wiki/Sécurité) · [Appli Android](https://github.com/AlexandreLuce/AudioPiTx/wiki/Appli-Android) |
| **Flux**      | [VBAN](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-VBAN) et [Sendspin](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-Sendspin) (Music Assistant) · [DLNA](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-DLNA) (formats, retards, lecteurs testés) · [Snapcast](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-Snapcast) (multipièce synchronisé) |
| **Plugins**   | [Présentation](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugins) · [Alerte de signal](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Alerte-de-signal) · [Enregistreur](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Enregistreur) · [Analyse audio](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Analyse-audio) · [Égaliseur paramétrique](https://github.com/AlexandreLuce/AudioPiTx/wiki/Égaliseur) · [Égaliseur 10 bandes](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Égaliseur-10-bandes) · [Filtre résonant](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Filtre-résonant) · [Délai analogique](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Délai-analogique) · [Écho et réverbération](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Écho-et-réverbération) · [Sirène dub](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Sirène-dub) · [Surface de contrôle MIDI](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Surface-de-contrôle-MIDI) · [Télécommande infrarouge](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Télécommande-infrarouge) · [Discord](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Discord) · [WLED Audio Sync](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-WLED-Audio-Sync) · [Émetteur Bluetooth](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Émetteur-Bluetooth) · [Accès à distance ZeroTier](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Accès-à-distance-ZeroTier) · [Écrire un plugin](https://github.com/AlexandreLuce/AudioPiTx/wiki/Écrire-un-plugin) |
| **Aide**      | [Dépannage](https://github.com/AlexandreLuce/AudioPiTx/wiki/Dépannage) · [Questions fréquentes](https://github.com/AlexandreLuce/AudioPiTx/wiki/Questions-fréquentes) · [Glossaire](https://github.com/AlexandreLuce/AudioPiTx/wiki/Glossaire) |
| **Projet**    | [Mesures](https://github.com/AlexandreLuce/AudioPiTx/wiki/Mesures) (bilans [WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782) et [PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-PCM1802)) · [Fonctionnement interne](https://github.com/AlexandreLuce/AudioPiTx/wiki/Fonctionnement-interne) (services, API) · [Participer](https://github.com/AlexandreLuce/AudioPiTx/wiki/Participer) · [Feuille de route](TODO.md) |

## Matériel compatible

| Raspberry Pi                                      | WM8782 avec quartz | PCM1802 sans quartz |
|---------------------------------------------------|:------------------:|:-------------------:|
| Pi 2, Pi 3, Pi 4, Pi 400, Zero 2 W, CM3, CM4      | ✅                 | ✅                  |
| Pi 5, Pi 500, CM5                                 | ✅                 | ❌                  |

Essayé : Pi 2 avec PCM1802, Pi 3 avec WM8782. Les autres combinaisons suivent le même principe, mais n'ont pas encore
été essayées : [dites-nous](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose) si elles marchent chez vous.

## In English

AudioPiTx turns a Raspberry Pi (2, 3, 4 or 5) with an I2S ADC board (WM8782 with crystal, or crystal-less PCM1802
clocked by the Pi on Pi 2 to 4; detected automatically) into a **network line input** (turntable, preamp, CD
player, tape deck, TV audio) for [Music Assistant](https://music-assistant.io/) and Home Assistant, and for any
DLNA/UPnP player. It streams the analog input at up to **96 kHz / 24-bit**, bit-perfect when the EQ is bypassed, over:
- **VBAN** (UDP, standard VBAN packets, for Music Assistant's *VBAN Receiver* provider);
- **Sendspin** (Music Assistant's native protocol, as an encrypted Live Input);
- **DLNA/UPnP** (built-in media server, or pushed from the web page to Windows Media Player, Volumio, network
  amplifiers and smart TVs as WAV, LPCM, FLAC or MP3; latency down to 0.1 s on Volumio);
- **Snapcast** (synchronized multi-room playback: built-in snapserver on the Pi, or feeding an existing Snapcast
  server through a TCP source; lossless FLAC, bit-perfect, ADC clock drift compensated; per-client volume and latency
  from the web page).

Audio goes through an **input gain** and, as plugins, a 4-band **parametric equalizer**, a **10-band graphic
equalizer**, two **resonant filters** in series (low-pass, high-pass, band-pass, 12 or 24 dB/octave, each with a kill,
MIDI "DJ" sweep), a tape or BBD **analog delay**, **echo and reverb** and a playable **dub siren**; a
**BitPerfect** indicator lights up when the output is bit-identical to the ADC. A built-in web interface (in French) shows level meters, lets you **listen in the browser**, turns each
stream on and off, manages Wi-Fi with a **fallback access point**, backs up the configuration and installs sandboxed
**plugins**: WAV/FLAC recorder, audio analyzer (SNR, THD, FFT, mains hum, crosstalk), Home Assistant webhook, WLED Audio Sync for LED strips, Discord
voice channel bot, MIDI control surface (Akai MPK mini), infrared remote (turns the amplifier on when sound
arrives and off after silence, 14 brands built in, Home Assistant entities over MQTT), remote access through a
private ZeroTier network, or your own. An Android app,
[AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion), controls all emitters from a
phone. The emitter is written in C (about 15 % of one Raspberry Pi 2 core); `install.sh` sets up everything on
Raspberry Pi OS Lite trixie, 32 or 64-bit. Measured with a WM8782 board: flat within 0.7 dB from 20 Hz to 19 kHz,
−90 dB THD, −88 dB crosstalk ([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782), in
French); with a PCM1802 board: −92 to −99 dB THD from 1 to 4 kHz, 5 to 9 ps of jitter
([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-PCM1802)). Documentation (in French): see the [wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki).

**Status: 0.9 (pre-release).** It runs daily on the test Pis but has not yet been tried on enough setups to be
called production-ready; reports from other Pi models, ADC boards and players are welcome
([issues](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose)). Version 1.0 will follow those tests and
the end of the [roadmap](TODO.md).

## Participer

Essais sur votre matériel, problèmes, idées, plugins : voir
[Participer](https://github.com/AlexandreLuce/AudioPiTx/wiki/Participer). La suite du projet est dans la
[feuille de route](TODO.md).

## Licence

[MIT](LICENSE). Bibliothèques utilisées, installées sur le Pi par `install.sh` (non incluses dans le dépôt) :
[alsa-lib](https://github.com/alsa-project/alsa-lib) (LGPL-2.1) ; [aiosendspin](https://github.com/Sendspin/aiosendspin)
(Apache-2.0) et ses dépendances, dont `cpace` (Apache-2.0), `noiseprotocol` (MIT), `aiohttp` et `zeroconf` ;
[FFmpeg](https://ffmpeg.org/) (paquet Debian, LGPL/GPL), pour les formats DLNA FLAC, MP3 et 16 bits ;
[Snapcast](https://github.com/badaix/snapcast) (`snapserver`, paquet Debian, GPL-3.0), pour le serveur Snapcast intégré.
