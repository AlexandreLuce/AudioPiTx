# AudioPiTx : émetteur audio réseau VBAN, Sendspin et DLNA (Raspberry Pi + ADC I2S)

[![Release](https://img.shields.io/github/v/release/AlexandreLuce/AudioPiTx?label=version)](https://github.com/AlexandreLuce/AudioPiTx/releases/latest)
[![Licence MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)
![Raspberry Pi 2 à 5](https://img.shields.io/badge/Raspberry%20Pi-2%20%C2%B7%203%20%C2%B7%204%20%C2%B7%205-c51a4a?logo=raspberrypi&logoColor=white)
![Raspberry Pi OS trixie](https://img.shields.io/badge/Raspberry%20Pi%20OS-trixie%20%C2%B7%2032%20%2F%2064%20bits-a22846)
![Music Assistant](https://img.shields.io/badge/Music%20Assistant-VBAN%20%C2%B7%20Sendspin-18bcf2)
![DLNA / UPnP](https://img.shields.io/badge/DLNA%20%2F%20UPnP-WAV%20%C2%B7%20FLAC%20%C2%B7%20MP3-f472b6)
![96 kHz / 24 bits](https://img.shields.io/badge/audio-96%20kHz%20%2F%2024%20bits-2dd4bf)

**Statut : version 0.9 (préversion).** AudioPiTx tourne au quotidien sur les Pi de test, mais n'a pas encore été
essayé sur assez de configurations différentes (modèles de Pi, cartes ADC, réseaux, lecteurs) pour être déclaré prêt
pour la production. Vos retours sont les bienvenus ([issues](https://github.com/AlexandreLuce/AudioPiTx/issues)) :
modèle de Pi, carte ADC, ce qui marche et ce qui ne marche pas. La version 1.0 viendra avec ces essais et la fin de
la feuille de route.

**Feuille de route** : les prochains chantiers (usure de la carte SD, mesures des cartes PCM1802 et WM8782, Snapcast,
plugins filtre résonant et émetteur infrarouge, wiki, stockage USB pour l'Enregistreur) sont dans [TODO.md](TODO.md).

**AudioPiTx** transforme un Raspberry Pi (**2, 3, 4 ou 5**, sous Raspberry Pi OS **trixie** 32 ou 64 bits)
équipé d'une carte ADC I2S **WM8782** (avec quartz) ou **PCM1802** (sans quartz : le Pi lui fournit son horloge),
reconnue automatiquement, en **entrée ligne réseau** pour **Music Assistant** : une platine, un préampli ou un lecteur CD branché
au Pi devient une source écoutable sur tous les lecteurs de la maison, avec ou sans Music Assistant.

- **Trois flux, utilisables ensemble** : **VBAN** (UDP, plugin *VBAN Receiver* de Music Assistant),
  **Sendspin** (protocole natif de Music Assistant 2.11+ : le Pi y apparaît comme entrée ligne, liaison chiffrée)
  et **DLNA** (serveur de médias et envoi direct vers les lecteurs DLNA/UPnP : PC Windows, Volumio, amplis réseau).
- **Haute résolution** : 96 kHz / 24 bits stéréo (ou 48 kHz, 16 bits), transmis sans conversion.
- **Gain d'entrée** (−24 à +12 dB) pour adapter le niveau de la source, et **égaliseur paramétrique 4 bandes** : gain,
  fréquence et largeur par bande, *kill* et bypass par bande, indicateur de niveau par bande, gain général, bypass au bit
  près ; réglages en direct, sans clic. En plugin : **égaliseur graphique 10 bandes**, ajouté à la console.
- **Page web** (port 80) : vumètres d'entrée et de sortie, **écoute du flux dans le navigateur**,
  marche / arrêt et réglages de chaque flux, statut, redémarrage et extinction propre du Pi.
- **Appli Android** : [AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion) pilote
  tous les émetteurs depuis un téléphone (vumètres, écoute, enregistreur, égaliseurs au doigt, 10 bandes compris, VBAN, Sendspin, DLNA, plugins),
  sans rien installer sur les Pi.
- **Wi-Fi** (Pi 3, 4, 5) : réseaux gérés depuis la page, **point d'accès de secours** quand le Pi n'a plus de
  réseau ; **sauvegarde de la configuration** dans un fichier, restaurable sur un autre Pi.
- **Plugins** : fonctions ajoutées depuis la page web, aucune installée d'office (alerte quand le son arrive,
  enregistreur WAV ou FLAC, **analyse audio** : spectre, rapport signal/bruit, ronflement secteur, diaphonie…,
  diffusion dans un salon vocal Discord, **surface de contrôle MIDI** : un Akai MPK mini règle l'égaliseur et
  pilote l'enregistreur, ou les vôtres), chacune dans un service isolé qui reçoit une copie du son.
- **Léger** : émetteur en C, environ 15 % d'un cœur du Pi 2, égaliseur compris.

> **In English:** AudioPiTx turns a Raspberry Pi (2, 3, 4 or 5) with an I2S ADC board (WM8782 with crystal, or PCM1802
> without crystal, clocked by the Pi on Pi 2 to 4; detected automatically) into a **network line input**
> (turntable, preamp, CD player, tape deck, TV audio) for [Music Assistant](https://music-assistant.io/) and
> Home Assistant, and for any DLNA/UPnP player. It streams the analog input at up to **96 kHz / 24-bit** over:
> - **VBAN** (UDP, standard VBAN packets, for Music Assistant's *VBAN Receiver* provider);
> - **Sendspin** (Music Assistant's native protocol, as an encrypted Live Input);
> - **DLNA/UPnP** (built-in media server, or pushed from the web page to Windows Media Player, Volumio, network
>   amplifiers and smart TVs as WAV, LPCM, FLAC or MP3; latency down to 0.1 s on Volumio).
>
> Audio goes through an **input gain** (−24 to +12 dB), a 4-band **parametric equalizer** (per-band kill, bypass and
> level meter) and, as a plugin, a **10-band graphic equalizer** with its own bypass. A built-in web interface (in
> French) shows input and output **level meters**, lets you **listen to the stream in the browser** (~0.25 s
> latency), turns each stream on and off, and installs and manages sandboxed **plugins** (signal-triggered
> webhook for Home Assistant, 10-band graphic equalizer, WAV/FLAC recorder, audio analyzer (RMS/peak, SNR, clipping, L/R balance, DC offset,
> FFT spectrum, mains hum, crosstalk), Discord voice channel bot, MIDI control surface (a USB controller such as
> an Akai MPK mini drives the equalizer and the recorder), or your own: a `plugin.json` manifest plus a program that receives a
> copy of the audio). On Wi-Fi models it manages networks from the page and opens a **fallback access point**
> when the Pi loses its network; the whole configuration can be **exported and restored** on another Pi.
> An Android companion app, [AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion),
> controls all emitters from a phone through the same web API. An optional password protects the page and the plugin
> pages; the page only answers to the Pi's IP address or host name (DNS rebinding protection), and every network-facing
> service except the web server runs as an unprivileged systemd user.
> The emitter is written in C (about 15 % of one Raspberry Pi 2 core, 2.7 ms capture
> latency); the web server and the Sendspin and DLNA bridges are in Python; `install.sh` sets up everything on
> Raspberry Pi OS Lite trixie, 32 or 64-bit (Raspberry Pi 2, 3, 4, 5, 400, 500, Zero 2 W, CM3 to CM5).
> **Status: 0.9 (pre-release).** It runs daily on the test Pis but has not yet been tried on enough setups to be called
> production-ready; reports from other Pi models, ADC boards and players are welcome (issues). Version 1.0 will follow
> those tests and the end of the [roadmap](TODO.md).

```
 Source audio ──► ADC WM8782 ──I2S──► Raspberry Pi 2–5 ──────┬─ VBAN/UDP 6980 ───────────┬─► Music Assistant ──► lecteurs
 (ligne)          ou PCM1802          audiopitx-emitter      ├─ Sendspin :8928 (option) ─┘
                  (maître, 96 kHz)
                                      (égaliseur)            └─ DLNA :8930 (option) ─────────► lecteurs DLNA
                                      + page web :80
```

![AudioPiTx, onglet Console : gain d'entrée, vumètres d'entrée et de sortie sur de la musique, égaliseur paramétrique avec l'indicateur de niveau de chaque bande, égaliseur 10 bandes (plugin) avec ses indicateurs](docs/img/interface-console.png)

---

## 1. Matériel

- Un Raspberry Pi à connecteur GPIO 40 broches, avec son alimentation, et une carte microSD ≥ 8 Go :

  | Modèle                              | Alimentation                                   | Système conseillé |
  |-------------------------------------|------------------------------------------------|-------------------|
  | Raspberry Pi 2 (v1.1 ou v1.2)       | 5 V / 2 A, micro-USB                           | 32 bits           |
  | Raspberry Pi 3 (B, B+, A+)          | 5 V / 2,5 A, micro-USB                         | 64 bits           |
  | Raspberry Pi 4, Pi 400              | 5 V / 3 A, USB-C                               | 64 bits           |
  | Raspberry Pi 5, Pi 500              | 5 V / 5 A, USB-C (3 A suffit sans disque USB)  | 64 bits           |

  Raspberry Pi Zero 2 W et modules CM3 à CM5 : même brochage I2S, même installation.
  AudioPiTx a été développé et mesuré sur un Pi 2 (chiffres de charge de ce README) : les modèles
  suivants, plus rapides, ont davantage de marge.
- Une carte ADC I2S, au choix (reconnue au démarrage, rien à régler) :
  - **WM8782 avec quartz 24,576 MHz** : elle produit ses horloges ; tous les modèles (Pi 2 à 5) ;
  - **PCM1802 sans quartz** : le Pi lui fournit son horloge système (fil de plus, broche 7) ; Pi 2, 3, 4,
    Zero 2 W, CM3 et CM4 (pas le Pi 5). Voir [Carte PCM1802 sans quartz](#carte-pcm1802-sans-quartz).
- 5 fils Dupont femelle-femelle
- Câble Ethernet conseillé (le Pi 2 n'a pas de Wi-Fi ; sur Pi 3, 4 et 5 le Wi-Fi fonctionne, l'Ethernet
  évite les trous dans le flux)

---

## 2. Branchements

### Tableau

Brochage identique sur tous les modèles (Pi 2 à 5) : connecteur GPIO 40 broches, mêmes numéros.

| Carte WM8782          | Raspberry Pi         | Broche physique | Rôle                         |
|-----------------------|----------------------|-----------------|------------------------------|
| **BCK** / BCLK / SCK  | GPIO18 (PCM_CLK)     | **12**          | Horloge bit (ADC → Pi)       |
| **LRCK** / WS / LRCLK | GPIO19 (PCM_FS)      | **35**          | Horloge trame G/D (ADC → Pi) |
| **DOUT** / SD / DATA  | GPIO20 (PCM_DIN)     | **38**          | Données audio (ADC → Pi)     |
| **VCC 5V** *ou* 3V3   | 5 V *ou* 3,3 V       | **2** *ou* **1**| Alimentation (voir note)     |
| **GND**               | GND                  | **6** (ou 39)   | Masse                        |
| MCLK / SCKI           | *non connecté*       | –               | Fournie par le quartz        |

### Schéma du connecteur GPIO

![Branchement de la carte WM8782 sur le connecteur GPIO 40 broches : VCC sur la broche 2 (5 V), GND sur la 6, BCK sur la 12 (GPIO18), LRCK sur la 35 (GPIO19), DOUT sur la 38 (GPIO20)](docs/img/branchement-gpio.svg)

Connecteur vu de dessus, broche 1 (carré sur le schéma) côté carte microSD, ports USB / Ethernet vers le bas :
même position sur les Pi 2, 3, 4 et 5. Sur Pi 400 et Pi 500, le connecteur est à l'arrière du clavier :
repérer la broche 1 sur le marquage. L'ordre des broches sur la carte WM8782 varie selon le fabricant :
se fier à leurs noms (BCK, LRCK, DOUT…), pas à leur position.

<details>
<summary>Version texte du schéma</summary>

```
  Raspberry Pi 2 à 5 · connecteur GPIO 40 broches, vu de dessus
  broche 1 côté carte microSD, ports USB / Ethernet vers le bas
  [nn] : broche utilisée          (nn) : broche libre

                        3V3   ( 1) [ 2]  5V                ◄── VCC carte (5 V)
                GPIO2 · SDA   ( 3) ( 4)  5V
                GPIO3 · SCL   ( 5) [ 6]  GND               ◄── GND carte
                      GPIO4   ( 7) ( 8)  GPIO14 · TXD
                        GND   ( 9) (10)  GPIO15 · RXD
                     GPIO17   (11) [12]  GPIO18 · PCM_CLK  ◄── BCK
                     GPIO27   (13) (14)  GND
                     GPIO22   (15) (16)  GPIO23
                        3V3   (17) (18)  GPIO24
              GPIO10 · MOSI   (19) (20)  GND
               GPIO9 · MISO   (21) (22)  GPIO25
              GPIO11 · SCLK   (23) (24)  GPIO8 · CE0
                        GND   (25) (26)  GPIO7 · CE1
              GPIO0 · ID_SD   (27) (28)  GPIO1 · ID_SC
                      GPIO5   (29) (30)  GND
                      GPIO6   (31) (32)  GPIO12
                     GPIO13   (33) (34)  GND
LRCK ──► GPIO19 · PCM_FS      [35] (36)  GPIO16
                     GPIO26   (37) [38]  GPIO20 · PCM_DIN  ◄── DOUT
                        GND   (39) (40)  GPIO21 · PCM_DOUT
```
</details>

Variantes : VCC sur la broche 1 (3,3 V) si la carte s'alimente en 3,3 V ; masse aussi possible en (39),
à côté des signaux audio.

### Notes importantes
- **Alimentation** : la plupart des cartes WM8782 ont un régulateur et s'alimentent en **5 V**.
  Vérifiez que les signaux de sortie (BCK, LRCK, DOUT) sont en **3,3 V** : la WM8782 a une
  alimentation numérique de 2,7 à 3,6 V, c'est donc normalement le cas. **Ne jamais envoyer du
  5 V sur un GPIO du Pi.**
- Fils les plus **courts possible** (< 15 cm) : à 96 kHz, BCK tourne à environ 6 MHz.
- Entrée audio : niveau **ligne** (sortie de platine/préampli, lecteur CD…). Pas de micro ni de
  cellule phono directement.

### Cavaliers / ponts de soudure de la carte WM8782

| Réglage      | Position          | Pourquoi                                             |
|--------------|-------------------|------------------------------------------------------|
| **M/S**      | **Master**        | La carte génère BCK/LRCK à partir de son quartz      |
| **Format**   | **I2S**           | Pas *left-justified*                                 |
| **Fréquence**| **96 kHz** (256 fs) | 24,576 MHz ÷ 256 = 96 kHz. (Ou 48 kHz = 512 fs)    |
| Longueur     | 24 bits           | Si le réglage existe                                 |

### Carte PCM1802 sans quartz

Les petites cartes PCM1802 (souvent bleues ou violettes) n'ont pas de quartz : la PCM1802 a besoin d'une
horloge système **SCKI** de 256 × la fréquence d'échantillonnage (24,576 MHz à 96 kHz). Le Pi la produit sur
**GPIO4 (broche 7)** ; la carte, réglée en **maître 256 fs**, en tire elle-même BCK et LRCK : le Pi reste
esclave I2S, comme avec la WM8782. Mêmes broches que la WM8782, plus SCKI :

| Carte PCM1802         | Raspberry Pi         | Broche physique | Rôle                                    |
|-----------------------|----------------------|-----------------|-----------------------------------------|
| **BCK**               | GPIO18 (PCM_CLK)     | **12**          | Horloge bit (ADC → Pi)                  |
| **LRCK**              | GPIO19 (PCM_FS)      | **35**          | Horloge trame G/D (ADC → Pi)            |
| **DOUT**              | GPIO20 (PCM_DIN)     | **38**          | Données audio (ADC → Pi)                |
| **SCK** (SCKI)        | GPIO4 (GPCLK0)       | **7**           | Horloge système (Pi → ADC)              |
| **+5V**               | 5 V                  | **2**           | Alimentation (régulateur 3,3 V sur la carte) |
| **GND**               | GND                  | **6** (ou 9, 39)| Masse                                   |
| **POW**               | 3,3 V de la carte    | –               | À relier au **3.3V** de la carte : à l'état bas, la PCM1802 est en veille |
| FSY                   | *non connecté*       | –               | Sortie en mode maître                   |
| 3.3V                  | –                    | –               | Sortie du régulateur de la carte : sert à POW et aux réglages ci-dessous |

![Branchement de la carte PCM1802 sans quartz sur le connecteur GPIO 40 broches : +5V sur la broche 2, GND sur la 6, SCK sur la 7 (GPIO4, horloge fournie par le Pi), BCK sur la 12 (GPIO18), LRCK sur la 35 (GPIO19), DOUT sur la 38 (GPIO20) ; sur la carte, POW, MD0, MD1 et FMT0 reliés au 3.3V, OSR à 0, FSY non connecté](docs/img/branchement-pcm1802.svg)

Réglages (plots à souder ou fils vers le **3.3V** de la carte ; sans rien, chaque broche est à 0 par une
résistance interne de la PCM1802) :

| Broche        | Niveau     | Pourquoi                                                                 |
|---------------|------------|--------------------------------------------------------------------------|
| **MODE0** (MD0) | **1** (3,3 V) | MODE1 = MODE0 = 1 : **maître 256 fs** (00, le réglage d'usine, est esclave) |
| **MODE1** (MD1) | **1** (3,3 V) |                                                                     |
| **FMT0**      | **1** (3,3 V) | FMT1 = 0, FMT0 = 1 : **I2S 24 bits** (00 est *left-justified*)            |
| **FMT1**      | 0          | Laisser libre                                                             |
| **OSR**       | **0**      | Obligatoire à 88,2 et 96 kHz (×64). Certaines cartes le tirent à 1 par une résistance de 10 kΩ : le relier alors à GND |
| BYPAS         | 0          | Filtre de la composante continue actif                                    |

Sur certaines cartes, les plots « + » de la face inférieure ne sont reliés à rien : il faut un fil entre
eux et la broche **3.3V** de la carte (vérifier au voltmètre : MD0, MD1, FMT0 et POW à 3,3 V, carte alimentée).

- **Fréquence** : 44,1, 48, 88,2 ou 96 kHz, au choix dans la page (pas de cavalier : c'est le Pi qui
  donne la cadence). SCKI vient de PLLD (fixe : 500 MHz sur Pi 2 et 3, 750 MHz sur Pi 4) par un diviseur
  fractionnaire : fréquence juste à quelques millionièmes près (mieux qu'un quartz courant), avec un peu de
  gigue (de l'ordre de la nanoseconde) : rapport signal/bruit un peu moins bon qu'avec un quartz dans les aigus.
- **Reconnaissance automatique** (réglage *Carte ADC* de la page : *Automatique*) : l'émetteur démarre la
  capture sans horloge ; une carte à quartz envoie aussitôt ses échantillons. Sinon, après 1 s, il produit
  SCKI sur la broche 7, puis la coupe un instant pour vérifier que les échantillons viennent bien d'elle
  (2 à 3 s au démarrage). Une carte à quartz ne reçoit donc jamais d'horloge. *Avec quartz* et
  *Sans quartz* forcent le choix. Le journal indique la carte reconnue, l'onglet Système aussi.
- **Pi 5** : non prévu pour la PCM1802 sans quartz (ses horloges et ses GPIO sont sur la puce RP1).
- **Essayé** sur un Raspberry Pi 2 avec une carte PCM1802 sans quartz, à 96 kHz / 24 bits :
  - carte reconnue en 2 s, horloge SCKI de 24,576 MHz sur la broche 7 ;
  - échantillons reçus en continu : aucun débordement, aucun paquet perdu, 16 % d'un cœur du Pi 2 ;
  - fréquence mesurée sur 60 s : 96 055 Hz pour 96 000, dans la marge de la mesure ;
  - entrée à vide : bruit de fond d'environ −97 dBFS RMS sur les deux voies.

  Pas encore essayé avec une source audio : ordre gauche / droite et format I2S (FMT0) restent à confirmer.

![Onglet Système d'un Pi 2 avec une carte PCM1802 : carte ADC sans quartz, horloge SCKI 24,576 MHz fournie par le Pi sur GPIO4 ; journal de l'émetteur : « Carte ADC sans quartz détectée (PCM1802) »](docs/img/pcm1802-systeme.png)

---

## 3. Système d'exploitation

**Raspberry Pi OS Lite** (sans bureau), version **trixie** (Debian 13, celle que propose Raspberry Pi
Imager), installé avec **Raspberry Pi Imager** :

1. *Appareil* : votre modèle → *OS* : Raspberry Pi OS (other) → **Raspberry Pi OS Lite (64-bit)** sur
   Pi 3, 4 et 5, **Raspberry Pi OS Lite (32-bit)** sur Pi 2. Le 32 bits fonctionne aussi sur Pi 3, 4 et 5 ;
   `install.sh` s'adapte (il compile l'émetteur sur le Pi, et le même overlay sert à tous les modèles).
2. *Modifier les réglages* : nom d'hôte `audiopitx`, utilisateur + mot de passe, **activer SSH**,
   fuseau horaire.
3. Écrire la carte, la mettre dans le Pi, brancher l'**Ethernet**, puis l'alimentation.
4. Dans votre box, **réserver une IP fixe** pour le Pi (bail DHCP statique).

---

## 4. Installation

Depuis votre ordinateur, cloner le dépôt (ou télécharger l'archive de la
[dernière version](https://github.com/AlexandreLuce/AudioPiTx/releases/latest)) :
```bash
git clone https://github.com/AlexandreLuce/AudioPiTx.git
scp -r AudioPiTx <utilisateur>@audiopitx.local:
ssh <utilisateur>@audiopitx.local
```
Sur le Pi :
```bash
sudo apt update && sudo apt full-upgrade -y
cd AudioPiTx && sudo ./install.sh
sudo reboot
```

`install.sh` :
- affiche le modèle et le système détectés (avertit si ce n'est pas un Pi 2 à 5 sous trixie) ;
- installe les dépendances et compile l'émetteur `audiopitx-emitter` (`emitter/audiopitx_emitter.c`) ;
- compile et active l'overlay `i2s-adc-slave` (Pi esclave I2S), dans la section `[all]` de
  `/boot/firmware/config.txt` : valable quel que soit le modèle ;
- désactive l'audio intégré (jack) ;
- installe les services `audiopitx-emitter` et `audiopitx-web` (démarrage automatique) ;
- installe la passerelle Sendspin (`/opt/audiopitx-sendspin`, environnement Python séparé avec
  `aiosendspin`, téléchargé une fois : il faut un accès internet) ; son service `audiopitx-sendspin`
  ne tourne que si Sendspin est activé dans la page web ;
- installe le flux DLNA (`/opt/audiopitx-dlna`, Python standard) et `ffmpeg` (formats FLAC, MP3 et
  16 bits / 48 kHz) ; son service `audiopitx-dlna` ne tourne que si DLNA est activé dans la page web ;
- sur un Pi avec Wi-Fi (NetworkManager) : installe le service `audiopitx-wifi` (point d'accès de secours),
  crée son nom et son mot de passe, propres à ce Pi, et les **affiche à la fin** : notez-les.

### Mise à jour

Copier la nouvelle version du dépôt sur le Pi (comme ci-dessus), puis :
```bash
cd AudioPiTx && sudo ./install.sh
```
Les réglages (`/etc/default/audiopitx-emitter`, `/etc/default/audiopitx-eq`,
`/etc/default/audiopitx-sendspin`, `/etc/default/audiopitx-dlna`, `/etc/default/audiopitx-wifi`) sont conservés ; pas besoin de redémarrer le Pi. Depuis une version avec `vban_emitter`, le script retire l'ancien
`/etc/asound.conf` (dsnoop), devenu inutile.

Depuis **vban-pi** (ancien nom du projet, services `vban-*`), le script migre l'installation :
anciens services arrêtés et retirés, réglages `/etc/default/vban-*` repris en `/etc/default/audiopitx-*`,
égaliseur en cours, identité Sendspin (Music Assistant reconnaît le même appareil) et environnement
Python conservés. L'adresse de la page ne change pas ; seul le nom d'hôte du Pi, s'il valait `vban`,
reste à changer à la main si on le souhaite (`sudo hostnamectl set-hostname audiopitx` et la ligne
`127.0.1.1` de `/etc/hosts`).

> Les scripts doivent garder des fins de ligne LF : le fichier `.gitattributes` l'impose, même
> pour un dépôt cloné sous Windows.

---

## 5. Configuration (page web)

Ouvrir **http://audiopitx.local** (ou `http://IP-du-pi`), onglet **Flux & réglages**. En haut, la chaîne
audio (entrée → égaliseur → VBAN / Sendspin / DLNA) résume l'état de chaque étage ; un clic mène à ses réglages.
Chaque zone a sa couleur et son bouton **Appliquer**, actif seulement après une modification (**Annuler**
revient aux valeurs enregistrées). Les zones (et les cartes des onglets Plugins et Système) sont **réduites au
départ** : un clic sur l'en-tête (ou sur sa flèche) les déplie ou les réduit ; l'interrupteur **Marche / Arrêt**
des flux reste accessible zone réduite, et le navigateur retient les zones dépliées. Un clic sur un étage de la
chaîne audio déplie la zone correspondante :

1. **Source audio** (ambre, commune à tous les flux) : carte de capture, **carte ADC** (*Automatique* :
   à quartz ou PCM1802 sans quartz, reconnue au démarrage), **fréquence** `96 kHz`,
   **résolution** `16 bits` pour commencer (puis `24 bits` si MA l'accepte), canaux, tampon ALSA
   (marge contre les débordements, sans retard ajouté) et période ALSA (*Auto* : 256 trames, soit
   2,7 ms de retard de capture à 96 kHz).
2. **Flux VBAN** (turquoise) : **Marche / Arrêt** de l'envoi VBAN, immédiat et sans redémarrer l'émetteur
   (l'écoute, Sendspin, DLNA et les plugins continuent) ; **adresse de Music Assistant**, **port** `6980`,
   **nom du flux** `Stream1` (à reprendre à l'identique dans MA) ; paquets/s, débit et incidents en direct.
3. **Flux Sendspin** (violet) : voir *Sendspin (option)* plus bas.
4. **Flux DLNA** (rose) : voir *DLNA (option)* plus bas.

Appliquer la source ou le flux VBAN redémarre l'émetteur (une à deux secondes de coupure, Sendspin et DLNA compris).
L'interrupteur Marche / Arrêt du flux VBAN, lui, ne coupe rien d'autre.

![Flux & réglages : chaîne audio, zones Source audio, Flux VBAN, Flux Sendspin et Flux DLNA avec les lecteurs du réseau](docs/img/interface-flux.png)

En-tête : une pastille par flux (**VBAN**, **Sendspin**, **DLNA**), l'égaliseur et le format transmis ; un clic
sur une pastille ouvre la zone correspondante ; bouton ⏻ : éteindre ou redémarrer le Pi. La page compte cinq onglets :

| Onglet       | Contenu                                                                                  |
|--------------|------------------------------------------------------------------------------------------|
| **Console**  | Vumètres **entrée** (ADC, après le gain d'entrée) et **sortie** (ce qui part sur le réseau) : crête, RMS, crête maintenue, voyant de saturation. **Gain d'entrée**. **Écouter** : le flux envoyé, joué dans le navigateur. Égaliseur, et égaliseur 10 bandes si son plugin est activé. **Enregistreur** (au-dessus des vumètres) si son plugin est en marche. |
| **Statut**   | Une rangée par flux. **VBAN** : paquets/s (attendu ≈ 401,7/s à 96 kHz en 24 bits, 375/s en 16 bits), débit, incidents (paquets perdus quand le réseau est trop lent, envois UDP refusés, débordements ALSA). **Sendspin** : connexion à Music Assistant, blocs audio/s, signal. **DLNA** : lecteurs à l'écoute, débit, paquets perdus. **Raspberry Pi** : CPU de l'émetteur, température, durée d'émission. |
| **Flux & réglages** | Chaîne audio, puis les zones Source audio, Flux VBAN, Flux Sendspin et Flux DLNA (voir ci-dessus). |
| **Plugins**  | Plugins installés (état, réglages, actions, journal) et ajout de plugins : voir *Plugins* plus bas. |
| **Système**  | Démarrer / arrêter / redémarrer l'émetteur ; état du Pi (modèle, système, mémoire, carte SD, **alimentation** : sous-tension détectée) ; **redémarrer** ou **éteindre** le Pi. **Wi-Fi** (Pi avec Wi-Fi) : réseaux, point d'accès de secours, pays. **Sauvegarde de la configuration** : exporter, restaurer. Détails techniques : paramètres réels de la capture ALSA, émetteur en cours (version, format, tampon, paquets envoyés), journal de l'émetteur. |

Visez des crêtes d'entrée vers −6 dBFS ; en sortie, après égaliseur et gain, le voyant de
saturation ne doit pas s'allumer.

![Statut : une rangée par flux (VBAN, Sendspin, DLNA) et Raspberry Pi](docs/img/interface-statut.png)

![Système : émetteur, Raspberry Pi, Wi-Fi et point d'accès de secours, sauvegarde de la configuration, capture ALSA, émetteur en cours et journal](docs/img/interface-systeme.png)

### Écouter le flux

Bouton **Écouter** de la carte *Niveaux* : la page joue le flux exactement tel qu'il part vers Music
Assistant (après égaliseur et gain), avec un réglage de volume et un retard d'environ 0,25 s jusqu'aux haut-parleurs de l'ordinateur
(mesuré sous Windows avec Edge ; il augmente de lui-même après une coupure si le réseau est irrégulier).
Tant qu'un navigateur écoute, `audiopitx-emitter` envoie une copie de chaque paquet au serveur web local, qui
la relaie ; sans auditeur, rien n'est copié. Débit vers le navigateur : environ 4,6 Mbit/s en 96 kHz
24 bits stéréo (prévoir le Wi-Fi ou l'Ethernet du réseau local, pas une connexion lente).

### Gain d'entrée

Les cartes ADC n'ont pas de réglage de niveau : le bouton **Gain d'entrée** de la carte *Niveaux* (−24 à +12 dB,
par pas de 0,5 dB, double-clic : 0 dB) relève une source trop faible, ou baisse une source trop forte. Il agit
**avant** l'égaliseur et les vumètres d'entrée, et reste appliqué en bypass. Viser des crêtes d'entrée vers −6 dBFS :
le voyant rouge de l'entrée s'allume si la carte sature (baisser alors le niveau de la source : le gain n'y peut
rien) ou si le gain fait dépasser la pleine échelle (baisser le gain). Comme l'égaliseur : appliqué en direct,
sans clic, enregistré dans `/etc/default/audiopitx-eq` (`IN_GAIN`), compris dans la sauvegarde de la configuration.
Un gain numérique relève le bruit de fond autant que le signal : il ne remplace pas une source au bon niveau.

### Égaliseur

Quatre bandes paramétriques ; chacune a son gain, sa fréquence, sa largeur (Q), un bouton **Kill**,
un interrupteur **ON/BYP** et un **indicateur de niveau**. Un égaliseur graphique 10 bandes peut s'y ajouter
(plugin *Égaliseur 10 bandes*, voir plus bas).

| Bande               | Forme              | Gain         | Fréquence        | Largeur Q                        |
|---------------------|--------------------|--------------|------------------|----------------------------------|
| **1 · Graves**      | plateau ou cloche  | −12 à +12 dB | 20 Hz à 2 kHz    | 0,3 à 5 (0,3 à 2 en plateau)     |
| **2 · Bas-médium**  | cloche             | −12 à +12 dB | 40 Hz à 8 kHz    | 0,3 à 5                          |
| **3 · Haut-médium** | cloche             | −12 à +12 dB | 200 Hz à 16 kHz  | 0,3 à 5                          |
| **4 · Aigus**       | plateau ou cloche  | −12 à +12 dB | 1 à 20 kHz       | 0,3 à 5 (0,3 à 2 en plateau)     |
| **Gain général**    |                    | −24 à +12 dB |                  |                                  |

- **Kill** : coupe la zone de fréquences de la bande (−40 dB), comme le *kill* d'une table de mixage ;
  ses réglages sont conservés. Une cloche très creusée a des flancs larges (environ −0,4 dB cinq
  octaves plus loin pour Q = 1) ; un plateau coupé supprime tout le grave (ou l'aigu) au-delà de sa fréquence.
- **ON/BYP** : met la bande hors service (0 dB) sans perdre ses réglages.
- Plateau ↔ cloche (bandes 1 et 4) : la bande repasse par 0 dB avant de changer de forme, sans clic.
- Boutons rotatifs : glisser vers le haut ou le bas, molette, flèches du clavier (Maj : réglage fin),
  double-clic pour revenir à la valeur par défaut. Les pastilles **1** à **4** de la courbe de réponse
  se déplacent aussi à la souris ou au doigt (molette : gain, Maj + molette : largeur Q). La courbe
  montre la réponse totale et, en trait fin, celle de chaque bande ; elle n'inclut pas le gain général.
- **Indicateur** à côté du gain de chaque bande : niveau du son en sortie (après les égaliseurs et le gain)
  autour de la bande, une octave autour de sa fréquence ; bande en plateau : tout ce que couvre le plateau
  (passe-bas ou passe-haut à sa fréquence). Il montre ce qu'un réglage change vraiment : une bande coupée (kill)
  voit son indicateur tomber. Calculé par l'émetteur seulement tant qu'une page l'affiche.
- Les changements s'appliquent **en direct** (moins de 100 ms, avec des transitions lissées : pas de
  clic) et sont **enregistrés automatiquement** 2 s après le dernier réglage
  (`/etc/default/audiopitx-eq`) : ils sont conservés au redémarrage.
- **Plusieurs commandes à la fois** (deux navigateurs, l'appli, le plugin MIDI) : chacune n'envoie que le réglage
  touché, sans écraser ceux des autres, et reprend leurs changements dès qu'on ne la touche plus.
- **Bypass** : le signal est transmis sans égaliseur paramétrique ni gain général (le gain d'entrée reste
  appliqué), fondu de 20 ms au basculement. Identique au bit près à ce que fournit la carte si le gain d'entrée
  est à 0 dB et si l'égaliseur 10 bandes est absent, à plat ou lui aussi en bypass.
- **Remise à zéro** : bandes et gain général à 0 dB, kill et bypass des bandes relâchés (fréquences,
  largeurs et formes conservées).
- Mise à jour depuis l'ancien égaliseur 3 bandes : `install.sh` conserve l'ancien réglage dans
  `/etc/default/audiopitx-eq.3bandes` et remet l'égaliseur à plat.

### Wi-Fi et point d'accès de secours

Sur un Pi avec Wi-Fi (Pi 3, 4, 5, Zero 2 W), la carte **Wi-Fi** de l'onglet **Système** montre le réseau
utilisé (signal, canal, adresse) et les **réseaux connus** : **Se connecter**, **Oublier**. **Rechercher les
réseaux** liste ceux à portée ; un clic en choisit un. **Ajouter un réseau** : nom, mot de passe (vide pour un
réseau ouvert), réseau masqué ; **Enregistrer** le garde pour plus tard (le Pi s'y connectera seul quand il sera
à portée), **Enregistrer et se connecter** y passe tout de suite. S'il n'y arrive pas (mot de passe refusé), il
revient au réseau précédent. Changer de réseau change l'adresse du Pi : la page est alors à sa nouvelle adresse,
ou à `http://audiopitx.local`.

**Point d'accès de secours** : si le Pi n'a plus aucun réseau (ni Ethernet, ni Wi-Fi) pendant le délai choisi
(1, 2, 5 ou 10 minutes ; 2 par défaut), il ouvre son propre réseau Wi-Fi, `AudioPiTx-XXXX`, protégé par un
mot de passe. Le nom et le mot de passe sont propres à chaque Pi : `install.sh` les affiche, la carte Wi-Fi aussi
(œil pour afficher le mot de passe) ; ils se changent dans la même carte. Pour reprendre la main :

1. connecter un téléphone ou un ordinateur au réseau `AudioPiTx-XXXX` ;
2. la page s'ouvre seule (portail captif) ; sinon, ouvrir `http://10.42.0.1` ;
3. onglet **Système**, carte **Wi-Fi** : ajouter le nouveau réseau, puis **Enregistrer et se connecter**.

Tant qu'aucun appareil n'est connecté au point d'accès, le Pi retente ses réseaux connus toutes les 5 minutes
(le point d'accès se ferme de 10 s à une minute pendant l'essai) et le referme dès que l'un d'eux répond :
après une coupure de la box, il revient seul. Un câble Ethernet branché referme aussi le point d'accès de secours. Boutons **Ouvrir le point d'accès
maintenant**, **Fermer**, **Retenter les réseaux connus** ; le secours peut être désactivé. Le point d'accès est
en 2,4 GHz (compatible avec tous les appareils), en WPA2 seul : la puce Wi-Fi du Pi 3 refuse le WPA3 en point
d'accès, et un téléphone qui le tenterait ne pourrait pas se connecter. Pendant qu'il est ouvert, les flux vers le réseau
(VBAN, Sendspin, DLNA) sont coupés : ils reprennent seuls au retour du réseau.

**Pays** : le Wi-Fi n'émet que si le pays est réglé (réglementation radio) ; Raspberry Pi Imager le règle
normalement, la carte permet de le changer.

Le service `audiopitx-wifi` pilote le point d'accès (journal : `journalctl -u audiopitx-wifi`). Testé sur un
Pi 3 Model B : coupure du Wi-Fi, point d'accès ouvert 2 min après, retour automatique sur le réseau connu
5 min plus tard ; connexion d'un téléphone et d'un PC Windows, la page s'ouvre seule sur les deux.

### Sauvegarde de la configuration

Carte **Sauvegarde de la configuration** de l'onglet **Système** :

- **Exporter la configuration** télécharge un fichier JSON : source audio, flux VBAN, égaliseur, Sendspin,
  DLNA, Wi-Fi (point d'accès de secours, pays, réseaux connus) et plugins installés (marche / arrêt,
  réglages). Avec **Inclure les mots de passe**, il contient aussi ceux du Wi-Fi et des plugins (jeton Discord…) :
  à garder en lieu sûr.
- **Choisir un fichier de sauvegarde…** en affiche le résumé (Pi d'origine, date, contenu) ; **Restaurer sur ce
  Pi** l'applique. Chaque valeur est vérifiée comme dans la page : une valeur refusée est signalée et ignorée,
  le reste est appliqué. Les plugins absents sont installés depuis ceux fournis avec AudioPiTx (quelques minutes
  pour ceux qui ont des dépendances Python) ; un plugin venu d'une autre source est à réinstaller à la main. Les
  mots de passe absents du fichier gardent leur valeur actuelle.

Pour **remplacer un Pi** : exporter sur l'ancien, installer AudioPiTx sur le nouveau, restaurer. Ne sont pas
copiés : le nom du Pi, son identité Sendspin (Music Assistant le voit comme un nouvel appareil, à approuver) et
son identifiant DLNA, ni le nom de son point d'accès de secours. Les flux redémarrent pendant la restauration
(quelques secondes de coupure).

### Carte SD : limiter l'usure

Une carte SD s'use à l'écriture. Mesuré sur un Pi 3 en marche normale (flux VBAN et DLNA, plugins en marche) : environ
**5 Mo écrits par jour**. C'est négligeable : une carte de 16 Go tiendrait des dizaines d'années à ce rythme.

Pourquoi si peu :
- Raspberry Pi OS garde son journal en mémoire vive, monte la carte en `noatime`, et sa swap (zram) est en mémoire
  compressée ;
- AudioPiTx garde niveaux, états et commandes en mémoire vive (`/dev/shm`, `/run/audiopitx`) ;
- les réglages ne sont écrits que quand ils changent, l'égaliseur 2 s après le dernier changement.

Ce qui écrit beaucoup, et seulement quand on s'en sert :
- **le plugin Enregistreur** : environ 1,4 Go par heure en FLAC 96 kHz / 24 bits, 2 Go en WAV ; en automatique, il
  efface les plus anciens fichiers pour faire de la place, ce qui use la carte en continu. Choisir le FLAC (par défaut)
  et une carte d'endurance (« High Endurance ») ; l'enregistrement sur clé USB est prévu
  ([feuille de route](TODO.md), chantier 8) ;
- les installations et mises à jour (AudioPiTx, plugins, système) : quelques dizaines à quelques centaines de Mo,
  de temps en temps.

L'onglet **Système** affiche les écritures sur la carte : moyenne par jour sur les dernières 24 h (mesurée par la
page web, toutes les 5 min) et total depuis le démarrage.

Pour aller plus loin :
- **Système en lecture seule** (`sudo raspi-config` → *Performance Options* → *Overlay File System*) : plus aucune
  écriture sur la carte. Mais tout changement est perdu au redémarrage : réglages, plugins installés,
  enregistrements, appairages. À n'activer qu'une fois tout réglé.
- **Alimentation** : une sous-tension (signalée dans l'onglet Système) ou une coupure de courant pendant une écriture
  peut abîmer la carte. Utiliser une alimentation adaptée, et éteindre le Pi depuis la page.

### Éteindre le Raspberry Pi

Bouton ⏻ en haut à droite de la page (ou onglet **Système**) : **Éteindre** ou **Redémarrer**,
après confirmation. Après l'extinction, attendre que la LED verte du Pi ne clignote plus avant de
couper l'alimentation ; pour le rallumer, rebrancher l'alimentation (la page se recharge d'elle-même
quand le Pi répond de nouveau).

Mot de passe (optionnel, recommandé si le réseau n'est pas de confiance puisque la page permet
d'éteindre le Pi) :
```bash
sudo systemctl edit audiopitx-web
#   [Service]
#   Environment=AUDIOPITX_WEB_PASSWORD=monmotdepasse
sudo systemctl restart audiopitx-web
```
Le même mot de passe protège les pages des plugins (Enregistreur, Analyse audio, MIDI…). Sans mot de passe, toute
personne du réseau local peut tout régler, et lire la sauvegarde complète (mots de passe Wi-Fi compris).

**Nom de la page.** La page (et celles des plugins) ne s'ouvre que par l'adresse IP du Pi, son nom (`audiopitx`,
`audiopitx.local`, `.lan`, `.home`…) ou `localhost` ; tout autre nom reçoit une erreur 421. Cela empêche un site
extérieur ouvert dans le navigateur de faire pointer son propre nom vers le Pi pour le piloter (*DNS rebinding*).
Pour un autre nom (alias DNS, proxy) : `Environment=AUDIOPITX_WEB_HOSTS=mon-nom,autre.exemple.fr` dans le même
`systemctl edit`. La page refuse aussi d'être affichée dans le cadre d'un autre site.

---

## 6. Music Assistant

*Paramètres → Fournisseurs → Ajouter → **VBAN Receiver*** (plugin de type source) :
- Port : `6980`
- Nom du flux : `Stream1`
- Adresse de l'émetteur : IP du Raspberry

Le flux apparaît comme source lisible sur n'importe quel lecteur de Music Assistant.
Si le plugin n'apparaît pas, mettez Music Assistant à jour. Si rien n'est lu en 96 kHz,
essayez 48 kHz (cavalier de la carte à quartz + page web ; page web seule avec la PCM1802) pour isoler le problème.

### Sendspin (option)

Sendspin est le protocole natif de Music Assistant (2.11 ou plus récent). Le Pi y joue le rôle
**source** : Music Assistant le voit comme une **entrée ligne** (*Live Input*), sans plugin à ajouter.

1. Page web, onglet **Flux & réglages**, zone *Flux Sendspin* : choisir le nom affiché dans Music
   Assistant (par défaut `AudioPiTx`), puis basculer l'interrupteur **Activé** de l'en-tête de la zone
   (appliqué immédiatement ; les autres champs se valident par **Appliquer**).
2. Le Pi s'annonce en mDNS (`_sendspin._tcp`, port 8928) ; Music Assistant s'y connecte de lui-même
   en quelques secondes (la zone affiche *Connecté, au repos*).
3. Dans Music Assistant, **approuver l'entrée** de l'appareil, puis la choisir comme source d'un lecteur
   ou d'un groupe. La zone affiche alors *Flux en cours*.

- **Accès** : *Sans appairage* (par défaut) suffit sur un réseau domestique ; *Appairage obligatoire*
  réserve l'entrée aux serveurs appairés. Pour appairer : **Appairer avec Music Assistant** (ouvre
  l'appairage 5 minutes), lancer l'appairage depuis Music Assistant, puis saisir le code affiché par
  la page. La liaison est chiffrée dans tous les cas (protocole Noise).
- **Format** : celui du flux VBAN (par exemple 96 kHz, 24 bits, stéréo), envoyé en PCM sans conversion,
  après égaliseur et gain ; environ 4,6 Mbit/s en 96 kHz/24 bits, seulement pendant l'écoute.
- **Seuil de présence du signal** : au-dessus (crête de sortie) pendant 0,5 s, l'entrée est signalée
  « présente » ; en dessous pendant 5 s, « absente ». Music Assistant peut s'en servir pour démarrer
  et arrêter la lecture automatiquement.
- La transmission VBAN continue en parallèle : on peut utiliser l'une, l'autre ou les deux.
- La passerelle tourne sous un utilisateur sans droits créé par systemd (`DynamicUser`).

---

## 6 bis. DLNA (option, sans Music Assistant)

Le flux DLNA envoie l'entrée ligne aux **lecteurs DLNA/UPnP** du réseau (*renderers* : Lecteur Windows
Media, Volumio, amplis et enceintes réseau Marantz, Denon, Yamaha…), sans passer par Music Assistant.
Activation : page web, onglet **Flux & réglages**, zone *Flux DLNA* (rose), interrupteur **Activé**.

Deux façons d'écouter, utilisables ensemble :

1. **Envoi depuis la page web** : la zone liste les lecteurs trouvés sur le réseau (bouton
   **Rechercher** pour relancer la recherche). **Lire** fait jouer le flux au lecteur ; **Arrêter**
   l'arrête. Pendant la lecture, un curseur règle le volume du lecteur.
2. **Serveur de médias (DMS)** : le Pi apparaît dans les applis et lecteurs DLNA sous le nom choisi
   (par défaut `AudioPiTx`) ; il contient l'élément **Entrée ligne**, à choisir comme n'importe quel
   morceau (BubbleUPnP, mconnect, Kodi, appli HEOS, menu *Serveur* d'un ampli réseau…). Le dossier
   **Entrée ligne · formats** propose le même flux dans chaque format, pour en imposer un.

**Formats**, au choix pour chaque lecteur (**Auto** : le meilleur de ceux que le lecteur annonce, et à
qualité égale celui qu'il joue avec le moins de retard ; FLAC pour le Lecteur Windows Media) :

| Format             | Contenu                                                  | Conversion            |
|--------------------|----------------------------------------------------------|-----------------------|
| WAV natif          | format de la source (par exemple 96 kHz, 24 bits)        | aucune                |
| WAV 16 bits        | 48 kHz (ou 44,1 kHz) au plus, 16 bits                     | ffmpeg (au-delà de 48 kHz) |
| LPCM natif         | `audio/L24` ou `audio/L16`, format de la source           | aucune                |
| LPCM 16 bits       | `audio/L16` 48 ou 44,1 kHz : format LPCM obligatoire DLNA | ffmpeg (au-delà de 48 kHz) |
| FLAC               | format de la source, compressé sans perte                | ffmpeg                |
| MP3                | 320 kbit/s, 48 ou 44,1 kHz : le plus compatible          | ffmpeg                |

Le flux est en direct et sans fin ; les lecteurs n'acceptent pas tous la même façon de l'annoncer.
**Taille annoncée**, réglable aussi pour chaque lecteur : *sans taille* (comme une radio, par défaut),
*par morceaux* (HTTP « chunked »), *4 Go* (taille WAV classique : environ 2 h en 96 kHz/24 bits,
6 h en 48 kHz/16 bits ; le lecteur est alors relancé de lui-même), *très grande*. Si un lecteur
refuse le flux ou s'arrête au bout de quelques secondes, essayer un autre format, puis une autre taille :
le choix est retenu pour ce lecteur.

- **Retard** : chaque lecteur met le flux en mémoire tampon, plus ou moins selon le modèle et le format ;
  les lecteurs ne sont pas synchronisés entre eux (pour une écoute multipièce synchronisée, passer par
  Music Assistant). Retards mesurés entre l'entrée du Pi et la sortie du lecteur :

  | Lecteur                         | Format (Auto en gras)            | Retard              |
  |---------------------------------|----------------------------------|---------------------|
  | Volumio (MPD)                   | **WAV 96 kHz/24 bits**           | 0,1 s (+ sortie ALSA de Volumio) |
  |                                 | FLAC · LPCM 16 bits · MP3        | 0,22 · 0,24 · 0,40 s |
  | Lecteur Windows Media (Windows 11) | **FLAC 96 kHz/24 bits**       | 1,3 s               |
  |                                 | WAV (4 Go ou très grande) · L16 · MP3 | 3,2 · 3,7 à 5,7 · 6,2 s |
  | TV Philips 58PUS7805            | **LPCM 16 bits 48 kHz**          | non mesurable (la TV ne donne pas sa position) |

  Les formats convertis (FLAC, MP3, 16 bits à partir de 96 kHz) passent par ffmpeg sans analyse préalable
  de l'entrée, et l'audio accumulé pendant son lancement (environ 1 s sur un Pi 2) est écarté : la
  conversion n'ajoute que quelques dizaines de millisecondes.
- **Continuité** : si l'émetteur s'arrête (réglage appliqué, redémarrage), les lecteurs reçoivent du
  silence et continuent ; si le format de la source change, ils sont relancés dans le nouveau format.
  Un lecteur arrêté sur l'appareil (télécommande, autre source) n'est pas relancé.
- **Redémarrage** : *Appliquer* redémarre le service DLNA ; les lecteurs qui jouaient reprennent seuls
  (dans les 15 minutes). Désactiver le flux DLNA arrête les lecteurs.
- **Débit** : 4,6 Mbit/s par lecteur en WAV 96 kHz/24 bits, 1,5 Mbit/s en 48 kHz/16 bits, 0,3 Mbit/s en MP3.
  Paquets perdus (onglet Statut) : le lecteur lit plus lentement que la source (horloges légèrement
  différentes, réseau saturé) ; quelques-uns par heure sont normaux.
- **Sécurité** : comme tout serveur DLNA, le flux (port 8930) et le serveur de médias sont accessibles
  sans mot de passe depuis le réseau local ; le service tourne sous un utilisateur sans droits. Il ne contacte
  un lecteur qu'à l'adresse d'où vient son annonce, et n'envoie les événements UPnP qu'à l'appareil abonné.

**Lecteurs testés ou connus** :

- **PC Windows** (testé sur deux PC Windows 11) : le *Lecteur Windows Media* hérité (`wmplayer.exe`, pas le nouveau « Lecteur
  multimédia ») est un lecteur DLNA s'il est autorisé : menu *Diffuser en continu* → *Autoriser le
  contrôle à distance de mon lecteur* et *Autoriser automatiquement les périphériques à lire mon
  contenu*. Le réseau Windows doit être en profil *Privé* (un réseau *Public* masque le lecteur).
  Laisser le lecteur ouvert. Le Pi apparaît aussi dans l'Explorateur, rubrique *Réseau* →
  *Périphériques multimédias*. *Auto* lui envoie du FLAC : 1,3 s de retard, contre 3,2 s en WAV et
  plus de 4 s en L16 ou MP3. Le lecteur Windows refuse un WAV *sans taille* : il reçoit
  automatiquement le WAV en taille *4 Go* ; FLAC et MP3 fonctionnent sans taille ; il ne lit pas le
  LPCM 24 bits.
- **Volumio** : lecteur DLNA (`upmpdcli`) activé par défaut, nom de l'appareil Volumio ; il accepte tous
  les formats sauf le LPCM 24 bits, y compris WAV 96 kHz/24 bits (*Auto*, le plus rapide : 0,1 s). Son volume n'est réglable depuis la page que si le
  contrôle du volume est activé dans Volumio (*Lecture* → *Mode de contrôle du volume*) ; un arrêt
  depuis Volumio peut y laisser affiché « lecture » alors que le flux est bien arrêté.
- **TV Philips** (58PUS7805, Android TV) : formats LPCM 16 bits 44,1/48 kHz, MP3, AAC, WMA ; *Auto*
  choisit le LPCM 16 bits 48 kHz (converti par ffmpeg depuis 96 kHz). La TV ouvre plusieurs connexions
  d'essai avant de lire : le son arrive après 8 à 10 s.
- **Amplis Marantz / Denon** : la fonction DLNA (*Network*, *Media Server*, *HEOS*) se commande depuis
  la page web ou depuis l'ampli, rubrique *Serveur multimédia* → `AudioPiTx` → *Entrée ligne*. En cas
  de refus, essayer **LPCM 16 bits** (format obligatoire DLNA), puis **MP3**.

---

## 6 ter. Plugins

Un **plugin** ajoute une fonction à AudioPiTx sans toucher au reste : il reçoit une copie du son (après
l'égaliseur) ou les niveaux de l'émetteur, et en fait ce qu'il veut. Tout se gère depuis l'onglet **Plugins**
de la page web. **Aucun plugin n'est installé d'office** : `install.sh` les copie seulement dans le catalogue, et
chacun s'ajoute d'un clic quand on en a besoin (avec les paquets système qu'il demande, par exemple `flac` ou
`python3-numpy`).

- **Ajouter** : un plugin fourni avec AudioPiTx (un clic), une **archive ZIP** envoyée depuis le navigateur,
  ou une **adresse** (archive `.zip`, ou dépôt GitHub `https://github.com/compte/plugin`). Une nouvelle version
  d'un plugin déjà installé le **met à jour** en gardant ses réglages ;
- **activer / désactiver** (le plugin démarre aussi avec le Pi), **régler** (formulaire généré d'après le
  plugin, comme les autres zones : **Appliquer** redémarre le plugin), **boutons d'action**, **état** en direct,
  **journal**, lien vers **sa page** s'il en a une, **redémarrer**, **désinstaller** (réglages et données effacés).

![Onglet Plugins : Analyse audio, Égaliseur 10 bandes (déplié : état « À plat », boutons Bypass et À plat, « Ajoute l'égaliseur 10 bandes à la console »), Surface de contrôle MIDI et Enregistreur installés](docs/img/interface-plugins.png)

Plugins fournis :

| Plugin                | Rôle                                                                                         |
|-----------------------|----------------------------------------------------------------------------------------------|
| **Alerte de signal**  | Appelle une adresse web quand le son arrive, puis après un silence réglable : allumer un ampli ou lancer une scène Home Assistant (webhook), notification (ntfy.sh)… Corps JSON `{"event": "on", "level_db": -12.5}` en POST. Boutons de test. |
| **Enregistreur**      | Enregistre l'entrée en **WAV** ou **FLAC** (sans perte, 40 à 60 % de la taille du WAV ; format de la source) sur la carte SD, quand le son arrive ou à la demande, avec quelques secondes de **pré-enregistrement** ; fichiers découpés, plus anciens effacés au-delà de la place permise, arrêt si la carte se remplit. Voir ci-dessous. |
| **Analyse audio**     | Page de mesure de l'entrée (port 8941) : RMS et crête en dBFS, rapport signal/bruit, saturation, déséquilibre gauche/droite, composante continue, spectre FFT, ronflement secteur 50 Hz et harmoniques, diaphonie entre canaux. Voir ci-dessous. |
| **Égaliseur 10 bandes** | Ajoute à la console un égaliseur graphique 10 bandes (31 Hz à 16 kHz), avec son bypass et un indicateur de niveau par bande ; traitement fait par l'émetteur. Voir ci-dessous. |
| **Surface de contrôle MIDI** | Un contrôleur MIDI USB (Akai MPK mini…) règle l'égaliseur et le gain d'entrée avec ses boutons rotatifs, et démarre ou arrête l'enregistrement (manuel ou automatique) avec ses pads. Page de configuration (port 8942) : associations par apprentissage, activité MIDI, préréglage écrit dans le MPK mini. Voir ci-dessous. |
| **Discord**           | Diffuse l'entrée dans un **salon vocal Discord** par un bot : en permanence, quand le son arrive (quitte le salon après un silence réglable) ou à la demande ; se tait pendant les silences. Opus au débit du salon, chiffrement de bout en bout DAVE. Voir ci-dessous. |

### Plugin Discord

Le plugin passe par un **bot** Discord, jamais par un compte utilisateur : automatiser un compte personnel est
interdit par les conditions de Discord et le fait bannir. Pour créer le bot, une fois :

1. <https://discord.com/developers/applications> → **New Application** (nom affiché du bot, par exemple
   `AudioPiTx`) ;
2. onglet **Bot** → **Reset Token** → copier le **jeton** (il ne s'affiche qu'une fois ; le garder secret : il
   donne la main sur le bot). Aucun *Privileged Gateway Intent* n'est nécessaire ;
3. onglet **OAuth2** → **URL Generator** : cocher `bot`, puis les permissions **View Channels**, **Connect** et
   **Speak** ; ouvrir l'adresse générée et choisir le serveur (il faut y avoir le droit *Gérer le serveur*) ;
4. dans Discord : **Paramètres utilisateur → Avancés → Mode développeur**, puis clic droit sur le salon vocal →
   **Copier l'identifiant du salon**.

Dans l'onglet **Plugins** : ajouter **Discord** (l'installation des dépendances prend quelques minutes sur le
Pi 2), coller le **jeton** et l'**identifiant du salon** (ou son lien), choisir la présence (**en permanence**,
**quand le son arrive** ou **à la demande** avec les boutons *Rejoindre* / *Quitter*), **Appliquer**, activer.
La carte du plugin montre le salon, le nombre d'auditeurs, le format reçu, la latence réseau et le tampon.

Le son est converti en 48 kHz / 16 bits / stéréo (format imposé par Discord), encodé en Opus au débit du salon
(64 kbit/s sans boost, jusqu'à 384 kbit/s ; réglable) et chiffré de bout en bout (**DAVE**, obligatoire dans
les salons vocaux ; la carte affiche le code de confidentialité, le même que dans Discord). Retard ajouté par le
plugin : 60 à 150 ms, plus le réseau et le client Discord. Sur le Pi 2 : environ 45 % d'un cœur en diffusion
(un peu plus d'un dixième du processeur ; complexité Opus réglable), 2 % hors du salon. Sorti du salon par un
membre, le bot y revient au bout d'une minute (mode *en permanence*) : le désactiver dans la page pour qu'il
reste dehors. Bibliothèque système : `libopus0` (installée avec le plugin).

### Plugin Enregistreur

Réglages : démarrage **automatique** (quand le son dépasse le seuil, arrêt après un silence réglable) ou **à la
demande** ; format **WAV** ou **FLAC** (compression 0 à 8, 5 par défaut) ; pré-enregistrement (0 à 10 s gardées
avant le déclenchement, pour ne pas couper le début) ; durée d'un fichier, place maximale, place à laisser libre.
Les boutons de la carte (et de sa page, port 8940, rafraîchie toutes les 5 s) pilotent l'enregistrement **sans
redémarrer le plugin** (aussi depuis les pads d'un contrôleur MIDI, avec le plugin Surface de contrôle MIDI).

Tant que le plugin est **en marche** (qu'il enregistre ou non), la **console** montre aussi ses commandes, sur
une ligne au-dessus des vumètres : statut, détail (durée, taille et fichier pendant l'enregistrement ; seuil
et place libre sinon), **Enregistrer** / **Arrêter**, **Nouveau fichier**, interrupteur **Automatique**
(suspendre / reprendre) et lien **Fichiers** vers sa page. Plugin arrêté : la ligne disparaît. L'appli
[Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion) montre la même carte
en haut de son onglet Direct.

| Statut         | Signification                                                                              |
|----------------|--------------------------------------------------------------------------------------------|
| **En cours**   | Un fichier s'écrit (voyant rouge clignotant)                                               |
| **En attente** | L'automatique démarrera au son (au-dessus du seuil) ; ou **Enregistrer** attend le son de l'émetteur |
| **En pause**   | **Arrêter** pendant le son, en automatique : reprise au prochain son, après un silence     |
| **Arrêt**      | Rien ne démarrera seul (automatique suspendu, ou démarrage *à la demande*)                 |

| Bouton                        | Effet                                                                                   |
|-------------------------------|-----------------------------------------------------------------------------------------|
| **Démarrer**                  | Enregistre tout de suite, même sans son, jusqu'à **Arrêter**                             |
| **Arrêter**                   | Termine le fichier. En automatique, pendant le son : reprise seulement après un silence (sinon il redémarrerait aussitôt) |
| **Nouveau fichier**           | Coupe le fichier en cours et continue dans un nouveau, sans perdre un échantillon       |
| **Suspendre l'automatique**   | Plus de démarrage sur le son (l'enregistrement automatique en cours s'arrête)            |
| **Reprendre l'automatique**   | Démarrage sur le son de nouveau actif (le réglage *Démarrage* ne fixe que l'état au lancement) |

En FLAC, le fichier est encodé au fil de l'eau par le programme `flac` (installé avec le plugin) ; après une
coupure de courant il reste lisible. 96 kHz / 24 bits : environ 2 Go par heure en WAV. Mesuré sur le Pi 2 :
17 % d'un cœur en WAV, 33 % en FLAC (niveau 5).

### Plugin Analyse audio

Une page de mesure (lien **Ouvrir sa page**, port 8941) pour régler et vérifier la chaîne d'entrée. Elle mesure le
flux de l'émetteur, donc après le gain d'entrée et l'égaliseur : mettre l'égaliseur en **bypass** et le gain
d'entrée à 0 dB pour mesurer la carte seule.

| Mesure                     | Ce qui est affiché                                                                     |
|----------------------------|----------------------------------------------------------------------------------------|
| **Niveaux**                | RMS et crête en dBFS par canal (instantané, sur 1 s, crête maximale), facteur de crête, historique de 60 s |
| **Rapport signal/bruit**   | Niveau moyen du son face au bruit de fond. Bruit : estimé seul dans les silences de la dernière minute, ou **mesuré** (bouton *Mesurer le bruit de fond*, 5 s, source coupée) et retenu. Plage dynamique (sinus pleine échelle / bruit) |
| **Sinus de test**          | Quand un sinus domine nettement (plus de 99 % de la puissance, fréquence et niveau stables depuis 3 s : générateur, appli de téléphone… ; la musique ne compte pas) : fréquence, niveau, THD (harmoniques 2 à 10, au-dessus de 165 Hz avec la FFT de 8192 points), THD + bruit et rapport signal/bruit sur 20 Hz – 20 kHz |
| **Saturation**             | Nombre d'écrêtages (3 échantillons de suite ou plus à pleine échelle) et d'échantillons, et saturation signalée par l'émetteur à l'entrée (carte ou gain) |
| **Déséquilibre G/D**       | Écart de niveau en dB et corrélation entre canaux, sur les 30 dernières secondes de son |
| **Composante continue**    | Moyenne de chaque canal sur 1 s, en dBFS et en % de la pleine échelle ; alerte au-delà d'un seuil (−60 dBFS) |
| **Spectre FFT**            | 4 096 à 32 768 points (fenêtre de Kaiser), échelle logarithmique, maxima, repères du secteur, lecture au survol |
| **Ronflement secteur**     | Raies à 50 Hz (ou 60 Hz) et à leurs multiples jusqu'à 1 kHz, mesurées sur 1 s (résolution 1 Hz). Une raie compte si elle dépasse de 10 dB le bruit voisin et tombe sur un multiple exact du secteur (secteur à 0,2 Hz près : les notes de musique voisines, comme le sol grave à 49 Hz, sont écartées). Les mêmes raies doivent être là depuis 10 s ; pendant le son, il en faut au moins deux, dont une des trois premières (50, 100 ou 150 Hz) ; alerte au-delà de −90 dBFS par raie |
| **Diaphonie**              | Part d'un canal retrouvée dans l'autre, globale, sur le sinus et par bande d'octave : mesurée automatiquement quand **un seul canal reçoit du son** (l'autre au moins 30 dB plus bas, par exemple relié à la masse). Seule la part cohérente compte : le bruit de fond de l'autre canal ne fausse pas le résultat (limite de mesure affichée) |

La carte du plugin résume les mesures et les alertes même page fermée ; l'analyse fine (spectre, sinus,
diaphonie) ne tourne à pleine cadence que page ouverte. Paquet système : `python3-numpy` (installé avec le plugin).
Processeur, page fermée / ouverte : Pi 3 9 % / 18 % d'un cœur, Pi 2 18 % / 39 %, à 96 kHz / 24 bits.

![Page du plugin Analyse audio sur un Pi 3 pendant de la musique : RMS −24 dBFS, facteur de crête 13 dB, canaux équilibrés (corrélation 0,95), spectre de la musique, aucun ronflement ni sinus de test détecté](docs/img/plugin-analyse.png)

### Plugin Égaliseur 10 bandes

Installé et activé, il ajoute à la console, sous l'égaliseur paramétrique, un **égaliseur graphique** : une bande
par octave (31, 63, 125, 250, 500 Hz, 1, 2, 4, 8 et 16 kHz), ±12 dB par pas de 0,5 dB, un bouton rotatif et un
**indicateur de niveau** par bande, **À plat** et **Bypass**. Il agit après l'égaliseur paramétrique et chacun a
son bypass : les deux marchent ensemble ou séparément (l'un en bypass et l'autre actif, les deux en bypass, les
deux actifs) ; la pastille de l'en-tête dit lequel agit sur le son.

- Boutons rotatifs comme ceux du paramétrique (glisser, molette, flèches, double-clic : 0 dB) ; changements
  appliqués en direct, sans clic, enregistrés avec le reste de l'égaliseur (`GEQ_BYPASS`, `GEQ_1` à `GEQ_10`).
- Indicateurs : niveau du son de chaque bande en sortie (après les deux égaliseurs), une octave de large.
- La carte du plugin (onglet Plugins) montre son état (en service, en bypass, bandes réglées) et a deux boutons :
  **Bypass** et **À plat** ; le plugin MIDI et l'appli [Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion)
  peuvent aussi le piloter.
- **Désactiver** le plugin retire l'égaliseur du son et de la console en gardant ses réglages ;
  le **désinstaller** les remet à plat.

Le filtrage est fait par l'émetteur (en C, comme le paramétrique) : un plugin ne reçoit qu'une copie du son et
ne peut pas le modifier. Le plugin déclare ce traitement (`"dsp": ["geq10"]` dans son `plugin.json`) ; la page
web le met en service tant que le plugin est activé (`GEQ_ON`), et le plugin lui-même ne fait que publier son
état et répondre à ses boutons. Bandes à 0 dB et bypass établi : rien n'est calculé. Processeur de l'émetteur
sur un Pi 2, à 96 kHz / 24 bits : voir *Détails techniques*.

### Plugin Surface de contrôle MIDI

Brancher le contrôleur en USB sur le Pi (il est reconnu en quelques secondes, et retrouvé s'il est débranché puis
rebranché), installer le plugin puis l'activer. Sa page (lien **Ouvrir sa page**, port 8942) montre le dessin du
contrôleur avec la fonction de chaque bouton et sa valeur ; un clic sur un bouton ou un pad change sa fonction, et
**Apprendre** associe une fonction à la prochaine commande touchée sur le contrôleur (CC, note ou pitch bend, sur
n'importe quel canal). Le panneau **Activité MIDI** affiche ce que le contrôleur envoie.

| Fonction                    | Commande                                                                          |
|-----------------------------|-----------------------------------------------------------------------------------|
| **Gain d'entrée, gain général** | Bouton rotatif : −24 à +12 dB par pas de 0,5 dB                              |
| **Bandes 1 à 4**            | Bouton rotatif : gain (±12 dB), fréquence (bornes de la bande, échelle logarithmique), largeur Q ; pad : kill, hors service |
| **Bande choisie**           | Quatre pads choisissent la bande ; trois boutons rotatifs règlent alors son gain, sa fréquence ou son Q, un pad son kill |
| **Bypass, égaliseur à plat**| Pad : bypass marche / arrêt ; les 4 bandes à 0 dB, sans kill ni bande hors service |
| **Égaliseur 10 bandes**     | Bouton rotatif : gain de chaque bande (±12 dB) ; pad : bypass, à plat (si son plugin est activé) |
| **Enregistreur**            | Pad : démarrer / arrêter, automatique marche / arrêt, nouveau fichier (s'il est installé et en marche) |

Associations par défaut (préréglage AudioPiTx du MPK mini) : K1 à K4 gain des bandes 1 à 4, K5 gain d'entrée,
K6 gain général, K7 et K8 fréquence et Q de la bande choisie ; pads 1 à 4 de la banque A : kill des bandes 1 à 4,
pad 5 : bypass, 6 : nouveau fichier, 7 : enregistrer / arrêter, 8 : automatique ; banque B : pads 1 à 4 choisissent
la bande, pad 5 : égaliseur à plat.

Avec un **Akai MPK mini mk2**, la page lit les 4 programmes mémorisés dans le contrôleur (SysEx) et peut :
**Utiliser ce programme** (les associations suivent ses boutons et ses pads), ou **Écrire le préréglage AudioPiTx**
dans un programme : pads sur le canal 10 (notes 36 à 51, sans maintien), boutons rotatifs en CC 70 à 77, canal et
octave du clavier gardés. Les pads ne jouent alors pas de notes du clavier, et le joystick (CC 1) ne tourne aucun
bouton. L'original est sauvegardé avant la première écriture (**Remettre l'original**), et chaque écriture est
relue pour vérification. Écrire ou remettre un programme le rend actif sur le MPK mini ; pour en changer,
maintenir **PROG SELECT** et toucher le pad du même numéro (**PROG CHANGE** ne change pas de programme : les pads
envoient alors des messages de changement de programme).
Si le contrôleur envoie sur un canal où rien n'est associé (un autre programme), la page le signale.

Réglages : contrôleur (auto : le premier branché, un MPK mini en priorité ; ou une partie de son nom), boutons
rotatifs **direct** (le réglage suit le bouton) ou **rattrapage** (le bouton n'agit qu'en passant par la valeur
actuelle : pas de saut si le réglage a été changé depuis la page ou l'appli). Les changements sont envoyés au plus
20 fois par seconde, appliqués en direct sans clic, et suivis aussitôt par la console de la page web. Le plugin lit le
MIDI brut d'ALSA (`/dev/snd/midiC*D*`, groupe `audio`), sans bibliothèque ; processeur négligeable.

![Page du plugin Surface de contrôle MIDI : dessin de l'Akai MPK mini avec la fonction et la valeur de chaque bouton rotatif et de chaque pad](docs/img/plugin-midi.png)

**Sécurité.** Chaque plugin tourne dans son propre service (`audiopitx-plugin-ID`), sous un **utilisateur sans
droits créé par systemd** (`DynamicUser`) : système en lecture seule, son propre code compris ; pas d'accès aux
réglages d'AudioPiTx ni aux autres plugins, sauf ce que son champ `api` déclare (affiché dans le catalogue) ; pas d'accès aux périphériques, sauf groupes demandés (`gpio`, `i2c`…) ;
mémoire limitée à 300 Mo ; priorité plus basse que l'émetteur et les flux ; `/dev/shm` en lecture seule, processus
des autres services invisibles. La page web n'écrit dans le dossier du plugin et n'en lit les fichiers qu'en
refusant liens et tubes nommés. Les dépendances Python s'installent sous
l'utilisateur `nobody`, jamais en root. Un plugin peut tout de même utiliser le réseau et lire le son :
**n'installez que des plugins de confiance** (de préférence par une adresse `https://`), et protégez la page par un
mot de passe si le réseau est partagé : il protège aussi les pages des plugins.

### Écrire un plugin

Un dossier (ou une archive ZIP de ce dossier) avec un fichier `plugin.json` et le programme :

```json
{
  "id": "mon-plugin",
  "name": "Mon plugin",
  "version": "1.0.0",
  "author": "Moi",
  "description": "Ce qu'il fait, en une ou deux phrases (affiché dans la page).",
  "exec": ["python3", "main.py"],
  "settings": [
    {"key": "SEUIL_DB", "label": "Seuil (dBFS)", "type": "number", "min": -90, "max": 0, "step": 1, "default": -50,
     "help": "Texte d'aide sous le champ"},
    {"key": "ADRESSE", "label": "Adresse à appeler", "type": "url", "required": true},
    {"key": "MODE", "label": "Mode", "type": "select", "default": "a", "options": [["a", "Premier"], ["b", "Second"]]}
  ],
  "actions": [{"id": "test", "label": "Tester", "confirm": "Envoyer un test ?"}],
  "web_port": 8950,
  "groups": [],
  "requires": []
}
```

| Champ        | Rôle                                                                                       |
|--------------|--------------------------------------------------------------------------------------------|
| `id`         | Identifiant unique : 2 à 32 caractères `a-z`, `0-9`, `-`                                    |
| `exec`       | Commande lancée dans le dossier du plugin : `python3`, `sh`, `bash` ou un programme du plugin, puis ses arguments |
| `settings`   | Réglages de la page (40 max) : `key` (MAJUSCULES, passée en **variable d'environnement**), `label`, `type` (`text`, `password`, `number`, `bool`, `select`, `url`), `default`, `help`, `required` ; `min`, `max`, `step` (nombres), `options` (choix), `maxlength` (textes) |
| `actions`    | Boutons de la page (8 max) ; le plugin les lit avec `ap.command()`                          |
| `web_port`   | Port de la page du plugin (lien « Ouvrir sa page »), ou clé du réglage qui le contient      |
| `apt`        | Paquets Debian nécessaires (10 max, par exemple `["flac"]`) : installés avec le plugin, en root par la page, jamais par le plugin |
| `groups`     | Accès matériel : `audio`, `gpio`, `i2c`, `spi`, `dialout`, `video`                         |
| `api`        | API de la page web permise : `eq` (lire et changer l'égaliseur et le gain d'entrée), `plugins` (voir les plugins installés et leur état, déclencher leurs actions). Le plugin reçoit un jeton propre (`AUDIOPITX_API_TOKEN`), valable même si la page a un mot de passe, et limité à ce qu'il déclare |
| `dsp`        | Traitement de l'émetteur mis en service tant que le plugin est activé : `geq10` (égaliseur 10 bandes) |
| `requires`   | Programmes système nécessaires (`ffmpeg`…) : le plugin ne s'active pas s'ils manquent (à installer avec `apt`) |
| `requirements.txt` | (fichier à côté de `plugin.json`) dépendances Python, installées dans un environnement propre au plugin |

La bibliothèque `audiopitx_plugin` (Python standard, déjà dans le chemin du plugin) fait le reste :

```python
import audiopitx_plugin as ap

seuil = ap.setting("SEUIL_DB", -50, float)     # réglage de la page (str par défaut, ou int, float, bool)
ap.log("démarrage")                            # journal, visible dans la page

with ap.Audio() as audio:                      # copie du flux de l'émetteur, après l'égaliseur
    for pkt in audio:                          # un paquet VBAN toutes les ~2,5 ms ; None après 1 s sans son
        if pkt is None:
            continue
        pkt.pcm, pkt.rate, pkt.bits, pkt.ch    # PCM entrelacé, petit-boutiste, 16 ou 24 bits
        if ap.command() == "test":             # bouton d'action pressé
            ...
        ap.status("En marche", ok=True, Niveau=f"{ap.peak_db():.0f} dBFS")   # état affiché (à republier < 30 s)
```

Aussi : `ap.level()` (niveaux et format publiés par l'émetteur 20 fois par seconde), `ap.peak_db()`,
`ap.STATE_DIR` (données conservées : `/var/lib/private/audiopitx-plugin-ID`), `ap.stopping` (arrêt demandé).
Avec `"api"` : `ap.eq()` et `ap.set_eq(b1_gain=3.0, bypass=0)` (clés de `/api/eq`, dont `geq_bypass` et
`geq_1` à `geq_10` pour l'égaliseur 10 bandes ; `geq_on` se lit seulement), `ap.plugins()` (plugins
installés, avec l'état publié par chacun, dont `status["data"]`), `ap.plugin_command("recorder", "start")` ; erreur :
`ap.ApiError`. Un plugin publie pour les autres un petit dictionnaire avec `ap.status(..., data={"recording": True})`.
Pour un plugin dans un autre langage : réglages en variables d'environnement, état dans
`$RUNTIME_DIRECTORY/status.json` (`{"t": heure_unix, "text": "…", "ok": true, "items": [["clé", "valeur"]]}`),
actions dans `$RUNTIME_DIRECTORY/cmd`, flux audio : écrire chaque seconde le port UDP local où recevoir les paquets
VBAN dans `$RUNTIME_DIRECTORY/monitor` (SDK 1.2 ; avant : `/dev/shm/audiopitx-monitor-plugin-ID`). Page propre au
plugin (`http.server`) : appeler `if not ap.web_guard(self): return` au début de `do_GET` et `do_POST`, pour lui
appliquer le mot de passe et le contrôle du nom de la page web ; `ap.SEC_HEADERS` (en-têtes contre l'affichage
dans un cadre) à ajouter aux réponses. Les exemples complets sont dans [`plugins/`](plugins/).

Essai sur le Pi sans passer par la page :
```bash
cd plugins/mon-plugin && PYTHONPATH=/opt/audiopitx-plugins/lib AUDIOPITX_PLUGIN_ID=essai SEUIL_DB=-40 python3 main.py
```

---

## 7. Vérifications en ligne de commande

```bash
arecord -l                                   # la carte "I2S-ADC" doit apparaître
systemctl status audiopitx-emitter audiopitx-web audiopitx-sendspin
journalctl -u audiopitx-emitter -f
journalctl -u audiopitx-sendspin -f          # passerelle Sendspin : connexion de MA, début/fin de flux
cat /dev/shm/audiopitx-sendspin.json         # état de la passerelle Sendspin
journalctl -u audiopitx-dlna -f              # DLNA : lecteurs trouvés, lectures, relances
cat /dev/shm/audiopitx-dlna.json             # état du flux DLNA (lecteurs, auditeurs)
curl -s http://localhost:8930/s/wav/none/0/test/x.wav | head -c 3000000 > dlna.wav   # 5 s du flux DLNA
cat /dev/shm/audiopitx-level                 # niveaux et compteurs publiés par l'émetteur (20/s)
cat /etc/default/audiopitx-eq                # réglage enregistré de l'égaliseur
systemctl list-units 'audiopitx-plugin-*'    # plugins installés et leur état
journalctl -u audiopitx-plugin-recorder -f   # journal d'un plugin

# Enregistrer 5 s directement depuis la carte (l'émetteur l'occupe : l'arrêter d'abord)
sudo systemctl stop audiopitx-emitter
arecord -D hw:CARD=I2SADC,DEV=0 -f S32_LE -r 96000 -c 2 -d 5 test.wav
sudo systemctl start audiopitx-emitter

# Tests de l'égaliseur (sans carte son)
gcc -O2 -o /tmp/test_dsp emitter/test_dsp.c -lasound -lm && /tmp/test_dsp
```

---

## 8. Dépannage

| Symptôme                                         | Cause probable                                          |
|--------------------------------------------------|---------------------------------------------------------|
| Pas de carte `I2S-ADC` dans `arecord -l`         | Overlay non chargé : vérifier `/boot/firmware/config.txt` (`dtparam=i2s=on`, `dtoverlay=i2s-adc-slave`) |
| `arecord` bloque / « Input/output error »        | Pas d'horloges : carte pas en **Master**, BCK/LRCK inversés, ou carte non alimentée |
| Son trop rapide/lent ou haché                    | Carte à quartz : fréquence de la page ≠ cavalier de la carte |
| Bruit fort, son « numérique »                    | Format I2S / left-justified mal réglé                   |
| « Pas de signal I2S » sur la page                | Aucun échantillon depuis 1 s : carte pas en **Master**, non alimentée, BCK/LRCK mal branchés |
| PCM1802 : « Pas de signal I2S »                  | POW pas à 3,3 V (veille), MD0/MD1 pas à 3,3 V (carte esclave), SCK pas sur la broche 7, ou Pi 5 ; journal : `journalctl -u audiopitx-emitter` |
| PCM1802 : silence ou bruit à 88,2/96 kHz seulement | OSR à 1 : le relier à GND                             |
| Vumètre au plancher, pas d'erreur                | DOUT mal branché (GPIO20 / broche 38) ou pas de signal  |
| Voyant de saturation en **sortie** seulement     | Égaliseur ou gain trop poussés : baisser le gain général |
| Craquements, « débordements ALSA » qui augmentent | Tampon ALSA → 4096, période → 512 ; utiliser l'Ethernet |
| « Paquets perdus, réseau lent » qui augmentent   | Réseau trop lent pour le flux VBAN (Wi-Fi chargé, Pi loin de la box) : Ethernet, ou 16 bits / 48 kHz. La capture, l'écoute, Sendspin, DLNA et les plugins ne sont pas touchés |
| Paquets UDP/s à 0                                | Service arrêté : voir le journal sur la page            |
| Alimentation « sous-tension »                    | Alimentation 5 V trop faible ou câble trop fin (voir § 1 pour chaque modèle) |
| Pi 3, 4 ou 5 en Wi-Fi : trous dans le son        | L'économie d'énergie du Wi-Fi est coupée par AudioPiTx sur tous les réseaux, à chaque démarrage. Vérifier : `iw wlan0 get power_save` doit répondre `off`. Sinon passer en Ethernet, ou rapprocher le Pi de la box |
| Pi injoignable après un changement de box        | Attendre le point d'accès de secours `AudioPiTx-XXXX` (2 min par défaut), s'y connecter : la page s'ouvre (`http://10.42.0.1`) |
| Téléphone : connexion au point d'accès impossible | Le point d'accès est en WPA2 seul : oublier le réseau sur le téléphone et s'y reconnecter |
| Carte Wi-Fi absente de l'onglet Système          | Pi sans Wi-Fi (Pi 2), ou système sans NetworkManager |
| Point d'accès : mot de passe oublié              | Brancher le Pi en Ethernet : carte Wi-Fi de l'onglet Système (œil), ou `sudo cat /etc/default/audiopitx-wifi` |
| Sendspin « En attente de MA »                    | Music Assistant < 2.11, autre sous-réseau (mDNS non relayé), port 8928 filtré |
| Sendspin « Non installé »                        | Relancer `sudo ./install.sh` avec un accès internet     |
| Entrée Sendspin absente des sources de MA        | Entrée pas encore approuvée dans MA, ou *Appairage obligatoire* sans appairage |
| DLNA : aucun lecteur trouvé                      | Lecteur éteint ou en veille profonde, autre sous-réseau (SSDP non relayé), pare-feu (UDP 1900) |
| DLNA : le lecteur refuse ou s'arrête aussitôt    | Format ou taille annoncée non acceptés : essayer LPCM 16 bits, MP3, puis une autre taille |
| DLNA : Lecteur Windows Media absent de la liste  | Lecteur fermé, ou *Autoriser le contrôle à distance* non coché ; réseau Windows en profil *Public* |
| DLNA : « annonces impossibles (port 1900 occupé) » | Un autre serveur DLNA tourne sur le Pi (minidlna…) : l'arrêter |
| DLNA : FLAC, MP3, 16 bits grisés                 | ffmpeg absent : relancer `sudo ./install.sh` avec un accès internet |
| Plugin : « Installation impossible »             | Message affiché : `plugin.json` invalide, archive sans `plugin.json` à la racine (ou dans un seul dossier), pip sans accès internet |
| Plugin « Arrêté sur erreur »                     | Voir son journal (onglet Plugins) ; un plugin qui plante 5 fois en 2 min n'est plus relancé : **Redémarrer** |
| Plugin : pas de son (`ap.Audio` ne reçoit rien)  | Émetteur arrêté, ou 8 plugins lisent déjà le son (maximum)  |
| Discord : « Jeton du bot refusé »                | Jeton recopié incomplet, ou régénéré depuis (*Reset Token*) : coller le nouveau |
| Discord : « salon introuvable »                  | Bot pas invité sur ce serveur, ou identifiant d'un autre salon (copier celui du salon **vocal**) |
| Discord : « permissions … manquantes »           | Rôle du bot sans *Se connecter* / *Parler* dans ce salon (réglages du salon → Permissions) |
| Discord : le bot est dans le salon, muet         | Son sous le seuil (*Se taire pendant les silences*), ou salon de conférence : lui donner la parole |

---

## Fichiers

| Fichier                          | Rôle                                                                   |
|----------------------------------|------------------------------------------------------------------------|
| `TODO.md`                        | Feuille de route : les prochains chantiers du projet                   |
| `install.sh`                     | Installation complète, mise à jour et migration depuis vban-pi         |
| `emitter/audiopitx_emitter.c`    | Émetteur : capture ALSA, égaliseur, paquets VBAN, niveaux, copies locales, horloge SCKI des cartes sans quartz |
| `emitter/test_dsp.c`             | Tests des égaliseurs (bandes, kill, bypass, 10 bandes, transitions, indicateurs) |
| `i2s-adc-slave.dts`              | Overlay I2S (carte maître, pilote générique `adau7002`)                |
| `audiopitx-emitter.conf`         | Configuration par défaut → `/etc/default/audiopitx-emitter`            |
| `audiopitx-eq.conf`              | Égaliseur par défaut (plat) → `/etc/default/audiopitx-eq`              |
| `audiopitx-sendspin.conf`        | Réglages Sendspin par défaut (désactivé) → `/etc/default/audiopitx-sendspin` |
| `audiopitx-dlna.conf`            | Réglages DLNA par défaut (désactivé) → `/etc/default/audiopitx-dlna`   |
| `audiopitx-emitter.service`      | Service de l'émetteur                                                  |
| `audiopitx-web.service`          | Service de la page web (port 80)                                       |
| `audiopitx-sendspin.service`     | Service de la passerelle Sendspin                                      |
| `audiopitx-dlna.service`         | Service du flux DLNA                                                   |
| `audiopitx-wifi.service`         | Service du point d'accès Wi-Fi de secours                              |
| `dlna/audiopitx_dlna.py`         | Flux DLNA : SSDP, serveur de médias, envoi vers les lecteurs (Python standard) |
| `sendspin/audiopitx_sendspin.py` | Passerelle Sendspin (rôle source, bibliothèque `aiosendspin`)          |
| `sendspin/requirements.txt`      | Versions figées d'`aiosendspin` et de ses dépendances                  |
| `web/audiopitx_web.py`           | Serveur web (Python standard, aucune dépendance)                       |
| `web/audiopitx_plugins.py`       | Gestion des plugins : installation, services isolés, réglages, état     |
| `web/audiopitx_wifi.py`          | Wi-Fi (NetworkManager) : réseaux, pays, point d'accès de secours (service `--watchdog`) |
| `web/audiopitx_backup.py`        | Sauvegarde et restauration de la configuration (fichier JSON)          |
| `web/index.html`                 | Page web : console (écoute, égaliseur), statut, flux & réglages, plugins, système |
| `plugins/sdk/audiopitx_plugin.py`| Bibliothèque des plugins (réglages, état, niveaux, flux audio, actions) |
| `plugins/signal-webhook/`, `plugins/recorder/`, `plugins/analyzer/`, `plugins/eq10/`, `plugins/midi/`, `plugins/discord/` | Plugins fournis : Alerte de signal, Enregistreur, Analyse audio, Égaliseur 10 bandes, Surface de contrôle MIDI, Discord |

### Détails techniques
- Le noyau Raspberry Pi n'inclut pas de pilote `wm8782` : l'overlay utilise le codec générique
  `adau7002` (capture I2S sans registres), suffisant puisque la WM8782 et la PCM1802 se règlent par cavaliers.
  L'overlay vise le contrôleur I2S esclave d'horloge (`i2s_clk_consumer`) : celui du BCM2835 sur Pi 2 à 4,
  le second contrôleur I2S du RP1 (`rp1_i2s1`, pilote DesignWare) sur Pi 5 ; dans les deux cas sur les
  GPIO 18 à 21 et sous le nom de carte `I2S-ADC`. Vérifié en l'appliquant (`fdtoverlay`) aux arbres
  matériels de trixie : Pi 2, 3, 3 B+, Zero 2 W, 4, 400, CM4, 5, 500 et CM5.
- **Horloge SCKI de la PCM1802** : produite par l'émetteur lui-même, qui programme GPCLK0 (source PLLD,
  diviseur fractionnaire MASH 1) et met GPIO4 en fonction GPCLK0 (`/dev/mem`, le service tourne en root), avant
  d'ouvrir la capture ; à l'arrêt, horloge coupée et GPIO4 rendu en entrée. Pas par l'arbre matériel : le pilote
  d'horloges du noyau choisit lui-même la source la plus juste, souvent PLLH, l'horloge HDMI, qui change avec
  l'écran branché (essayé sur Pi 2). Réglage `ADC_MCLK` (`auto`, `0`, `1`) dans `/etc/default/audiopitx-emitter`.
- **`audiopitx-emitter`** remplace `vban_emitter` ([quiniouben/vban](https://github.com/quiniouben/vban)),
  avec des paquets identiques (en-tête VBAN, 239 trames par paquet en 24 bits stéréo, 256 en 16 bits) :
  - il lit la carte directement en `S32_LE`, sans dsnoop ni conversion, par périodes entières de
    256 trames (2,7 ms à 96 kHz, réglable) : le processus dort entre deux périodes. Le tampon ALSA
    (2048 ou 4096 trames) n'est qu'une marge contre les débordements : il n'ajoute pas de retard. L'ancienne chaîne (`vban_emitter` sur
    dsnoop + `arecord` pour le vumètre) attendait en boucle active et occupait **deux cœurs à 100 %** ;
    `audiopitx-emitter` utilise environ **15 % d'un cœur**, égaliseur 4 bandes compris ;
  - égaliseur 10 bandes et indicateurs, mesurés sur un Pi 2 à 96 kHz / 24 bits (calcul de l'égaliseur seul,
    en % d'un cœur, sans page ouverte / avec une page qui affiche les indicateurs) : paramétrique seul 8,6 / 11,8 ;
    10 bandes en bypass 8,7 / 19,2 ; 10 bandes réglées 15,9 / 26,5 ; le reste de l'émetteur (capture, paquets)
    ajoute environ 7 %. Les filtres passent par blocs, les deux voies ensemble (le Cortex-A7 du Pi 2 n'exécute
    pas dans le désordre : deux calculs indépendants à la fois l'occupent mieux). Les niveaux par bande ne sont
    calculés que tant que la page web rafraîchit `/run/audiopitx/bands` (un navigateur affiche la console) ;
  - égaliseur en double précision (filtres biquadratiques du *Audio EQ Cookbook*), réglages lissés
    sur ~10 ms, fondu de 20 ms pour chaque bypass ; les deux égaliseurs en bypass établi (ou le 10 bandes
    absent ou à plat), les échantillons sont recopiés tels quels ;
  - copies locales du flux : la page web (`/run/audiopitx/monitor`), la passerelle Sendspin
    (`/dev/shm/audiopitx-monitor-sendspin`) et le flux DLNA (`/dev/shm/audiopitx-monitor-dlna`) écrivent le port UDP local où elles attendent les paquets et
    le rafraîchissent chaque seconde ; `audiopitx-emitter` relit ces fichiers toutes les 100 ms et n'envoie de
    copie que s'ils ont moins de 3 s. Flux VBAN arrêté (`VBAN_ENABLED=0`, ou en direct par
    `/run/audiopitx/vban`, écrit par la page) : les paquets ne partent plus vers Music Assistant, les copies
    locales continuent ; une adresse VBAN introuvable n'arrête alors plus l'émetteur. Les plugins (`/run/audiopitx-plugin-ID/monitor`, 8 au plus) sont
    découverts toutes les 0,5 s. Ces fichiers, écrits par des services sans droits, ne sont lus que s'ils sont
    ordinaires (ni lien, ni tube nommé). Les fichiers de commande des services root (égaliseur en cours, VBAN,
    écoute, Wi-Fi, appairage Sendspin) sont dans `/run/audiopitx`, où seul root écrit. Le navigateur reçoit les paquets VBAN bruts (`/api/listen`),
    les décode et les joue par Web Audio (environ 15 % d'un cœur pour Python pendant l'écoute) ;
  - passerelle Sendspin : `aiosendspin` 14 (la bibliothèque de Music Assistant 2.11.1) gère le
    chiffrement Noise, l'appairage et la synchronisation d'horloge ; la passerelle regroupe les
    paquets VBAN en blocs d'environ 20 ms horodatés à l'heure de capture (horloge d'échantillons
    continue, recalée en douceur) : le PCM VBAN est déjà au format Sendspin, rien n'est converti.
    Identité et appairages : `/var/lib/audiopitx-sendspin` ;
  - flux DLNA (`audiopitx-dlna`, Python standard) : annonces et recherches SSDP (UDP 1900), serveur de
    médias UPnP (ContentDirectory, ConnectionManager), point de contrôle (AVTransport, RenderingControl)
    et flux HTTP (port 8930). Le PCM VBAN devient un flux WAV ou LPCM par simple ajout d'un en-tête
    (ou inversion d'octets pour le LPCM) ; FLAC, MP3 et rééchantillonnage passent par un processus
    `ffmpeg` par lecteur. Chaque lecteur a sa file d'attente (≈ 3,7 s) : s'il lit plus lentement que
    la source, les paquets les plus anciens sont perdus. Identifiant UPnP et préférences des lecteurs :
    `/var/lib/audiopitx-dlna` ;
  - réglage en cours lu dans `/run/audiopitx/eq` (écrit par la page web, mémoire vive), sinon dans
    `/etc/default/audiopitx-eq` (écrit 2 s après le dernier changement, pour épargner la carte SD) ;
  - envoi VBAN sans attente : si le réseau est saturé (Wi-Fi lent), le paquet est abandonné et compté
    (« paquets perdus ») au lieu de bloquer l'émetteur ; la capture ne déborde pas et les autres flux
    (écoute, Sendspin, DLNA, plugins) restent continus ;
  - niveaux d'entrée et de sortie, compteurs (paquets, paquets perdus, erreurs d'envoi, débordements) publiés
    20 fois par seconde dans `/dev/shm/audiopitx-level`, lus par la page web : plus de second lecteur
    audio pour le vumètre ;
  - priorité temps réel modérée (`SCHED_FIFO` 20) pour ne pas déborder si le Pi est chargé.
- Les commandes de la page (POST) exigent l'en-tête `X-AudioPiTx` : un autre site ouvert dans le
  navigateur ne peut pas éteindre le Pi à votre insu.

---

## Licence

[MIT](LICENSE). Bibliothèques utilisées, installées sur le Pi par `install.sh` (non incluses dans le dépôt) :
- [alsa-lib](https://github.com/alsa-project/alsa-lib) (LGPL-2.1), pour la capture audio de l'émetteur ;
- [aiosendspin](https://github.com/Sendspin/aiosendspin) (Apache-2.0) et ses dépendances, dont
  `cpace` (Apache-2.0), `noiseprotocol` (MIT), `aiohttp` et `zeroconf`, pour la passerelle Sendspin ;
- [FFmpeg](https://ffmpeg.org/) (paquet Debian, LGPL/GPL), facultatif, pour les formats DLNA FLAC, MP3 et 16 bits.
