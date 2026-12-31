<p align="center"><a href="README.md">English</a> · <a href="README.fr.md">Français</a> · <b>Deutsch</b></p>

# AudioPiTx: hochauflösender Netzwerk-Line-Eingang mit einem Raspberry Pi

**Hören Sie Plattenspieler, CD-Player, Kassettendeck oder Fernseher auf jedem Player im Haus**:
[Music Assistant](https://music-assistant.io/) und Home Assistant, DLNA/UPnP-Player, Snapcast in mehreren Räumen,
AirPlay-Lautsprecher, Browser und Smartphone. Sie brauchen nur einen Raspberry Pi, eine I2S-ADC-Karte für wenige Euro und fünf
Drähte. Bis zu **96 kHz / 24 Bit**, auf Wunsch bitgenau, sonst mit Equalizern und Live-Effekten.

<p align="center">
  <a href="docs/img/de/interface-console.png"><img src="docs/img/de/en-situation.png" width="900" alt="Webseite von AudioPiTx auf einem Computer und einem Smartphone während der Wiedergabe: laufender Rekorder, Pegelanzeigen für Ein- und Ausgang, parametrischer Equalizer"></a>
</p>

<p align="center">
  <a href="https://github.com/AlexandreLuce/AudioPiTx/releases/latest"><img src="https://img.shields.io/github/v/release/AlexandreLuce/AudioPiTx?label=Version" alt="Latest release"></a>
  <a href="https://github.com/AlexandreLuce/AudioPiTx/actions/workflows/controles.yml"><img src="https://img.shields.io/github/actions/workflow/status/AlexandreLuce/AudioPiTx/controles.yml?branch=main&label=Tests" alt="Automated tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Lizenz-MIT-blue" alt="MIT license"></a>
  <a href="https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Startseite"><img src="https://img.shields.io/badge/Dokumentation-wiki-2dd4bf" alt="Documentation: wiki"></a>
  <img src="https://img.shields.io/badge/Raspberry%20Pi-2%20%C2%B7%203%20%C2%B7%204%20%C2%B7%205-c51a4a?logo=raspberrypi&logoColor=white" alt="Raspberry Pi 2, 3, 4, 5">
  <img src="https://img.shields.io/badge/audio-96%20kHz%20%2F%2024%20Bit-2dd4bf" alt="96 kHz / 24-bit audio">
</p>

<p align="center">
  <b><a href="#schnellstart">Schnellstart</a></b> · <a href="#highlights">Highlights</a> · <a href="#bilder">Bilder</a> ·
  <a href="#unterstützte-hardware">Hardware</a> · <a href="#dokumentation">Dokumentation</a>
</p>

> **Version 0.9 (Vorabversion).** AudioPiTx läuft täglich auf den Test-Pis, wurde aber noch nicht mit genügend verschiedenen
> Konfigurationen (Pi-Modelle, ADC-Karten, Netzwerke, Player) erprobt, um als produktionsreif zu gelten. **Ihre Tests helfen**:
> [Berichten Sie uns](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose), auch wenn alles funktioniert hat.

## Highlights

<p align="center">
  <img src="docs/img/de/vumetres.png" width="900" alt="Animierte Pegelanzeigen der Konsole von AudioPiTx: Spitzen- und RMS-Pegel von Ein- und Ausgang, Eingangsverstärkung, Gesamtverstärkung und Limiter">
</p>

- 🔀 **Ein Eingang, alle Player, gleichzeitig**: VBAN und Sendspin für Music Assistant, DLNA für Windows-PCs, Volumio,
  Netzwerkverstärker und Fernseher, Snapcast für synchrone Wiedergabe in allen Räumen (Server auf dem Pi oder ein
  vorhandener), AirPlay (experimentell) für kompatible Lautsprecher und Verstärker, Mithören im Browser und unter
  Android.
- 🎚️ **Hohe Auflösung ohne Kompromisse**: bis zu 96 kHz / 24 Bit, ohne Umwandlung. Ohne Klangbearbeitung ist der Ton
  **bitgenau identisch** mit dem, was die ADC-Karte liefert; die Anzeige **BitPerfect** bestätigt es.
- 📈 **Gemessen, nicht nur behauptet**: mit einem WM8782 linear auf 0,7 dB genau von 20 Hz bis 19 kHz, THD −90 dB, Übersprechen −88 dB
  ([Messbericht](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-WM8782-Bericht)); mit einem PCM1802
  THD −92 bis −99 dB von 1 bis 4 kHz, Jitter 5 bis 9 ps
  ([Messbericht](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-PCM1802-Bericht)).
- 🎛️ **Der Klang in Ihrer Hand**: Eingangspegel, Ausgangspegel und Pegelanzeigen, dazu als Plugins:
  - parametrischer 4-Band- und grafischer 10-Band-**Equalizer**; den zweiten stellt der automatische Equalizer nach dem
    Klang ein (experimentell);
  - **zwei resonante Filter** in Reihe (Tiefpass, Hochpass oder Bandpass, 12 oder 24 dB pro Oktave);
  - **Delay im Analogstil** (Band oder BBD), **Echo und Hall** sowie live spielbar eine **Dub-Sirene** und **8-Bit-Klänge**;
  - **Analog-Synth** im Stil des Minimoog, gespielt über eine USB-MIDI-Tastatur wie das Akai MPK mini oder auf seiner Frontplatte in der Konsole;
  - **Acid-Bass** im Stil der TB-303 mit 16-Schritt-Sequenzer: Patterns werden auf seiner Frontplatte in der Konsole geschrieben und per MIDI-Programmwechsel gewählt;
  - **Drumcomputer** im Stil der TR-808 mit 16-Schritt-Sequenzer, gespielt über seine Frontplatte in der Konsole oder die Pads eines MIDI-Controllers;
  - **Mixer**: Effekt-Sends und -Returns für Audioeingang und Instrumente.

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
  [AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion) spielt und steuert alle Ihre Sender
  (vorerst nur auf Französisch; die Webseite funktioniert auch auf dem Smartphone gut).
- 🛟 **Robust und wartungsfrei**: WLAN-Notfall-Zugangspunkt, wenn der Pi sein Netzwerk verliert, automatischer Neustart
  hängender Dienste, Sicherung der Konfiguration in einer Datei, etwa 5 MB Schreibvolumen pro Tag auf der SD-Karte.
- 🔒 **Sicher**: signierte Updates, mit einem Klick installiert, mit Rückkehr zur vorherigen Version; auf Wunsch
  Passwortschutz für die Webseite; die Netzwerk-Streams laufen ohne Administratorrechte.
- 🪶 **Sparsam**: Audio-Engine in C, etwa 15 % eines Kerns eines Raspberry Pi 2, Equalizer inbegriffen (4 % mehr für
  VBAN); Tonaufnahme in Blöcken von 2,7 ms.
- 🔌 **Einfach aufzubauen**: fünf Drähte (sechs für einen PCM1802), automatisch erkannte ADC-Karte, ein
  Installationsskript.

## So funktioniert es

![Audiokette von AudioPiTx: Quelle mit Line-Pegel, ADC-Karte WM8782 oder PCM1802, über I2S mit einem Raspberry Pi 2 bis 5 verbunden (Audio-Engine: Verstärkung, Equalizer, Effekte, gemeinsamer Stream), dann VBAN (UDP 6980) und Sendspin (TCP 8928) zu Music Assistant, DLNA (TCP 8930) zu DLNA-Playern, Snapcast (TCP 1704) zu synchronisierten Playern, AirPlay zu kompatiblen Lautsprechern und Verstärkern, Hören im Browser und in der Android-App, Plugins (Rekorder, Analyse, Discord)](docs/img/de/schema-chaine.svg)

## Schnellstart

1. **Hardware**: ein Raspberry Pi 2 bis 5, eine ADC-Karte **WM8782** (mit Quarz) oder **PCM1802** (ohne Quarz, nicht am Pi 5), fünf
   Dupont-Kabel (sechs für einen PCM1802), möglichst ein Ethernet-Kabel.
2. **Anschluss**: VCC an Pin 2, GND an Pin 6, BCK an Pin 12, LRCK an Pin 35, DOUT an Pin 38 (und SCK an Pin 7 beim PCM1802); Karte auf
   *Master* und *I2S* eingestellt.
3. **System**: Raspberry Pi OS Lite *trixie* (32 oder 64 Bit), mit Raspberry Pi Imager geschrieben (Name `audiopitx`, SSH aktiviert).
4. **Installation** auf dem Pi:
   ```bash
   sudo apt update && sudo apt full-upgrade -y && sudo apt install -y git
   git clone https://github.com/AlexandreLuce/AudioPiTx.git
   cd AudioPiTx && sudo ./install.sh && sudo reboot
   ```
5. **Fertig**: Öffnen Sie **http://audiopitx.local**, die Pegel folgen der Quelle; schalten Sie je nach Player Sendspin, VBAN, DLNA,
   Snapcast oder AirPlay ein.

Schritt für Schritt, mit Schaltbildern: **[Schnellstart](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Schnellstart)**.

## Bilder

*Die echte Oberfläche, mit Beispielwerten.*

<table>
  <tr valign="top">
    <td width="50%"><img src="docs/img/de/plugin-sirene.png" alt="Karte Dub-Sirene: ziehbare Tonhöhenkurve, Einstellungen für Oszillator, Modulation und Hüllkurve, acht 8-Bit-Klänge"><br><b>Dub-Sirene und 8-Bit-Klänge</b>: live gespielt, von der Seite, dem Smartphone oder MIDI-Pads</td>
    <td width="50%"><img src="docs/img/de/plugin-mixage.png" alt="Karte Mixer: Kanäle für Audioeingang und Instrumente mit Effekt-Sends, Returns von Filter, Delay, Echo und Hall"><br><b>Mixer</b>: Effekt-Sends und -Returns, ein Fader und eine Pegelanzeige pro Kanal</td>
  </tr>
  <tr valign="top">
    <td><a href="docs/img/de/interface-flux.png"><img src="docs/img/de/apercu-flux.png" alt="Tab Streams und Einstellungen: Audiokette, Audioquelle, VBAN-, Sendspin- und DLNA-Stream"></a><br><b>Streams</b>: die ganze Audiokette, jeder Stream mit einem Klick ein oder aus</td>
    <td><img src="docs/img/de/plugin-analyse.png" alt="Seite des Plugins Audioanalyse: Pegel, Lautheit nach EBU R128, Stereobild, Signal-Rausch-Abstand, Spektrum"><br><b>Audioanalyse</b>: Pegel, Lautheit, Stereobild, Rauschen, Netzbrummen, Spektrum</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/de/interface-plugins.png" alt="Tab Plugins: bebilderte Plugins nach Kategorien, aufgeklappte Karte Echo und Hall"><br><b>Plugins</b>: mit einem Klick installiert, isoliert, auf der Seite einstellbar</td>
    <td><img src="docs/img/de/interface-statut.png" alt="Tab Status: laufende VBAN- und DLNA-Streams, Raspberry Pi, letzte Ereignisse"><br><b>Status</b>: Datenrate, Pakete, hörende Player, Temperatur, letzte Ereignisse</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/de/plugin-midi.png" alt="Seite des Plugins MIDI-Steuerung: Zeichnung des Akai MPK mini mit der Funktion jedes Reglers und Pads"><br><b>MIDI-Steuerung</b>: Ein Akai MPK mini stellt den Equalizer ein und steuert den Rekorder</td>
    <td><img src="docs/img/de/plugin-ir.png" alt="Seite des Plugins Infrarot-Fernbedienung: Tasten von Verstärker und CD-Player, Abläufe bei Ton und nach Stille"><br><b>Infrarot-Fernbedienung</b>: Der Verstärker schaltet sich bei Ton ein, Entitäten für Home Assistant</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/de/branchement-gpio.svg" alt="Anschluss der WM8782 an die GPIO-Leiste des Raspberry Pi: VCC Pin 2, GND Pin 6, BCK Pin 12, LRCK Pin 35, DOUT Pin 38"><br><b>Anschluss</b>: fünf Drähte, dieselben Pins an jedem Pi</td>
    <td><a href="https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-WM8782-Bericht"><img src="docs/img/bilan-wm8782.png" alt="Messbericht der WM8782: Frequenzgang, Grundrauschen, Verzerrung, Übersprechen"></a><br><b>Gemessen</b>: vollständiger Messbericht der WM8782 (Diagramme auf Französisch)</td>
  </tr>
</table>

## Unterstützte Formate

| Stufe                         | Formate                                                                                 |
|-------------------------------|-----------------------------------------------------------------------------------------|
| **Eingang**                   | Line-Pegel, stereo; I2S-ADC-Karte **WM8782** (48 oder 96 kHz) oder **PCM1802** (44,1, 48, 88,2 oder 96 kHz); 16 oder 24 Bit |
| **VBAN**                      | PCM 16 oder 24 Bit, stereo oder mono, Standard-VBAN-Pakete (UDP 6980)                    |
| **Sendspin**                  | PCM 24 Bit, verschlüsselte Verbindung (Music Assistant ab 2.11)                         |
| **DLNA / UPnP**               | **WAV** und **LPCM** nativ oder 16 Bit, verlustfreies **FLAC**, **MP3** mit 320 kbit/s; bestes Format je Player |
| **Snapcast**                  | Verlustfreies **FLAC**, PCM oder Opus, 24 Bit; synchronisierte Player (snapclient, Android-App, Snapweb, Home Assistant) |
| **AirPlay** (experimentell)   | AirPlay 1: 44,1 kHz / 16 Bit verlustfrei (ALAC oder PCM), Geräte synchron; noch keine HomePods und neueren Apple TVs |
| **Browser, Android**          | PCM 24 Bit                                                                              |
| **Rekorder**                  | **FLAC** (Stufe 0 bis 8) oder **WAV**, 24 Bit; SD-Karte oder USB-Stick (FAT32, exFAT, ext4) |
| **Discord**                   | Opus 48 kHz, 64 bis 384 kbit/s, Ende-zu-Ende-Verschlüsselung DAVE                       |

## Unterstützte Hardware

| Raspberry Pi                                      | WM8782 mit Quarz | PCM1802 ohne Quarz |
|---------------------------------------------------|:----------------:|:------------------:|
| Pi 2, Pi 3, Pi 4, Pi 400, Zero 2 W, CM3, CM4      | ✅               | ✅                 |
| Pi 5, Pi 500, CM5                                 | ✅               | ❌                 |

Getestet: Pi 2 mit PCM1802, Pi 3 mit WM8782 und PCM1802. Die anderen Kombinationen folgen demselben Prinzip, wurden aber noch nicht
erprobt: [Sagen Sie uns](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose), ob sie bei Ihnen funktionieren.

## Dokumentation

Alles steht im **[Wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Startseite)**, auch [auf Englisch](https://github.com/AlexandreLuce/AudioPiTx/wiki) und
[auf Französisch](https://github.com/AlexandreLuce/AudioPiTx/wiki/Accueil):

| Bereich             | Seiten                                                                                   |
|---------------------|------------------------------------------------------------------------------------------|
| **Erste Schritte**  | [Schnellstart](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Schnellstart) · [Hardware](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Hardware) · [Anschluss der WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Anschluss-WM8782) · [Anschluss der PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Anschluss-PCM1802) · [Infrarot-Anschluss](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Anschluss-Infrarot) · [Installation und Updates](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Installation-und-Updates) |
| **Benutzen**        | [Webseite](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Webseite) · [WLAN](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-WLAN) · [Sicherung und Wartung](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Sicherung-und-Wartung) · [Sicherheit](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Sicherheit) · [Android-App](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Android-App) |
| **Streams**         | [VBAN (Music Assistant)](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-VBAN-Stream) · [Sendspin (Music Assistant)](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Sendspin-Stream) · [DLNA (ohne Music Assistant)](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-DLNA-Stream) · [Snapcast (mehrere Räume)](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Snapcast-Stream) · [AirPlay (experimentell)](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-AirPlay-Stream) |
| **Plugins**         | [Überblick](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugins) · [Signalmeldung](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Signalmeldung) · [Rekorder](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Rekorder) · [Audioanalyse](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Audioanalyse) · [Parametrischer Equalizer](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Parametrischer-Equalizer) · [10-Band-Equalizer](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-10-Band-Equalizer) · [Automatischer Equalizer](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Automatischer-Equalizer) · [Resonanzfilter](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Resonanzfilter) · [Dub-Sirene](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Dub-Sirene) · [Analoges Delay](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Analog-Delay) · [Echo und Hall](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Echo-und-Hall) · [Mixer](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Mixer) · [MIDI-Steuerung](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-MIDI-Steuerung) · [Infrarot-Fernbedienung](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Infrarot-Fernbedienung) · [Discord](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Discord) · [WLED Audio Sync](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-WLED-Audio-Sync) · [Bluetooth-Sender](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-Bluetooth-Sender) · [ZeroTier-Fernzugriff](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Plugin-ZeroTier-Fernzugriff) · [Ein Plugin schreiben](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Ein-Plugin-schreiben) |
| **Hilfe**           | [Fehlerbehebung](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Fehlerbehebung) · [FAQ](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-FAQ) · [Glossar](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Glossar) |
| **Projekt**         | [Messungen](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Messungen) · [Qualitätstests](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Qualitätstests) · [Bewertung der WM8782](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-WM8782-Bericht) · [Bewertung der PCM1802](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-PCM1802-Bericht) · [Robustheitstests](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Robustheitstests) · [Innerer Aufbau](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Interner-Aufbau) · [Mitmachen](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Mitmachen) · [Fahrplan](TODO.md) (auf Französisch) |

## Mitmachen

Tests auf Ihrer Hardware, Fehlermeldungen, Ideen und Plugins sind willkommen, auf Deutsch, Englisch oder Französisch: siehe
[Mitmachen](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Mitmachen).

Die mitgelieferten Plugins und ihr SDK werden in [AP-Plugins](https://github.com/AlexandreLuce/AP-Plugins) entwickelt, gemeinsam mit dem Empfänger [AudioPiRx](https://github.com/AlexandreLuce/AudioPiRx);
die Kopien in `plugins/` werden erzeugt.

Eine Sicherheitslücke melden Sie bitte vertraulich: siehe [SECURITY.md](SECURITY.md).

## Lizenz

[MIT](LICENSE). Verwendete Bibliotheken, die `install.sh` auf dem Pi installiert (nicht in diesem Repository enthalten): siehe
[README auf Englisch](README.md#license).
