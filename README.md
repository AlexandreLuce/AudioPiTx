# AudioPiTx : émetteur audio réseau VBAN et Sendspin pour Music Assistant (Raspberry Pi + ADC I2S)

**AudioPiTx** transforme un Raspberry Pi 2 équipé d'une carte ADC I2S **WM8782** (avec quartz 24,576 MHz)
en **entrée ligne réseau** pour **Music Assistant** : une platine, un préampli ou un lecteur CD branché
au Pi devient une source écoutable sur tous les lecteurs de la maison.

- **Deux flux, utilisables ensemble** : **VBAN** (UDP, plugin *VBAN Receiver* de Music Assistant) et
  **Sendspin** (protocole natif de Music Assistant 2.11+ : le Pi y apparaît comme entrée ligne, liaison chiffrée).
- **Haute résolution** : 96 kHz / 24 bits stéréo (ou 48 kHz, 16 bits), transmis sans conversion.
- **Égaliseur paramétrique 4 bandes** : gain, fréquence et largeur par bande, *kill* et bypass par bande,
  gain général, bypass au bit près ; réglages en direct, sans clic.
- **Page web** (port 80) : vumètres d'entrée et de sortie, **écoute du flux dans le navigateur**,
  réglages par flux, statut, redémarrage et extinction propre du Pi.
- **Léger** : émetteur en C, environ 15 % d'un cœur du Pi 2, égaliseur compris.

