# AudioPiTx : émetteur audio réseau VBAN, Sendspin, DLNA, Snapcast et AirPlay (Raspberry Pi + ADC I2S)

[![Release](https://img.shields.io/github/v/release/AlexandreLuce/AudioPiTx?label=version)](https://github.com/AlexandreLuce/AudioPiTx/releases/latest)
[![Contrôles](https://github.com/AlexandreLuce/AudioPiTx/actions/workflows/controles.yml/badge.svg?branch=main)](https://github.com/AlexandreLuce/AudioPiTx/actions/workflows/controles.yml)
[![Licence MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)
[![Documentation](https://img.shields.io/badge/documentation-wiki-2dd4bf)](https://github.com/AlexandreLuce/AudioPiTx/wiki)
![Raspberry Pi 2 à 5](https://img.shields.io/badge/Raspberry%20Pi-2%20%C2%B7%203%20%C2%B7%204%20%C2%B7%205-c51a4a?logo=raspberrypi&logoColor=white)
![Raspberry Pi OS trixie](https://img.shields.io/badge/Raspberry%20Pi%20OS-trixie%20%C2%B7%2032%20%2F%2064%20bits-a22846)
![Music Assistant](https://img.shields.io/badge/Music%20Assistant-VBAN%20%C2%B7%20Sendspin-18bcf2)
![DLNA / UPnP](https://img.shields.io/badge/DLNA%20%2F%20UPnP-WAV%20%C2%B7%20FLAC%20%C2%B7%20MP3-f472b6)
![Snapcast](https://img.shields.io/badge/Snapcast-multipi%C3%A8ce%20synchronis%C3%A9-fb923c)
![AirPlay](https://img.shields.io/badge/AirPlay-exp%C3%A9rimental-a3e635)
![96 kHz / 24 bits](https://img.shields.io/badge/audio-96%20kHz%20%2F%2024%20bits-2dd4bf)

**Le couteau suisse de la diffusion analogique sur le réseau.** Un Raspberry Pi, une carte ADC à quelques euros, et
votre platine vinyle, votre lecteur CD, votre platine cassette ou votre TV deviennent une source écoutable partout
dans la maison : dans [Music Assistant](https://music-assistant.io/), sur les lecteurs DLNA, dans plusieurs pièces à la
fois avec Snapcast, dans le navigateur, sur le téléphone, dans un salon Discord. En haute résolution, réglée en direct, enregistrable et mesurable.

<p align="center">
  <img src="docs/img/interface-console.png" width="780" alt="AudioPiTx, onglet Console : enregistreur, gain d'entrée, vumètres d'entrée et de sortie, gain général, égaliseur paramétrique et égaliseur 10 bandes avec l'indicateur de niveau de chaque bande, puis filtre, sirène, délai et écho repliés">
</p>

> **Version 0.9 (préversion).** AudioPiTx tourne au quotidien sur les Pi de test, mais n'a pas encore été essayé sur
> assez de configurations différentes (modèles de Pi, cartes ADC, réseaux, lecteurs) pour être déclaré prêt pour la
> production. **Vos essais nous aident** : [faites un retour](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose),
> même si tout a marché. La 1.0 viendra avec ces essais et la fin de la [feuille de route](TODO.md).

## Points forts

*[Highlights in English](#highlights) · [Highlights auf Deutsch](#highlights-auf-deutsch)*

- 🔀 **Une entrée, tous les lecteurs, en même temps** : VBAN et Sendspin pour Music Assistant, DLNA pour les PC
  Windows, Volumio, les amplis réseau et les TV, Snapcast pour jouer au même instant dans toutes les pièces (serveur
  intégré au Pi ou serveur existant), AirPlay (expérimental) pour les enceintes et amplis compatibles, écoute dans le
  navigateur et sur Android.
- 🎚️ **Haute résolution sans compromis** : jusqu'à 96 kHz / 24 bits, sans conversion. Sans traitement, le son est
  **identique au bit près** à ce que fournit la carte ADC : le voyant **BitPerfect** le confirme.
- 📈 **Mesuré** : avec une WM8782, réponse plate à 0,7 dB près de 20 Hz à 19 kHz, THD de −90 dB, diaphonie de −88 dB
  ([bilan sonore](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782)) ; avec une PCM1802, THD de −92 à
  −99 dB de 1 à 4 kHz, gigue de 5 à 9 ps ([bilan sonore](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-PCM1802)).
- 🎛️ **Le son en main** : gain d'entrée, gain de sortie et vumètres, puis, en plugins :
  - **égaliseurs** paramétrique 4 bandes et graphique 10 bandes, que l'égaliseur automatique règle d'après le son
    (expérimental) ;
  - **deux filtres résonants** en série (passe-bas, passe-haut ou passe-bande, 12 ou 24 dB par octave) ;
  - **délai analogique** à bande ou à BBD, **écho et réverbération**, **sirène dub** et **sons 8 bits** jouables en direct ;
  - **table de mixage** : départs et retours d'effets pour l'entrée son et la sirène ;
  - **correction RIAA** pour une platine vinyle branchée sans préampli phono.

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

<details>
<summary><b id="highlights">🇬🇧 Highlights</b></summary>

- 🔀 **One input, every player, at the same time**: VBAN and Sendspin for Music Assistant, DLNA for Windows PCs,
  Volumio, network amplifiers and TVs, Snapcast for synchronized playback in every room (server built into the Pi or
  an existing one), AirPlay (experimental) for compatible speakers and amplifiers, listening in the browser and on
  Android.
- 🎚️ **High resolution, no compromise**: up to 96 kHz / 24-bit, with no conversion. With no processing, the sound is
  **bit-identical** to what the ADC board delivers, and the **BitPerfect** indicator confirms it.
- 📈 **Measured**: with a WM8782, flat within 0.7 dB from 20 Hz to 19 kHz, −90 dB THD, −88 dB crosstalk
  ([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-WM8782-report)); with a PCM1802, −92 to
  −99 dB THD from 1 to 4 kHz, 5 to 9 ps of jitter
  ([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-PCM1802-report)).
- 🎛️ **Hands on the sound**: input gain, output gain and level meters, then, as plugins:
  - 4-band parametric and 10-band graphic **equalizers**, the latter set from the sound itself by the automatic
    equalizer (experimental);
  - **two resonant filters** in series (low-pass, high-pass or band-pass, 12 or 24 dB per octave);
  - tape or BBD **analog-style delay**, **echo and reverb**, and a **dub siren** and **8-bit sounds** you can play live;
  - **mixer**: effect sends and returns for the audio input and the siren;
  - **RIAA equalization** for a turntable connected without a phono preamp.

  Everything can be adjusted click-free while listening and recalled from presets, from the browser, the phone or a
  **MIDI controller**.
- 🧩 **Extensible**: FLAC or WAV recorder (SD card or USB drive), audio analyzer (spectrum, noise, distortion, hum),
  infrared remote (the amplifier turns on when sound arrives), Home Assistant alerts and entities, WLED LED strips
  moving to the music, Discord voice channel, Bluetooth transmitter, remote access through ZeroTier…
  or your own plugins, each in an isolated service.
- 🩺 **The Pi's status at a glance**: one badge per enabled stream, the incidents of the last minute and the connection
  quality, at the top of the page.
- 🌍 **In three languages**: the web page and the documentation are available in English, French and German.
- 📱 **In your pocket**: the [AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion) Android
  app plays and controls all your transmitters.
- 🛟 **Robust and maintenance-free**: fallback Wi-Fi access point if the Pi loses its network, frozen services restarted
  automatically, configuration backed up in a single file, about 5 MB written to the SD card per day.
- 🔒 **Secure**: signed updates, installed in one click, with a way back to the previous version; optional password for
  the web page; network streams run without administrator rights.
- 🪶 **Lightweight**: audio engine written in C, about 15 % of one Raspberry Pi 2 core, equalizer included (4 % more for
  VBAN); sound captured in 2.7 ms blocks.
- 🔌 **Easy to build**: five wires (six for a PCM1802), ADC board detected automatically, one install script.

</details>

<details>
<summary><b id="highlights-auf-deutsch">🇩🇪 Highlights auf Deutsch</b></summary>

- 🔀 **Ein Eingang, alle Player, gleichzeitig**: VBAN und Sendspin für Music Assistant, DLNA für Windows-PCs, Volumio,
  Netzwerkverstärker und Fernseher, Snapcast für synchrone Wiedergabe in allen Räumen (Server auf dem Pi oder ein
  vorhandener), AirPlay (experimentell) für kompatible Lautsprecher und Verstärker, Mithören im Browser und unter
  Android.
- 🎚️ **Hohe Auflösung ohne Kompromisse**: bis zu 96 kHz / 24 Bit, ohne Umwandlung. Ohne Klangbearbeitung ist der Ton
  **bitgenau identisch** mit dem, was die ADC-Karte liefert; die Anzeige **BitPerfect** bestätigt es.
- 📈 **Gemessen**: mit einem WM8782 linear auf 0,7 dB genau von 20 Hz bis 19 kHz, THD −90 dB, Übersprechen −88 dB
  ([Messbericht](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-WM8782-Bericht)); mit einem PCM1802
  THD −92 bis −99 dB von 1 bis 4 kHz, Jitter 5 bis 9 ps
  ([Messbericht](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-PCM1802-Bericht)).
- 🎛️ **Der Klang in Ihrer Hand**: Eingangspegel, Ausgangspegel und Pegelanzeigen, dazu als Plugins:
  - parametrischer 4-Band- und grafischer 10-Band-**Equalizer**; den zweiten stellt der automatische Equalizer nach dem
    Klang ein (experimentell);
  - **zwei resonante Filter** in Reihe (Tiefpass, Hochpass oder Bandpass, 12 oder 24 dB pro Oktave);
  - **Delay im Analogstil** (Band oder BBD), **Echo und Hall** sowie live spielbar eine **Dub-Sirene** und **8-Bit-Klänge**;
  - **Mixer**: Effekt-Sends und -Returns für Audioeingang und Sirene;
  - **RIAA-Entzerrung** für einen Plattenspieler ohne Phono-Vorverstärker.

  Alles lässt sich beim Hören knackfrei einstellen und über Presets abrufen: im Browser, auf dem Smartphone oder mit
  einem **MIDI-Controller**.
- 🧩 **Erweiterbar**: FLAC- oder WAV-Rekorder (SD-Karte oder USB-Stick), Audioanalyse (Spektrum, Rauschen, Verzerrung,
  Brummen), Infrarot-Fernbedienung (der Verstärker schaltet sich ein, sobald Ton anliegt), Meldungen und Entitäten für
  Home Assistant, WLED-LED-Streifen im Takt der Musik, Discord-Sprachkanal, Bluetooth-Sender,
  Fernzugriff über ZeroTier… oder Ihre eigenen Plugins, jedes in einem isolierten Dienst.
- 🩺 **Der Zustand des Pi auf einen Blick**: eine Anzeige pro Stream, die Störungen der letzten Minute und die Qualität
  der Verbindung, oben auf der Seite.
- 🌍 **In drei Sprachen**: Webseite und Dokumentation gibt es auf Deutsch, Englisch und Französisch.
- 📱 **Für die Hosentasche**: Die Android-App
  [AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion) spielt und steuert alle Ihre Sender.
- 🛟 **Robust und wartungsfrei**: WLAN-Notfall-Zugangspunkt, wenn der Pi sein Netzwerk verliert, automatischer Neustart
  hängender Dienste, Sicherung der Konfiguration in einer Datei, etwa 5 MB Schreibvolumen pro Tag auf der SD-Karte.
- 🔒 **Sicher**: signierte Updates, mit einem Klick installiert, mit Rückkehr zur vorherigen Version; auf Wunsch
  Passwortschutz für die Webseite; die Netzwerk-Streams laufen ohne Administratorrechte.
- 🪶 **Sparsam**: Audio-Engine in C, etwa 15 % eines Kerns eines Raspberry Pi 2, Equalizer inbegriffen (4 % mehr für
  VBAN); Tonaufnahme in Blöcken von 2,7 ms.
- 🔌 **Einfach aufzubauen**: fünf Drähte (sechs für einen PCM1802), automatisch erkannte ADC-Karte, ein
  Installationsskript.

</details>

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

## Comment ça marche

![Chaîne audio d'AudioPiTx : source au niveau ligne, carte ADC WM8782 ou PCM1802 reliée en I2S au Raspberry Pi 2 à 5 (moteur audio : gain, égaliseurs, effets, flux commun), puis VBAN (UDP 6980) et Sendspin (TCP 8928) vers Music Assistant, DLNA (TCP 8930) vers les lecteurs DLNA, Snapcast (TCP 1704) vers des lecteurs synchronisés, AirPlay vers les enceintes et amplis compatibles, écoute dans le navigateur et l'appli Android, plugins (enregistreur, analyse, Discord)](docs/img/schema-chaine.svg)

## En images

<table>
  <tr valign="top">
    <td width="50%"><a href="docs/img/interface-flux.png"><img src="docs/img/apercu-flux.png" alt="Onglet Flux & réglages : chaîne audio, zones Source audio, Flux VBAN, Flux Sendspin, Flux DLNA, Flux Snapcast et Flux AirPlay"></a><br><b>Flux & réglages</b> : chaîne audio, chaque flux en marche ou à l'arrêt en un clic</td>
    <td width="50%"><img src="docs/img/plugin-analyse.png" alt="Page du plugin Analyse audio : niveaux, rapport signal/bruit, équilibre des canaux, spectre de la musique"><br><b>Analyse audio</b> : niveaux, spectre, rapport signal/bruit, ronflement</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/interface-plugins.png" alt="Onglet Plugins : plugins illustrés et rangés par catégorie (Correction et égalisation, Effets pour le direct), et la carte dépliée d'Écho et réverbération"><br><b>Plugins</b> : installés d'un clic, isolés, réglables depuis la page</td>
    <td><img src="docs/img/interface-statut.png" alt="Onglet Statut : flux VBAN et DLNA en marche, Raspberry Pi, derniers événements"><br><b>Statut</b> : débit, paquets, lecteurs à l'écoute, température, derniers événements du Pi</td>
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
   DLNA, Snapcast ou AirPlay selon vos lecteurs.

Le pas à pas complet, avec les schémas : **[Démarrage rapide](https://github.com/AlexandreLuce/AudioPiTx/wiki/Démarrage-rapide)**.

## Documentation

Toute la documentation est dans le **[wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki)**, aussi [in English](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Home) et
[auf Deutsch](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Startseite) :

| Partie        | Pages                                                                                     |
|---------------|-------------------------------------------------------------------------------------------|
| **Démarrer**  | [Démarrage rapide](https://github.com/AlexandreLuce/AudioPiTx/wiki/Démarrage-rapide) · [Matériel](https://github.com/AlexandreLuce/AudioPiTx/wiki/Matériel) (Pi, cartes ADC, comparatif) · [Branchement WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-WM8782) · [Branchement PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-PCM1802) · [Branchement infrarouge](https://github.com/AlexandreLuce/AudioPiTx/wiki/Branchement-infrarouge) · [Installation et mise à jour](https://github.com/AlexandreLuce/AudioPiTx/wiki/Installation-et-mise-à-jour) |
| **Utiliser**  | [Page web](https://github.com/AlexandreLuce/AudioPiTx/wiki/Page-web) (console, écoute, onglets) · [Wi-Fi](https://github.com/AlexandreLuce/AudioPiTx/wiki/WiFi) (point d'accès de secours) · [Sauvegarde et entretien](https://github.com/AlexandreLuce/AudioPiTx/wiki/Sauvegarde-et-entretien) (carte SD) · [Sécurité](https://github.com/AlexandreLuce/AudioPiTx/wiki/Sécurité) · [Appli Android](https://github.com/AlexandreLuce/AudioPiTx/wiki/Appli-Android) |
| **Flux**      | [VBAN](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-VBAN) et [Sendspin](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-Sendspin) (Music Assistant) · [DLNA](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-DLNA) (formats, retards, lecteurs testés) · [Snapcast](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-Snapcast) (multipièce synchronisé) · [AirPlay](https://github.com/AlexandreLuce/AudioPiTx/wiki/Flux-AirPlay) (expérimental) |
| **Plugins**   | [Présentation](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugins) · [Alerte de signal](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Alerte-de-signal) · [Enregistreur](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Enregistreur) · [Analyse audio](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Analyse-audio) · [Égaliseur paramétrique](https://github.com/AlexandreLuce/AudioPiTx/wiki/Égaliseur) · [Égaliseur 10 bandes](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Égaliseur-10-bandes) · [Filtre résonant](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Filtre-résonant) · [Délai analogique](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Délai-analogique) · [Écho et réverbération](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Écho-et-réverbération) · [Platine vinyle](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Platine-vinyle) · [Sirène dub](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Sirène-dub) · [Mixage](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Mixage) · [Surface de contrôle MIDI](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Surface-de-contrôle-MIDI) · [Télécommande infrarouge](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Télécommande-infrarouge) · [Discord](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Discord) · [WLED Audio Sync](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-WLED-Audio-Sync) · [Émetteur Bluetooth](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Émetteur-Bluetooth) · [Accès à distance ZeroTier](https://github.com/AlexandreLuce/AudioPiTx/wiki/Plugin-Accès-à-distance-ZeroTier) · [Écrire un plugin](https://github.com/AlexandreLuce/AudioPiTx/wiki/Écrire-un-plugin) |
| **Aide**      | [Dépannage](https://github.com/AlexandreLuce/AudioPiTx/wiki/Dépannage) · [Questions fréquentes](https://github.com/AlexandreLuce/AudioPiTx/wiki/Questions-fréquentes) · [Glossaire](https://github.com/AlexandreLuce/AudioPiTx/wiki/Glossaire) |
| **Projet**    | [Mesures](https://github.com/AlexandreLuce/AudioPiTx/wiki/Mesures) (bilans [WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782) et [PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-PCM1802)) · [Fonctionnement interne](https://github.com/AlexandreLuce/AudioPiTx/wiki/Fonctionnement-interne) (services, API) · [Participer](https://github.com/AlexandreLuce/AudioPiTx/wiki/Participer) · [Feuille de route](TODO.md) |

## Matériel compatible

| Raspberry Pi                                      | WM8782 avec quartz | PCM1802 sans quartz |
|---------------------------------------------------|:------------------:|:-------------------:|
| Pi 2, Pi 3, Pi 4, Pi 400, Zero 2 W, CM3, CM4      | ✅                 | ✅                  |
| Pi 5, Pi 500, CM5                                 | ✅                 | ❌                  |

Essayé : Pi 2 avec PCM1802, Pi 3 avec WM8782 et PCM1802. Les autres combinaisons suivent le même principe, mais n'ont pas encore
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
  from the web page);
- **AirPlay** (experimental: AirPlay 1, 44.1 kHz / 16-bit lossless, several devices in sync; HomePod and recent Apple TV
  are not supported yet).

Audio goes through an **input gain** and, as plugins, a 4-band **parametric equalizer**, a **10-band graphic
equalizer**, two **resonant filters** in series (low-pass, high-pass, band-pass, 12 or 24 dB/octave, each with a kill,
MIDI "DJ" sweep), a tape or BBD **analog delay**, **echo and reverb**, a playable **dub siren** with **8-bit sounds**, a **mixer** (effect sends and returns)
and **RIAA equalization** for a turntable; a
**BitPerfect** indicator lights up when the output is bit-identical to the ADC. A built-in web interface (in English, French or German) shows level meters, lets you **listen in the browser**, turns each
stream on and off, manages Wi-Fi with a **fallback access point**, backs up the configuration and installs sandboxed
**plugins**: WAV/FLAC recorder, audio analyzer (SNR, THD, FFT, mains hum, crosstalk), Home Assistant webhook, WLED Audio Sync for LED strips, Discord
voice channel bot, MIDI control surface (Akai MPK mini), infrared remote (turns the amplifier on when sound
arrives and off after silence, 14 brands built in, Home Assistant entities over MQTT), remote access through a
private ZeroTier network, or your own. An Android app,
[AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion), controls all emitters from a
phone. The emitter is written in C (about 15 % of one Raspberry Pi 2 core); `install.sh` sets up everything on
Raspberry Pi OS Lite trixie, 32 or 64-bit. Measured with a WM8782 board: flat within 0.7 dB from 20 Hz to 19 kHz,
−90 dB THD, −88 dB crosstalk ([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-WM8782-report)); with a PCM1802 board: −92 to −99 dB THD from 1 to 4 kHz, 5 to 9 ps of jitter
([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-PCM1802-report)). Documentation: see the
[wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Home).

**Status: 0.9 (pre-release).** It runs daily on the test Pis but has not yet been tried on enough setups to be
called production-ready; reports from other Pi models, ADC boards and players are welcome
([issues](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose)). Version 1.0 will follow those tests and
the end of the [roadmap](TODO.md).

## Participer

Essais sur votre matériel, problèmes, idées, plugins : voir
[Participer](https://github.com/AlexandreLuce/AudioPiTx/wiki/Participer). La suite du projet est dans la
[feuille de route](TODO.md).

Une faille de sécurité ? Signalez-la en privé, pas dans une issue : voir [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE). Bibliothèques utilisées, installées sur le Pi par `install.sh` (non incluses dans le dépôt) :
[alsa-lib](https://github.com/alsa-project/alsa-lib) (LGPL-2.1) ; [aiosendspin](https://github.com/Sendspin/aiosendspin)
(Apache-2.0) et ses dépendances, dont `cpace` (Apache-2.0), `noiseprotocol` (MIT), `aiohttp` et `zeroconf` ;
[FFmpeg](https://ffmpeg.org/) (paquet Debian, LGPL/GPL), pour les formats DLNA FLAC, MP3 et 16 bits, et pour AirPlay ;
[Snapcast](https://github.com/badaix/snapcast) (`snapserver`, paquet Debian, GPL-3.0), pour le serveur Snapcast intégré.
