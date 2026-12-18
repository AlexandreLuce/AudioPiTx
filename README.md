# Transmetteur VBAN : Raspberry Pi 2 + ADC WM8782 → Music Assistant

Transforme un Raspberry Pi 2 équipé d'une carte ADC I2S **WM8782** (avec quartz 24,576 MHz)
en source audio réseau **VBAN**, reçue par le plugin *VBAN Receiver* de **Music Assistant**.
Une page web permet de régler l'émetteur et de surveiller l'état du flux et le niveau d'entrée.

```
 Source audio ──► ADC WM8782 ──I2S──► Raspberry Pi 2 ──VBAN/UDP 6980──► Music Assistant ──► lecteurs
 (ligne)          (maître, 96 kHz)    vban_emitter + page web :8080
```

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
- installe les dépendances et compile `vban_emitter`
  ([quiniouben/vban](https://github.com/quiniouben/vban)) avec un correctif pour le 24 bits ;
- compile et active l'overlay `i2s-adc-slave` (Pi esclave I2S) ;
- désactive l'audio intégré (jack/HDMI) ;
- installe les services `vban-emitter` et `vban-web` (démarrage automatique).

---

## 5. Configuration (page web)

Ouvrir **http://vban.local:8080** (ou `http://IP-du-pi:8080`) :

1. **IP de Music Assistant** : l'adresse de la machine où tourne Music Assistant.
2. **Port** : `6980` · **Nom du flux** : `Stream1` (à reprendre à l'identique dans MA).
3. **Fréquence** : `96 000 Hz` · **Format** : `16 bits` pour commencer (puis `24 bits` si MA l'accepte).
4. **Enregistrer et redémarrer**.

La page affiche :
- **Vumètre** G/D : crête, RMS, crête maintenue, voyant de saturation. Visez des crêtes vers −6 dBFS.
- **Statut** : service, paquets UDP/s (≈ 375/s attendus à 96 kHz), erreurs, CPU, température.
- **Paramètres ALSA réels** de la capture (preuve que l'on capture bien à 96 kHz).
- **Journal** du service et boutons Démarrer / Arrêter / Redémarrer.

Mot de passe (optionnel) :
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
arecord -D vu_in -f S16_LE -r 96000 -c 2 -d 5 test.wav   # enregistre 5 s (même pendant l'émission)
systemctl status vban-emitter vban-web
journalctl -u vban-emitter -f
```

---

## 8. Dépannage

| Symptôme                                         | Cause probable                                          |
|--------------------------------------------------|---------------------------------------------------------|
| Pas de carte `I2S-ADC` dans `arecord -l`         | Overlay non chargé : vérifier `/boot/firmware/config.txt` (`dtparam=i2s=on`, `dtoverlay=i2s-adc-slave`) |
| `arecord` bloque / « Input/output error »        | Pas d'horloges : carte pas en **Master**, BCK/LRCK inversés, ou carte non alimentée |
| Son trop rapide/lent ou haché                    | Fréquence de la page ≠ cavalier de la carte             |
| Bruit fort, son « numérique »                    | Format I2S / left-justified mal réglé                   |
| Vumètre au plancher, pas d'erreur                | DOUT mal branché (GPIO20 / broche 38) ou pas de signal  |
| Craquements                                      | Buffer ALSA → 2048 ; utiliser l'Ethernet                |
| Paquets UDP/s à 0                                | Service arrêté : voir le journal sur la page            |

---

## Fichiers

| Fichier                 | Rôle                                                          |
|-------------------------|---------------------------------------------------------------|
| `install.sh`            | Installation complète                                         |
| `i2s-adc-slave.dts`     | Overlay I2S (carte maître, pilote générique `adau7002`)       |
| `vban-emitter.conf`     | Configuration par défaut → `/etc/default/vban-emitter`        |
| `vban-emitter.service`  | Service de l'émetteur (régénère `/etc/asound.conf`)           |
| `vban-web.service`      | Service de la page web (port 8080)                            |
| `web/vban_web.py`       | Serveur web (Python standard, aucune dépendance)              |
| `web/index.html`        | Page de configuration, statut et vumètre                      |

### Détails techniques
- Le noyau Raspberry Pi n'inclut pas de pilote `wm8782` : l'overlay utilise le codec générique
  `adau7002` (capture I2S sans registres), suffisant puisque la WM8782 se règle par cavaliers.
- La carte est partagée par **dsnoop** (`/etc/asound.conf`, généré au démarrage du service) :
  `vban_in` pour l'émetteur, `vu_in` pour le vumètre. Un fichier existant est sauvegardé en
  `/etc/asound.conf.avant-vban`.
- Correctif 24 bits : `vban_emitter` demande `S24_LE` (4 octets) à ALSA alors que VBAN transporte
  3 octets par échantillon ; `install.sh` le remplace par `S24_3LE`.