> **In English:** AudioPiTx turns a Raspberry Pi 2 with a WM8782 I2S ADC board into a network line input for
> [Music Assistant](https://music-assistant.io/). It streams the analog input at up to 96 kHz / 24-bit over
> **VBAN** (UDP) and **Sendspin** (Music Assistant's native protocol, as an encrypted Live Input), through a
> 4-band parametric equalizer with per-band kill and bypass. A built-in web interface (in French) shows input and
> output level meters, lets you listen to the stream in the browser, and configures each stream. The emitter is
> written in C (about 15 % of one core), the web server and the Sendspin bridge in Python; `install.sh` sets up
> everything on Raspberry Pi OS Lite.

```
 Source audio ──► ADC WM8782 ──I2S──► Raspberry Pi 2 ────────┬─ VBAN/UDP 6980 ───────────┬─► Music Assistant ──► lecteurs
 (ligne)          (maître, 96 kHz)    audiopitx-emitter      └─ Sendspin :8928 (option) ─┘
                                      (égaliseur) + page web :80
```

![AudioPiTx, onglet Console : vumètres d'entrée et de sortie, égaliseur](docs/img/interface-console.png)

---

## 1. Matériel

- Raspberry Pi 2 (v1.1 ou v1.2), alimentation 5 V / 2 A, carte microSD ≥ 8 Go
- Carte ADC I2S WM8782 **avec quartz 24,576 MHz**
- 5 fils Dupont femelle-femelle
- Câble Ethernet (le Pi 2 n'a pas de Wi-Fi intégré)

---

## 2. Branchements

### Tableau

| Carte WM8782          | Raspberry Pi 2       | Broche physique | Rôle                         |
|-----------------------|----------------------|-----------------|------------------------------|
| **BCK** / BCLK / SCK  | GPIO18 (PCM_CLK)     | **12**          | Horloge bit (ADC → Pi)       |
| **LRCK** / WS / LRCLK | GPIO19 (PCM_FS)      | **35**          | Horloge trame G/D (ADC → Pi) |
| **DOUT** / SD / DATA  | GPIO20 (PCM_DIN)     | **38**          | Données audio (ADC → Pi)     |
| **VCC 5V** *ou* 3V3   | 5 V *ou* 3,3 V       | **2** *ou* **1**| Alimentation (voir note)     |
| **GND**               | GND                  | **6** (ou 39)   | Masse                        |
| MCLK / SCKI           | *non connecté*       | –               | Fournie par le quartz        |

### Schéma du connecteur GPIO (vu de dessus, ports USB/Ethernet vers le bas)

```
               3V3  ( 1) ( 2)  5V ◄── VCC carte (entrée 5 V)
                    ( 3) ( 4)  5V
                    ( 5) ( 6)  GND ◄── GND carte
                    ( 7) ( 8)  
                    ( 9) (10)  
                    (11) (12)  GPIO18 ◄── BCK
                    (13) (14)  
                    (15) (16)  
                    (17) (18)  
                    (19) (20)  
                    (21) (22)  
                    (23) (24)  
                    (25) (26)  
                    (27) (28)  
                    (29) (30)  
                    (31) (32)  
                    (33) (34)  
   LRCK ──► GPIO19  (35) (36)  
                    (37) (38)  GPIO20 ◄── DOUT
               GND  (39) (40)  
```
Seules les broches utilisées (et les alimentations) sont nommées.
Variante : la masse peut aussi être prise en (39), à côté des signaux audio.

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

---

## 3. Système d'exploitation

**Raspberry Pi OS Lite (32-bit)** (sans bureau), installé avec **Raspberry Pi Imager** :

1. *Appareil* : Raspberry Pi 2 → *OS* : Raspberry Pi OS (other) → **Raspberry Pi OS Lite (32-bit)**.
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
- installe les dépendances et compile l'émetteur `audiopitx-emitter` (`emitter/audiopitx_emitter.c`) ;
- compile et active l'overlay `i2s-adc-slave` (Pi esclave I2S) ;
- désactive l'audio intégré (jack/HDMI) ;
- installe les services `audiopitx-emitter` et `audiopitx-web` (démarrage automatique) ;
- installe la passerelle Sendspin (`/opt/audiopitx-sendspin`, environnement Python séparé avec
  `aiosendspin`, téléchargé une fois : il faut un accès internet) ; son service `audiopitx-sendspin`
  ne tourne que si Sendspin est activé dans la page web.

### Mise à jour

Copier la nouvelle version du dépôt sur le Pi (comme ci-dessus), puis :
```bash
cd AudioPiTx && sudo ./install.sh
```
Les réglages (`/etc/default/audiopitx-emitter`, `/etc/default/audiopitx-eq`,
`/etc/default/audiopitx-sendspin`) sont conservés ; pas besoin de redémarrer le Pi. Depuis une version avec `vban_emitter`, le script retire l'ancien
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
audio (entrée → égaliseur → VBAN / Sendspin) résume l'état de chaque étage ; un clic mène à ses réglages.
Chaque zone a sa couleur et son bouton **Appliquer**, actif seulement après une modification (**Annuler**
revient aux valeurs enregistrées) :

1. **Source audio** (ambre, commune aux deux flux) : carte de capture, **fréquence** `96 kHz`,
   **résolution** `16 bits` pour commencer (puis `24 bits` si MA l'accepte), canaux, tampon ALSA.
2. **Flux VBAN** (turquoise) : **adresse de Music Assistant**, **port** `6980`, **nom du flux** `Stream1`
   (à reprendre à l'identique dans MA) ; paquets/s, débit et incidents en direct.
3. **Flux Sendspin** (violet) : voir *Sendspin (option)* plus bas.

Appliquer la source ou le flux VBAN redémarre l'émetteur (une à deux secondes de coupure, Sendspin compris).

![Flux & réglages : chaîne audio, zones Source audio, Flux VBAN et Flux Sendspin](docs/img/interface-flux.png)

En-tête : une pastille par flux (**VBAN**, **Sendspin**), l'égaliseur et le format transmis ; un clic
sur une pastille ouvre la zone correspondante. La page compte quatre onglets :

| Onglet       | Contenu                                                                                  |
|--------------|------------------------------------------------------------------------------------------|
| **Console**  | Vumètres **entrée** (ADC) et **sortie** (ce qui part sur le réseau) : crête, RMS, crête maintenue, voyant de saturation. **Écouter** : le flux envoyé, joué dans le navigateur. Égaliseur. |
| **Statut**   | Une rangée par flux. **VBAN** : paquets/s (attendu ≈ 401,7/s à 96 kHz en 24 bits, 375/s en 16 bits), débit, incidents (envois UDP refusés, débordements ALSA). **Sendspin** : connexion à Music Assistant, blocs audio/s, signal. **Raspberry Pi** : CPU de l'émetteur, température, durée d'émission. Puis paramètres ALSA réels et journal. |
| **Flux & réglages** | Chaîne audio, puis les zones Source audio, Flux VBAN et Flux Sendspin (voir ci-dessus). |
| **Système**  | Démarrer / arrêter / redémarrer l'émetteur ; état du Pi (modèle, système, mémoire, carte SD, **alimentation** : sous-tension détectée) ; **redémarrer** ou **éteindre** le Pi. |

Visez des crêtes d'entrée vers −6 dBFS ; en sortie, après égaliseur et gain, le voyant de
saturation ne doit pas s'allumer.

![Statut](docs/img/interface-statut.png)

### Écouter le flux

Bouton **Écouter** de la carte *Niveaux* : la page joue le flux exactement tel qu'il part vers Music
Assistant (après égaliseur et gain), avec un réglage de volume et un retard d'environ 0,3 s.
Tant qu'un navigateur écoute, `audiopitx-emitter` envoie une copie de chaque paquet au serveur web local, qui
la relaie ; sans auditeur, rien n'est copié. Débit vers le navigateur : environ 4,6 Mbit/s en 96 kHz
24 bits stéréo (prévoir le Wi-Fi ou l'Ethernet du réseau local, pas une connexion lente).

### Égaliseur

Quatre bandes paramétriques ; chacune a son gain, sa fréquence, sa largeur (Q), un bouton **Kill**
et un interrupteur **ON/BYP**.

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
  montre la réponse totale et, en trait fin, celle de chaque bande.
- Les changements s'appliquent **en direct** (moins de 100 ms, avec des transitions lissées : pas de
  clic) et sont **enregistrés automatiquement** 2 s après le dernier réglage
  (`/etc/default/audiopitx-eq`) : ils sont conservés au redémarrage.
- **Bypass** : le signal est transmis sans aucun traitement, identique au bit près à ce que fournit
  la carte (fondu de 20 ms au basculement).
- **Remise à zéro** : bandes et gain général à 0 dB, kill et bypass des bandes relâchés (fréquences,
  largeurs et formes conservées).
- Mise à jour depuis l'ancien égaliseur 3 bandes : `install.sh` conserve l'ancien réglage dans
  `/etc/default/audiopitx-eq.3bandes` et remet l'égaliseur à plat.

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

---

## 6. Music Assistant

*Paramètres → Fournisseurs → Ajouter → **VBAN Receiver*** (plugin de type source) :
- Port : `6980`
- Nom du flux : `Stream1`
- Adresse de l'émetteur : IP du Raspberry

Le flux apparaît comme source lisible sur n'importe quel lecteur de Music Assistant.
Si le plugin n'apparaît pas, mettez Music Assistant à jour. Si rien n'est lu en 96 kHz,
essayez 48 kHz (cavalier de la carte + page web) pour isoler le problème.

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

---

## 7. Vérifications en ligne de commande

```bash
arecord -l                                   # la carte "I2S-ADC" doit apparaître
systemctl status audiopitx-emitter audiopitx-web audiopitx-sendspin
journalctl -u audiopitx-emitter -f
journalctl -u audiopitx-sendspin -f          # passerelle Sendspin : connexion de MA, début/fin de flux
cat /dev/shm/audiopitx-sendspin.json         # état de la passerelle Sendspin
cat /dev/shm/audiopitx-level                 # niveaux et compteurs publiés par l'émetteur (20/s)
cat /etc/default/audiopitx-eq                # réglage enregistré de l'égaliseur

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
| Son trop rapide/lent ou haché                    | Fréquence de la page ≠ cavalier de la carte             |
| Bruit fort, son « numérique »                    | Format I2S / left-justified mal réglé                   |
| « Pas de signal I2S » sur la page                | Aucun échantillon depuis 1 s : carte pas en **Master**, non alimentée, BCK/LRCK mal branchés |
| Vumètre au plancher, pas d'erreur                | DOUT mal branché (GPIO20 / broche 38) ou pas de signal  |
| Voyant de saturation en **sortie** seulement     | Égaliseur ou gain trop poussés : baisser le gain général |
| Craquements, « débordements ALSA » qui augmentent | Tampon ALSA → 4096 ; utiliser l'Ethernet               |
| Paquets UDP/s à 0                                | Service arrêté : voir le journal sur la page            |
| Alimentation « sous-tension »                    | Alimentation 5 V trop faible ou câble trop fin          |
| Sendspin « En attente de MA »                    | Music Assistant < 2.11, autre sous-réseau (mDNS non relayé), port 8928 filtré |
| Sendspin « Non installé »                        | Relancer `sudo ./install.sh` avec un accès internet     |
| Entrée Sendspin absente des sources de MA        | Entrée pas encore approuvée dans MA, ou *Appairage obligatoire* sans appairage |

---

## Fichiers

| Fichier                          | Rôle                                                                   |
|----------------------------------|------------------------------------------------------------------------|
| `install.sh`                     | Installation complète, mise à jour et migration depuis vban-pi         |
| `emitter/audiopitx_emitter.c`    | Émetteur : capture ALSA, égaliseur, paquets VBAN, niveaux, copies locales |
| `emitter/test_dsp.c`             | Tests de l'égaliseur (bandes, kill, bypass, transitions)               |
| `i2s-adc-slave.dts`              | Overlay I2S (carte maître, pilote générique `adau7002`)                |
| `audiopitx-emitter.conf`         | Configuration par défaut → `/etc/default/audiopitx-emitter`            |
| `audiopitx-eq.conf`              | Égaliseur par défaut (plat) → `/etc/default/audiopitx-eq`              |
| `audiopitx-sendspin.conf`        | Réglages Sendspin par défaut (désactivé) → `/etc/default/audiopitx-sendspin` |
| `audiopitx-emitter.service`      | Service de l'émetteur                                                  |
| `audiopitx-web.service`          | Service de la page web (port 80)                                       |
| `audiopitx-sendspin.service`     | Service de la passerelle Sendspin                                      |
| `sendspin/audiopitx_sendspin.py` | Passerelle Sendspin (rôle source, bibliothèque `aiosendspin`)          |
| `sendspin/requirements.txt`      | Versions figées d'`aiosendspin` et de ses dépendances                  |
| `web/audiopitx_web.py`           | Serveur web (Python standard, aucune dépendance)                       |
| `web/index.html`                 | Page web : console (écoute, égaliseur), statut, flux & réglages, système |

### Détails techniques
- Le noyau Raspberry Pi n'inclut pas de pilote `wm8782` : l'overlay utilise le codec générique
  `adau7002` (capture I2S sans registres), suffisant puisque la WM8782 se règle par cavaliers.
- **`audiopitx-emitter`** remplace `vban_emitter` ([quiniouben/vban](https://github.com/quiniouben/vban)),
  avec des paquets identiques (en-tête VBAN, 239 trames par paquet en 24 bits stéréo, 256 en 16 bits) :
  - il lit la carte directement en `S32_LE`, sans dsnoop ni conversion, par périodes entières
    (tampon ÷ 4) : le processus dort entre deux périodes. L'ancienne chaîne (`vban_emitter` sur
    dsnoop + `arecord` pour le vumètre) attendait en boucle active et occupait **deux cœurs à 100 %** ;
    `audiopitx-emitter` utilise environ **15 % d'un cœur**, égaliseur 4 bandes compris ;
  - égaliseur en double précision (filtres biquadratiques du *Audio EQ Cookbook*), réglages lissés
    sur ~10 ms, fondu de 20 ms pour le bypass ; en bypass établi, les échantillons sont recopiés
    tels quels ;
  - copies locales du flux : la page web (`/dev/shm/audiopitx-monitor`) et la passerelle Sendspin
    (`/dev/shm/audiopitx-monitor-sendspin`) écrivent le port UDP local où elles attendent les paquets et
    le rafraîchissent chaque seconde ; `audiopitx-emitter` relit ces fichiers toutes les 100 ms et n'envoie de
    copie que s'ils ont moins de 3 s. Le navigateur reçoit les paquets VBAN bruts (`/api/listen`),
    les décode et les joue par Web Audio (environ 15 % d'un cœur pour Python pendant l'écoute) ;
  - passerelle Sendspin : `aiosendspin` 14 (la bibliothèque de Music Assistant 2.11.1) gère le
    chiffrement Noise, l'appairage et la synchronisation d'horloge ; la passerelle regroupe les
    paquets VBAN en blocs d'environ 20 ms horodatés à l'heure de capture (horloge d'échantillons
    continue, recalée en douceur) : le PCM VBAN est déjà au format Sendspin, rien n'est converti.
    Identité et appairages : `/var/lib/audiopitx-sendspin` ;
  - réglage en cours lu dans `/dev/shm/audiopitx-eq` (écrit par la page web, mémoire vive), sinon dans
    `/etc/default/audiopitx-eq` (écrit 2 s après le dernier changement, pour épargner la carte SD) ;
  - niveaux d'entrée et de sortie, compteurs (paquets, erreurs d'envoi, débordements) publiés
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
  `cpace` (Apache-2.0), `noiseprotocol` (MIT), `aiohttp` et `zeroconf`, pour la passerelle Sendspin.
