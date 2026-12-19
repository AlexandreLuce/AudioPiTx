# Transmetteur VBAN : Raspberry Pi 2 + ADC WM8782 → Music Assistant

Transforme un Raspberry Pi 2 équipé d'une carte ADC I2S **WM8782** (avec quartz 24,576 MHz)
en source audio réseau **VBAN**, reçue par le plugin *VBAN Receiver* de **Music Assistant**.
Un égaliseur 3 bandes avec gain général et bypass corrige le son avant l'envoi, et une page web
permet de tout régler, de surveiller le flux et les niveaux, et d'éteindre proprement le Pi.

```
 Source audio ──► ADC WM8782 ──I2S──► Raspberry Pi 2 ──VBAN/UDP 6980──► Music Assistant ──► lecteurs
 (ligne)          (maître, 96 kHz)    vban_send (égaliseur) + page web :8080
```

![Console : vumètres d'entrée et de sortie, égaliseur](docs/img/interface-console.png)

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
2. *Modifier les réglages* : nom d'hôte `vban`, utilisateur + mot de passe, **activer SSH**,
   fuseau horaire.
3. Écrire la carte, la mettre dans le Pi, brancher l'**Ethernet**, puis l'alimentation.
4. Dans votre box, **réserver une IP fixe** pour le Pi (bail DHCP statique).

---

## 4. Installation

Depuis votre ordinateur :
```bash
git clone git@github.com:<votre-compte>/<ce-depot>.git vban-pi
scp -r vban-pi vban@vban.local:
ssh vban@vban.local
```
Sur le Pi :
```bash
sudo apt update && sudo apt full-upgrade -y
cd vban-pi && sudo ./install.sh
sudo reboot
```

`install.sh` :
- installe les dépendances et compile l'émetteur `vban_send` (`emitter/vban_send.c`) ;
- compile et active l'overlay `i2s-adc-slave` (Pi esclave I2S) ;
- désactive l'audio intégré (jack/HDMI) ;
- installe les services `vban-emitter` et `vban-web` (démarrage automatique).

### Mise à jour

Copier la nouvelle version du dépôt sur le Pi (comme ci-dessus), puis :
```bash
cd vban-pi && sudo ./install.sh
```
Les réglages (`/etc/default/vban-emitter`, `/etc/default/vban-eq`) sont conservés ; pas besoin de
redémarrer le Pi. Depuis une version avec `vban_emitter`, le script retire l'ancien
`/etc/asound.conf` (dsnoop), devenu inutile.

> Les scripts doivent garder des fins de ligne LF : le fichier `.gitattributes` l'impose, même
> pour un dépôt cloné sous Windows.

---

## 5. Configuration (page web)

Ouvrir **http://vban.local:8080** (ou `http://IP-du-pi:8080`), onglet **Réglages** :

1. **IP de Music Assistant** : l'adresse de la machine où tourne Music Assistant.
2. **Port** : `6980` · **Nom du flux** : `Stream1` (à reprendre à l'identique dans MA).
3. **Fréquence** : `96 000 Hz` · **Format** : `16 bits` pour commencer (puis `24 bits` si MA l'accepte).
4. **Enregistrer et redémarrer l'émetteur**.

La page compte quatre onglets :

| Onglet       | Contenu                                                                                  |
|--------------|------------------------------------------------------------------------------------------|
| **Console**  | Vumètres **entrée** (ADC) et **sortie** (ce qui part sur le réseau) : crête, RMS, crête maintenue, voyant de saturation. Égaliseur. |
| **Statut**   | Paquets VBAN/s (attendu ≈ 401,7/s à 96 kHz en 24 bits, 375/s en 16 bits), débit, CPU de l'émetteur, température, durée d'émission, incidents (envois UDP refusés, débordements ALSA), paramètres ALSA réels, journal. |
| **Réglages** | Destination et paramètres audio (voir ci-dessus).                                        |
| **Système**  | Démarrer / arrêter / redémarrer l'émetteur ; état du Pi (modèle, système, mémoire, carte SD, **alimentation** : sous-tension détectée) ; **redémarrer** ou **éteindre** le Pi. |

Visez des crêtes d'entrée vers −6 dBFS ; en sortie, après égaliseur et gain, le voyant de
saturation ne doit pas s'allumer.

![Statut](docs/img/interface-statut.png)

### Égaliseur

| Bande            | Type     | Gain           | Fréquence        | Autre            |
|------------------|----------|----------------|------------------|------------------|
| **Graves**       | plateau  | −12 à +12 dB   | 30 à 500 Hz      |                  |
| **Médiums**      | cloche   | −12 à +12 dB   | 150 Hz à 8 kHz   | largeur Q 0,3 à 5 |
| **Aigus**        | plateau  | −12 à +12 dB   | 1,5 à 16 kHz     |                  |
| **Gain général** |          | −24 à +12 dB   |                  |                  |

- Boutons rotatifs : glisser vers le haut ou le bas, molette, flèches du clavier (Maj : réglage fin),
  double-clic pour revenir à la valeur par défaut. Les pastilles **G**, **M**, **A** de la courbe
  de réponse se déplacent aussi à la souris ou au doigt.
- Les changements s'appliquent **en direct** (moins de 100 ms, avec des transitions lissées : pas de
  clic) et sont **enregistrés automatiquement** 2 s après le dernier réglage
  (`/etc/default/vban-eq`) : ils sont conservés au redémarrage.
- **Bypass** : le signal est transmis sans aucun traitement, identique au bit près à ce que fournit
  la carte (fondu de 20 ms au basculement).
- **Remise à zéro** : bandes et gain général à 0 dB (les fréquences sont conservées).

### Éteindre le Raspberry Pi

Bouton ⏻ en haut à droite de la page (ou onglet **Système**) : **Éteindre** ou **Redémarrer**,
après confirmation. Après l'extinction, attendre que la LED verte du Pi ne clignote plus avant de
couper l'alimentation ; pour le rallumer, rebrancher l'alimentation (la page se recharge d'elle-même
quand le Pi répond de nouveau).

Mot de passe (optionnel, recommandé si le réseau n'est pas de confiance puisque la page permet
d'éteindre le Pi) :
```bash
sudo systemctl edit vban-web
#   [Service]
#   Environment=VBAN_WEB_PASSWORD=monmotdepasse
sudo systemctl restart vban-web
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

---

## 7. Vérifications en ligne de commande

```bash
arecord -l                                   # la carte "I2S-ADC" doit apparaître
systemctl status vban-emitter vban-web
journalctl -u vban-emitter -f
cat /dev/shm/vban-level                      # niveaux et compteurs publiés par l'émetteur (20/s)
cat /etc/default/vban-eq                     # réglage enregistré de l'égaliseur

# Enregistrer 5 s directement depuis la carte (l'émetteur l'occupe : l'arrêter d'abord)
sudo systemctl stop vban-emitter
arecord -D hw:CARD=I2SADC,DEV=0 -f S32_LE -r 96000 -c 2 -d 5 test.wav
sudo systemctl start vban-emitter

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

---

## Fichiers

| Fichier                 | Rôle                                                          |
|-------------------------|---------------------------------------------------------------|
| `install.sh`            | Installation complète et mise à jour                          |
| `emitter/vban_send.c`   | Émetteur : capture ALSA, égaliseur, paquets VBAN, niveaux     |
| `emitter/test_dsp.c`    | Tests de l'égaliseur (réponse des bandes, gain, bypass)       |
| `i2s-adc-slave.dts`     | Overlay I2S (carte maître, pilote générique `adau7002`)       |
| `vban-emitter.conf`     | Configuration par défaut → `/etc/default/vban-emitter`        |
| `vban-eq.conf`          | Égaliseur par défaut (plat) → `/etc/default/vban-eq`          |
| `vban-emitter.service`  | Service de l'émetteur                                         |
| `vban-web.service`      | Service de la page web (port 8080)                            |
| `web/vban_web.py`       | Serveur web (Python standard, aucune dépendance)              |
| `web/index.html`        | Page web : console, statut, réglages, système                 |

### Détails techniques
- Le noyau Raspberry Pi n'inclut pas de pilote `wm8782` : l'overlay utilise le codec générique
  `adau7002` (capture I2S sans registres), suffisant puisque la WM8782 se règle par cavaliers.
- **`vban_send`** remplace `vban_emitter` ([quiniouben/vban](https://github.com/quiniouben/vban)),
  avec des paquets identiques (en-tête VBAN, 239 trames par paquet en 24 bits stéréo, 256 en 16 bits) :
  - il lit la carte directement en `S32_LE`, sans dsnoop ni conversion, par périodes entières
    (tampon ÷ 4) : le processus dort entre deux périodes. L'ancienne chaîne (`vban_emitter` sur
    dsnoop + `arecord` pour le vumètre) attendait en boucle active et occupait **deux cœurs à 100 %** ;
    `vban_send` utilise environ **13 % d'un cœur**, égaliseur compris ;
  - égaliseur en double précision (filtres biquadratiques du *Audio EQ Cookbook*), réglages lissés
    sur ~10 ms, fondu de 20 ms pour le bypass ; en bypass établi, les échantillons sont recopiés
    tels quels ;
  - réglage en cours lu dans `/dev/shm/vban-eq` (écrit par la page web, mémoire vive), sinon dans
    `/etc/default/vban-eq` (écrit 2 s après le dernier changement, pour épargner la carte SD) ;
  - niveaux d'entrée et de sortie, compteurs (paquets, erreurs d'envoi, débordements) publiés
    20 fois par seconde dans `/dev/shm/vban-level`, lus par la page web : plus de second lecteur
    audio pour le vumètre ;
  - priorité temps réel modérée (`SCHED_FIFO` 20) pour ne pas déborder si le Pi est chargé.
- Les commandes de la page (POST) exigent l'en-tête `X-VBAN` : un autre site ouvert dans le
  navigateur ne peut pas éteindre le Pi à votre insu.
