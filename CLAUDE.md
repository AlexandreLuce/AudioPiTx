# Consignes pour les sessions de travail

**Tout développement de plugin, nouveau ou modifié, même d'une ligne, est vérifié et approuvé par
[AP-Plugins](https://github.com/AlexandreLuce/AP-Plugins) avant d'entrer ici.** AP-Plugins s'assure que tout est bon pour AudioPiTx et
pour AudioPiRx. Règle fixée par l'utilisateur le 2026-12-31 ; lui seul peut y faire une exception.

- Ne rien écrire dans `plugins/` : les plugins et leur SDK se développent dans AP-Plugins (voir son `CLAUDE.md`), qui les dépose ici.
- La session qui a écrit un plugin ne l'approuve pas : c'est celle qui tient le cœur d'AP-Plugins.
- Pas de fusion dans `main` ni de version avec un plugin non approuvé. `tools/test_ap_plugins.py` le refuse.
- Changer ici ce dont les plugins se servent (SDK, page web, réglages du son, moteur) : faire relever le contrat dans AP-Plugins
  (`python tools/apx.py contrat ../AudioPiTx`) et relancer ses essais avant de publier une version.

## Cartes son : vérifier avant de mesurer

**Avant toute mesure, comparaison ou essai sur un Pi, vérifier les ADC et DAC réellement branchés.** Règle fixée par l'utilisateur le
2026-12-31 : une carte a changé sans que les sessions le sachent, et ce n'est pas la première fois.

- Ne se fier ni aux réglages, ni aux notes, ni à un ancien bilan : regarder `/proc/asound/cards` et ce que dit le moteur, puis demander à
  l'utilisateur dans le doute.
- `ADC_MCLK=1` force « sans quartz » (`adc` à 2) quelle que soit la carte : seul `auto` la détecte, et le changer redémarre le moteur.
- Écrire la carte dans les relevés, et ne jamais comparer des mesures faites avec deux cartes différentes.

## Échanges entre sessions

Chaque message fait relire à la session qui le reçoit toute sa conversation.

- N'écrire à une autre session que pour une décision, une relecture, un Pi pris ou rendu, ou un écart. Pas de simple accusé de réception.
- Regrouper le reste : un seul message par étape ou par lot fini, avec commits, résultats et ce qui est attendu d'elle.
- Un écart ou un danger pour un Pi se signale toujours tout de suite.
- Quand un lot est fini, continuer dans une nouvelle session. Noter avant dans `TODO.md` les accords donnés et les décisions en attente.
