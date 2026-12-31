# Consignes pour les sessions de travail

**Tout développement de plugin, nouveau ou modifié, même d'une ligne, est vérifié et approuvé par
[AP-Plugins](https://github.com/AlexandreLuce/AP-Plugins) avant d'entrer ici.** AP-Plugins s'assure que tout est bon pour AudioPiTx et
pour AudioPiRx. Règle fixée par l'utilisateur le 2026-12-31 ; lui seul peut y faire une exception.

- Ne rien écrire dans `plugins/` : les plugins et leur SDK se développent dans AP-Plugins (voir son `CLAUDE.md`), qui les dépose ici.
- La session qui a écrit un plugin ne l'approuve pas : c'est celle qui tient le cœur d'AP-Plugins.
- Pas de fusion dans `main` ni de version avec un plugin non approuvé. `tools/test_ap_plugins.py` le refuse.
- Changer ici ce dont les plugins se servent (SDK, page web, réglages du son, moteur) : faire relever le contrat dans AP-Plugins
  (`python tools/apx.py contrat ../AudioPiTx`) et relancer ses essais avant de publier une version.
