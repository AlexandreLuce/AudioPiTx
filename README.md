<p align="center"><b>English</b> · <a href="README.fr.md">Français</a> · <a href="README.de.md">Deutsch</a></p>

# AudioPiTx: turn a Raspberry Pi into a hi-res network line input

**Stream your turntable, CD player, tape deck or TV to every player in the house**: [Music Assistant](https://music-assistant.io/)
and Home Assistant, DLNA/UPnP players, Snapcast multiroom, AirPlay speakers, your browser and your phone. All you need is a
Raspberry Pi, an I2S ADC board costing a few euros and five wires. Up to **96 kHz / 24-bit**, bit-perfect if you want it, with
equalizers and live effects if you don't.

<p align="center">
  <a href="docs/img/en/interface-console.png"><img src="docs/img/en/en-situation.png" width="900" alt="AudioPiTx web interface on a computer and on a phone while music is playing: recorder running, input and output level meters, parametric equalizer"></a>
</p>

<p align="center">
  <a href="https://github.com/AlexandreLuce/AudioPiTx/releases/latest"><img src="https://img.shields.io/github/v/release/AlexandreLuce/AudioPiTx?label=release" alt="Latest release"></a>
  <a href="https://github.com/AlexandreLuce/AudioPiTx/actions/workflows/controles.yml"><img src="https://img.shields.io/github/actions/workflow/status/AlexandreLuce/AudioPiTx/controles.yml?branch=main&label=tests" alt="Automated tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://github.com/AlexandreLuce/AudioPiTx/wiki"><img src="https://img.shields.io/badge/docs-wiki-2dd4bf" alt="Documentation: wiki"></a>
  <img src="https://img.shields.io/badge/Raspberry%20Pi-2%20%C2%B7%203%20%C2%B7%204%20%C2%B7%205-c51a4a?logo=raspberrypi&logoColor=white" alt="Raspberry Pi 2, 3, 4, 5">
  <img src="https://img.shields.io/badge/audio-96%20kHz%20%2F%2024--bit-2dd4bf" alt="96 kHz / 24-bit audio">
</p>

<p align="center">
  <b><a href="#quick-start">Quick start</a></b> · <a href="#highlights">Highlights</a> · <a href="#screenshots">Screenshots</a> ·
  <a href="#compatible-hardware">Hardware</a> · <a href="#faq">FAQ</a> · <a href="#documentation">Documentation</a>
</p>

> **Version 0.9 (pre-release).** AudioPiTx runs every day on the test Pis, but it has not been tried on enough different setups yet
> (Pi models, ADC boards, networks, players) to be called production-ready. **Your tests help**:
> [tell us how it went](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose), even if everything worked.

## Highlights

<p align="center">
  <img src="docs/img/en/vumetres.png" width="900" alt="Animated level meters of the AudioPiTx console: input and output peak and RMS levels, input gain, master gain and limiter">
</p>

- 🔀 **One input, every player, at the same time**: VBAN and Sendspin for Music Assistant, DLNA for Windows PCs, Volumio, network
  amplifiers and TVs, Snapcast for synchronized playback in every room (server built into the Pi or an existing one), AirPlay
  (experimental) for compatible speakers and amplifiers, listening in the browser and on Android.
- 🎚️ **High resolution, no compromise**: up to 96 kHz / 24-bit, with no conversion. With no processing, the sound is
  **bit-identical** to what the ADC board delivers, and the **BitPerfect** indicator confirms it.
- 📈 **Measured, not just claimed**: with a WM8782, flat within 0.7 dB from 20 Hz to 19 kHz, −90 dB THD, −88 dB crosstalk
  ([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-WM8782-report)); with a PCM1802, −92 to −99 dB THD from 1 to
  4 kHz, 5 to 9 ps of jitter ([audio report](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-PCM1802-report)).
- 🎛️ **Hands on the sound**: input gain, output gain and level meters, then, as plugins:
  - 4-band **parametric** and 10-band **graphic equalizers**, the latter set from the sound itself by the automatic equalizer
    (experimental);
  - **two resonant filters** in series (low-pass, high-pass or band-pass, 12 or 24 dB per octave);
  - tape or BBD **analog-style delay**, **echo and reverb**, and a **dub siren** with **8-bit sounds** you can play live;
  - Minimoog-style **analogue synth**, played from a USB MIDI keyboard such as the Akai MPK mini, or from its panel in the console;
  - TB-303-style **acid bass** with a 16-step sequencer: patterns are written on its panel in the console and selected by MIDI program change;
  - TR-808-style **drum machine** with a 16-step sequencer, played from its panel in the console or from the pads of a MIDI controller;
  - MPC-style **sampler** with 64 pads in four banks, a built-in sound kit and a pattern sequencer, played from its panel in the console or from a MIDI controller;
  - a **mixer** with effect sends and returns.

  Everything can be adjusted click-free while listening and recalled from presets, from the browser, the phone or a **MIDI
  controller**.
- 🧩 **Extensible**: FLAC or WAV recorder (SD card or USB drive), audio analyzer (spectrum, noise, distortion, hum), infrared
  remote (the amplifier turns on when sound arrives), Home Assistant alerts and entities, WLED LED strips moving to the music,
  Discord voice channel, Bluetooth transmitter, remote access through ZeroTier… or your own plugins, each in an isolated service.
- 📱 **In your pocket**: the [AudioPiTx Companion](https://github.com/AlexandreLuce/AudioPiTx-AndroidCompanion) Android app plays
  and controls all your transmitters (app in French for now; the web page also works well on a phone).
- 🌍 **In three languages**: the web page and the documentation are available in English, French and German.
- 🛟 **Robust and maintenance-free**: fallback Wi-Fi access point if the Pi loses its network, frozen services restarted
  automatically, configuration backed up in a single file, about 5 MB written to the SD card per day.
- 🔒 **Secure**: signed updates, installed in one click, with a way back to the previous version; optional password for the web page;
  network streams run without administrator rights.
- 🪶 **Lightweight**: audio engine written in C, about 15% of one Raspberry Pi 2 core, equalizer included (4% more for VBAN); sound
  captured in 2.7 ms blocks.

## How it works

![AudioPiTx audio chain: line-level source, WM8782 or PCM1802 ADC board connected over I2S to a Raspberry Pi 2 to 5 (audio engine: gain, equalizers, effects, shared stream), then VBAN (UDP 6980) and Sendspin (TCP 8928) to Music Assistant, DLNA (TCP 8930) to DLNA players, Snapcast (TCP 1704) to synchronized players, AirPlay to compatible speakers and amplifiers, listening in the browser and the Android app, plugins (recorder, analysis, Discord)](docs/img/en/schema-chaine.svg)

## Quick start

1. **Hardware**: a Raspberry Pi 2 to 5, a **WM8782** (with crystal) or **PCM1802** (without crystal, not on Pi 5) ADC board, five
   Dupont wires (six for a PCM1802), preferably an Ethernet cable.
2. **Wiring**: VCC to pin 2, GND to pin 6, BCK to pin 12, LRCK to pin 35, DOUT to pin 38 (and SCK to pin 7 for the PCM1802); board
   set to *Master*, *I2S*.
3. **System**: Raspberry Pi OS Lite *trixie*, 32 or 64-bit, written with Raspberry Pi Imager (host name `audiopitx`, SSH enabled).
4. **Installation**, on the Pi:
   ```bash
   sudo apt update && sudo apt full-upgrade -y && sudo apt install -y git
   git clone https://github.com/AlexandreLuce/AudioPiTx.git
   cd AudioPiTx && sudo ./install.sh && sudo reboot
   ```
5. **You're on air**: open **http://audiopitx.local**, the meters move with the source; turn on Sendspin, VBAN, DLNA, Snapcast or
   AirPlay depending on your players.

Step by step, with diagrams: **[Quick start](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Quick-start)**.

## Screenshots

*The real interface, shown with sample data.*

<table>
  <tr valign="top">
    <td width="50%"><img src="docs/img/en/plugin-sirene.png" alt="Dub siren card: pitch curve to drag, oscillator, modulation and envelope settings, eight 8-bit sounds"><br><b>Dub siren and 8-bit sounds</b>: played live, from the page, the phone or MIDI pads</td>
    <td width="50%"><img src="docs/img/en/plugin-mixage.png" alt="Mixer card: audio input and instruments channels with effect sends, filter, delay, echo and reverb returns"><br><b>Mixer</b>: effect sends and returns, a fader and a meter per channel</td>
  </tr>
  <tr valign="top">
    <td><a href="docs/img/en/interface-flux.png"><img src="docs/img/en/apercu-flux.png" alt="Streams and settings tab: audio chain, audio source, VBAN, Sendspin and DLNA streams"></a><br><b>Streams</b>: the whole audio chain, each stream on or off in one click</td>
    <td><img src="docs/img/en/plugin-analyse.png" alt="Audio analysis plugin page: levels, EBU R128 loudness, stereo image, signal-to-noise ratio, FFT spectrum"><br><b>Audio analysis</b>: levels, loudness, stereo image, noise, mains hum, spectrum</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/en/interface-plugins.png" alt="Plugins tab: illustrated plugins sorted by category, echo and reverb card unfolded"><br><b>Plugins</b>: installed in one click, isolated, set up from the page</td>
    <td><img src="docs/img/en/interface-statut.png" alt="Status tab: VBAN and DLNA streams on air, Raspberry Pi load and temperature, latest events"><br><b>Status</b>: bit rate, packets, players listening, temperature, latest events</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/en/plugin-midi.png" alt="MIDI control surface plugin page: drawing of the Akai MPK mini with the function of each knob and pad"><br><b>MIDI control surface</b>: an Akai MPK mini sets the equalizer and runs the recorder</td>
    <td><img src="docs/img/en/plugin-ir.png" alt="Infrared remote plugin page: amplifier and CD player keys, sequences when sound arrives and after a silence"><br><b>Infrared remote</b>: the amplifier turns on when sound arrives, Home Assistant entities</td>
  </tr>
  <tr valign="top">
    <td><img src="docs/img/en/branchement-gpio.svg" alt="Wiring of the WM8782 board to the Raspberry Pi GPIO header: VCC pin 2, GND pin 6, BCK pin 12, LRCK pin 35, DOUT pin 38"><br><b>Wiring</b>: five wires, same pins on every Pi</td>
    <td><a href="https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-WM8782-report"><img src="docs/img/bilan-wm8782.png" alt="Audio report of the WM8782 board: frequency response, noise floor, distortion, crosstalk"></a><br><b>Measured</b>: full audio report of the WM8782 (chart labels in French)</td>
  </tr>
</table>

## Supported formats

| Stage                       | Formats                                                                                   |
|-----------------------------|-------------------------------------------------------------------------------------------|
| **Input**                   | Line level, stereo; **WM8782** (48 or 96 kHz) or **PCM1802** (44.1, 48, 88.2 or 96 kHz) I2S ADC board; 16 or 24-bit |
| **VBAN**                    | 16 or 24-bit PCM, stereo or mono, standard VBAN packets (UDP 6980)                         |
| **Sendspin**                | 24-bit PCM, encrypted link (Music Assistant 2.11 and later)                               |
| **DLNA / UPnP**             | Native or 16-bit **WAV** and **LPCM**, lossless **FLAC**, 320 kbit/s **MP3**; best format chosen for each player |
| **Snapcast**                | Lossless **FLAC**, PCM or Opus, 24-bit; synchronized players (snapclient, Android app, Snapweb, Home Assistant) |
| **AirPlay** (experimental)  | AirPlay 1: lossless 44.1 kHz / 16-bit (ALAC or PCM), devices in sync; no HomePod or recent Apple TV yet |
| **Browser, Android**        | 24-bit PCM                                                                                |
| **Recorder**                | **FLAC** (level 0 to 8) or **WAV**, 24-bit; SD card or USB drive (FAT32, exFAT, ext4)     |
| **Discord**                 | 48 kHz Opus, 64 to 384 kbit/s, DAVE end-to-end encryption                                 |

## Compatible hardware

| Raspberry Pi                                      | WM8782 with crystal | PCM1802 without crystal |
|---------------------------------------------------|:-------------------:|:-----------------------:|
| Pi 2, Pi 3, Pi 4, Pi 400, Zero 2 W, CM3, CM4      | ✅                  | ✅                      |
| Pi 5, Pi 500, CM5                                 | ✅                  | ❌                      |

Tested: Pi 2 with a PCM1802, Pi 3 with a WM8782 and a PCM1802. The other combinations work on the same principle but have not been
tried yet: [let us know](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose) if they work for you.

## FAQ

**How do I play my turntable in Music Assistant or Home Assistant?**
Connect the turntable's phono preamp to the ADC board, then turn on the [Sendspin](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Sendspin-stream)
or [VBAN](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-VBAN-stream) stream: the Pi appears as a live input that Music Assistant
sends to your players. The board expects a line level: a cartridge cannot be connected directly.

**Can I use it without Music Assistant?**
Yes. [DLNA](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-DLNA-stream), [Snapcast](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Snapcast-stream)
and [AirPlay](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-AirPlay-stream) work on their own, and you can listen in the browser.

**What is the latency?**
Capture takes 2.7 ms; then it depends on the player: about 0.25 s in the browser, 0.1 s (Volumio) to 1.3 s (Windows Media Player)
over DLNA, 1 s by default with Snapcast. It is made for listening, not for live stage monitoring.

**WM8782 or PCM1802?**
The WM8782 with a crystal if in doubt: it works on every Pi, with no soldering. The PCM1802 is very common and cheap, but not for a
Pi 5, and it needs a few solder bridges. See [Hardware](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Hardware).

More answers: [FAQ](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-FAQ) · [Troubleshooting](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Troubleshooting).

## Documentation

Everything is in the **[wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki)**, also [in French](https://github.com/AlexandreLuce/AudioPiTx/wiki/Accueil)
and [in German](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Startseite):

| Section             | Pages                                                                                     |
|---------------------|-------------------------------------------------------------------------------------------|
| **Getting started** | [Quick start](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Quick-start) · [Hardware](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Hardware) · [WM8782 wiring](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Wiring-WM8782) · [PCM1802 wiring](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Wiring-PCM1802) · [Infrared wiring](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Wiring-infrared) · [Installation and updates](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Installation-and-updates) |
| **Using it**        | [Web page](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Web-page) · [Wi-Fi](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-WiFi) (fallback access point) · [Backup and maintenance](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Backup-and-maintenance) · [Security](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Security) · [Android app](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Android-app) |
| **Streams**         | [VBAN](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-VBAN-stream) and [Sendspin](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Sendspin-stream) (Music Assistant) · [DLNA](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-DLNA-stream) · [Snapcast](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Snapcast-stream) (synchronized multiroom) · [AirPlay](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-AirPlay-stream) (experimental) |
| **Sound plugins**   | [Parametric equalizer](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Parametric-equalizer) · [10-band equalizer](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-10-band-equalizer) · [Automatic equalizer](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Automatic-equalizer) · [Resonant filter](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Resonant-filter) · [Analog delay](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Analog-delay) · [Echo and reverb](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Echo-and-reverb) · [Dub siren](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Dub-siren) · [Mixer](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Mixer) |
| **Other plugins**   | [Overview](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugins) · [Recorder](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Recorder) · [Audio analysis](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Audio-analysis) · [MIDI control surface](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-MIDI-control-surface) · [Infrared remote](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Infrared-remote) · [Signal alert](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Signal-alert) · [WLED Audio Sync](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-WLED-Audio-Sync) · [Discord](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Discord) · [Bluetooth transmitter](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-Bluetooth-transmitter) · [ZeroTier remote access](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Plugin-ZeroTier-remote-access) · [Writing a plugin](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Writing-a-plugin) |
| **Project**         | [Measurements](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Measurements) · [How it works inside](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-How-it-works-inside) (services, API) · [Glossary](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Glossary) · [Contributing](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Contributing) · [Roadmap](TODO.md) (in French) |

## Contributing

Tests on your hardware, bug reports, ideas and plugins are all welcome, in English, French or German: see
[CONTRIBUTING.md](CONTRIBUTING.md).

The bundled plugins and their SDK are developed in [AP-Plugins](https://github.com/AlexandreLuce/AP-Plugins), shared with the
receiver [AudioPiRx](https://github.com/AlexandreLuce/AudioPiRx); the copies in `plugins/` are generated.

Found a security flaw? Please report it privately: see [SECURITY.md](SECURITY.md).

If AudioPiTx is useful to you, a ⭐ helps others find it.

## License

[MIT](LICENSE). Libraries used, installed on the Pi by `install.sh` (not included in this repository):
[alsa-lib](https://github.com/alsa-project/alsa-lib) (LGPL-2.1); [aiosendspin](https://github.com/Sendspin/aiosendspin) (Apache-2.0)
and its dependencies, including `cpace` (Apache-2.0), `noiseprotocol` (MIT), `aiohttp` and `zeroconf`;
[FFmpeg](https://ffmpeg.org/) (Debian package, LGPL/GPL), for the FLAC, MP3 and 16-bit DLNA formats and for AirPlay;
[Snapcast](https://github.com/badaix/snapcast) (`snapserver`, Debian package, GPL-3.0), for the built-in Snapcast server.
