# Contributing to AudioPiTx

Contributions are welcome in **English, French or German**. The code, its comments and the [roadmap](TODO.md) are in French; you do
not need to speak it to take part.

- **Try it on your hardware**: the most useful contribution today.
  [Open a test report](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose), even if everything worked. The web page fills
  most of it in for you (**System → Anonymous report**); the report contains no name, address, network or password.
- **Report a problem**: [open an issue](https://github.com/AlexandreLuce/AudioPiTx/issues/new/choose) after a look at
  [Troubleshooting](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Troubleshooting). For a security flaw, use the private form
  described in [SECURITY.md](SECURITY.md).
- **Write a plugin**: see [Writing a plugin](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Writing-a-plugin).
- **Change a bundled plugin or the plugin SDK**: they are shared with AudioPiRx and maintained in
  [AP-Plugins](https://github.com/AlexandreLuce/AP-Plugins). The copies in `plugins/` are generated: do not edit them here.
  Every plugin change is checked and approved there, for both projects, before it enters this one.
- **Change the code**: open an issue first for anything large. The automated tests are run by `sh tools/verifier.sh` (on Linux or a
  Pi) and on every pull request.

More details: [Contributing](https://github.com/AlexandreLuce/AudioPiTx/wiki/EN-Contributing) in the wiki
([en français](https://github.com/AlexandreLuce/AudioPiTx/wiki/Participer), [auf Deutsch](https://github.com/AlexandreLuce/AudioPiTx/wiki/DE-Mitmachen)).
