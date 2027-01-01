# Feuille de route d'AudioPiTx

Cette liste est le fil conducteur du projet. Les chantiers sont dans l'ordre prévu. Une case est cochée quand le
chantier est publié dans une version.

Objectif : la **version 1.0**, prête pour la production, quand cette liste sera terminée et que le projet aura été
essayé par d'autres sur diverses configurations. D'ici là, les versions sont numérotées 0.9.x.

**Version publiée : 0.9.7** (2027-01-01 ; appli Companion : 0.9.4). La numérotation a été
reprise à 0.9.0 et les versions précédentes ont été supprimées. Les numéros 0.9.2 à 0.9.8 cités plus bas pour des travaux d'avant le
26 décembre sont ceux de ces anciennes versions ; tout leur contenu est dans la 0.9.0.

**Ce dépôt est dédié au cœur d'AudioPiTx** (décidé le 2026-12-31) : moteur audio, flux, page web, installation, mises à jour. Les plugins
et leur SDK se développent dans [AP-Plugins](https://github.com/AlexandreLuce/AP-Plugins), commun avec AudioPiRx ; `plugins/` en est une
copie générée, à ne pas modifier ici. Les chantiers de plugins cités plus bas restent comme historique.

Les chantiers 17 à 22 rassemblent ce qu'il manque pour passer en production ; ils ne demandent pas de nouvelle
fonction.

- [x] **1. Limiter l'usure de la carte SD**
- [x] **2. Analyse des performances audio : carte ADC PCM1802**
- [x] **3. Analyse des performances audio : carte ADC WM8782**
- [x] **4. Intégration du protocole Snapcast**
- [x] **5. Plugin filtre résonant**
- [x] **6. Plugin émetteur infrarouge**
- [x] **7. Wiki de documentation**
- [x] **8. Stockage externe pour le plugin Enregistreur**
- [x] **9. Moteur audio indépendant des protocoles**
- [x] **10. Plugin écho et réverbération**
- [ ] **11. Intégration d'un émetteur Bluetooth** (essai de 2 h, connexion lancée par le Pi et choix du codec selon l'appareil faits ; à finir avant la 1.0 : Ethernet, d'autres appareils, Pi 2)
- [x] **12. Plugin WLED Audio Sync**
- [x] **13. Surface MIDI compatible avec les principales surfaces de contrôle**
- [x] **15. Outil de collecte de statistiques anonymes**
- [x] **16. Vérification automatique des mises à jour**
- [x] **23. Plugin délai analogique** (ajouté le 2026-12-23 ; fait, essayé sur le Pi 3, charge mesurée sur le Pi 2, publié en 0.9.4)
- [x] **24. Chaîne audio de « Flux & réglages » : détails des traitements sur plusieurs lignes** (ajouté le 2026-12-24 ; fait, publié en 0.9.4)
- [x] **25. Remise à zéro, par défaut, à plat : un même bouton (icône) sur toutes les cartes des plugins** (2026-12-24 ; fait, publié en 0.9.4)
- [x] **26. Interrupteur Wi-Fi marche / arrêt sur sa carte de l'onglet Système** (2026-12-24 ; fait, publié en 0.9.4)
- [x] **27. Plugin sirène dub** (2026-12-24 ; fait, charge mesurée sur le Pi 2, publié en 0.9.4)
- [x] **28. Filtre résonant double, avec un kill par filtre** (2026-12-24 ; fait, charge mesurée sur le Pi 2, publié en 0.9.4)
- [x] **29. Interfaces épurées pour le direct** (2026-12-24, règle pour toutes les cartes ; appliquée, publiée en 0.9.4)

Passage en production (1.0), évalué le 2026-12-23 :
- [ ] **17. Installation neuve et matériel couvert**
- [ ] **18. Fiabilité dans la durée : plusieurs jours, coupures de courant, vraie mise à jour**
- [x] **19. Contrôles automatiques (non-régression)**
- [x] **20. Sécurité pour la production** (fait le 2026-12-24, publié en 0.9.5 : première release signée)
- [ ] **21. Essais par d'autres utilisateurs**
- [ ] **22. Publication de la 1.0**
- [x] **30. Non-régression, suite : la page dans un navigateur, liens du wiki, contrat de l'API avec l'appli** (2026-12-24 ; fait, publié en 0.9.6)
- [x] **31. Relecture complète et audit de sécurité** (2026-12-25 ; fait, publié dans la 0.9.8 rafraîchie)

Après ces chantiers :
- [x] **32. Page web en français, anglais ou allemand** (2026-12-26 ; fait, publié en 0.9.1)
- [ ] **33. Prise en charge du protocole AirPlay** (2026-12-27 ; fait en AirPlay 1, publié en 0.9.3 ; recherche d'appareils essayée sur le Pi 3, écoute à essayer)
- [ ] **34. Boîte noire, enregistrements protégés, entretien du code** (2026-12-27 ; fait, publié en 0.9.3 ; coupure de courant à essayer sur un vrai Pi)
- [x] **35. Platine vinyle : correction RIAA** (2026-12-28, publié en 0.9.3 ; abandonné et supprimé le 2026-12-29 : voir « Hors chantiers »)
- [ ] **36. Qualité du son : relecture de toute la chaîne** (2026-12-28 ; fait, publié en 0.9.3, à écouter)
- [x] **37. Plugins rangés par catégorie** (2026-12-28 ; fait, publié en 0.9.3)
- [ ] **38. Limiteur de sortie** (2026-12-28 ; fait, publié en 0.9.3, mesuré sur le Pi 3 ; dans l'appli Companion 0.9.4 ; écoute à faire)
- [ ] **39. Égaliseur automatique** (2026-12-28 ; « Régler maintenant » publié en 0.9.3, essayé sur le Pi 3 avec de la musique, à juger à l'oreille)
- [ ] **40. Mixage : départs et retours d'effets** (2026-12-29 ; fait, essayé sur le Pi 3, publié en 0.9.6, à juger à l'oreille)
  - [x] Mixage 1.0.1, voie « Sirène » renommée « Instruments » (2026-12-31, page 2.55.0) : images du README et pages du wiki refaites, en trois langues
  - [ ] **Appli Companion : même voie à renommer** (noté le 2026-12-31, dépôt AudioPiTx-AndroidCompanion, `ui/MixCard.kt`) : l'onglet et le
    sous-titre de la carte Mixage disent encore « Sirène » ; « Plugin Sirène dub arrêté » s'affiche dès que la sirène est éteinte, même si
    un autre instrument joue : ne le dire que si aucun n'est activé (sirène, synthé, TB-303, TR-808), comme la page web
- [ ] **41. Sons 8 bits dans le plugin Sirène dub** (2026-12-29 ; fait, essayé sur le Pi 3, publié en 0.9.6, à juger à l'oreille)
- [x] **42. Synthé analogique et programmes du MPK mini** (2026-12-31 ; plugins Synthé analogique 1.0.0 et Surface MIDI 2.7.0, moteur 2.16.0, page 2.53.0 ; installé et écouté sur le Pi 3, publié en 0.9.6)
- [ ] **43. Plan d'amélioration DSP : validation mathématique, limiteur, phase** (ajouté le 2026-12-31 ; les trois parties faites, dans `main` (4554cff) et sur le
  Pi 3 le même jour : moteur 2.18.0, page 2.56.0 ; pas encore publié). Reste : l'écoute, une version

Hors chantiers :
- [ ] **Travaux communs avec AudioPiRx** (règle de l'utilisateur, 2026-12-31 : les deux cœurs se transmettent ce qui peut servir à l'autre ; chacun ne
  modifie que son dépôt) :
  - [x] reçu : retour du limiteur à 1 après une crête (corrigé, voir 43) ;
  - [ ] reçu, `web/audiopitx_wifi.py` : `write_atomic` se sert d'un fichier provisoire au nom fixe ; deux coupures du Wi-Fi « pour un temps » demandées
    à la fois peuvent se gêner. Nom propre à chaque demande, et `fsync` du dossier après le remplacement. Vu à la lecture, pas reproduit ;
  - [ ] à étudier : plus aucun calcul du limiteur en silence (`lim_quiet` chez eux) ;
  - [x] plafond de sûreté à −0,1 dBFS, limiteur éteint : refusé par l'utilisateur le 2026-12-31 pour AudioPiTx, ne plus le proposer ;
  - [x] transmis : limiteur True Peak, `test_filtres.c`, claquement des égaliseurs (même défaut chez eux, corrigé dans leur `main`),
    mesures sur le Pi 3 et fusion dans `main` (4554cff), que leur version 0.4.3 attendait ;
  - [ ] à étudier, d'après leurs mesures : réglages de l'égaliseur suivis par pas plus fins qu'un bloc de 256 trames (chez eux 32 : −66 dBFS au lieu de
    −44 quand les 10 bandes bougent ensemble), selon la charge ;
  - [x] reçu : leur mesure de quatre limiteurs sur un Pi 3 B (musique, +12 dB, en % d'un cœur, ancien / nouveau / allégé) : 96 kHz, 5,2 / 11,9 / 8,1 ;
    48 kHz, 2,6 / 12,6 / 4,8 ;
  - [x] repris : leur version allégée du limiteur (moteur 2.18.2, 2026-12-31) : la crête vraie n'est calculée que là où elle peut changer le gain. Le
    disque de test entier (14 min), à +6 et +12 dB et à quatre fréquences, sort identique au bit près au moteur 2.18.1 ; essai repris aussi : plus haute crête
    de la fenêtre, trame par trame, contre le calcul complet. Installé sur le Pi 3 le même jour (d'avant : `~/avant-allege`).
    Part du limiteur seul, 40 s du disque sur le Pi 3 B, en % d'un cœur, avant / après : 96 kHz, 1,9 / 1,1 à 0 dB, 3,1 / 1,8 à +6 dB, 3,5 / 2,9 à +12 dB ;
    48 kHz, 1,8 / 0,7, 3,1 / 1,5 et 3,3 / 2,6.
  - [x] reçu : limiteurs sans crête vraie quand plusieurs zones traitent du son à 88,2 kHz ou plus (AudioPiRx, 4eb91d5, champ `light`). Sans objet ici : un
    seul limiteur, sur la sortie. À reprendre si AudioPiTx traite un jour plusieurs flux : on passe d'un mode à l'autre en pleine lecture sans marche.
- [ ] **Publier Mixage, les pastilles des flux et les sons 8 bits** (noté le 2026-12-29 ; publiés en 0.9.6 le 2026-12-31, restent le Pi 2 et l'appli). `main` et le wiki sont sur GitHub depuis le
  2026-12-29, contrôles réussis. Reste, dans l'ordre :
  1. écouter Mixage et les sons 8 bits, mesurer leur charge sur le Pi 2 ;
  2. fait : version 0.9.6, signée (moteur 2.16.0, page 2.53.0 : ne pas baisser ces numéros), avant la mesure sur le Pi 2.
     Reste à publier l'appli Companion qui va avec (sons 8 bits et mixage) : versionCode 26 (carte Sirène dub redessinée) déjà installé sur le téléphone et la tablette.
     Wiki corrigé le 2026-12-30 en trois langues (Enregistreur 1.5.2, Wi-Fi rallumé en secours, reprise DLNA), image de la console refaite (page 2.52.0).
- [x] **Dépôt GitHub en anglais par défaut** (demandé et fait le 2026-12-30) : `README.md` en anglais, `README.fr.md` et `README.de.md` complets,
  `CONTRIBUTING.md`, `SECURITY.md` et formulaires de tickets en anglais d'abord, accueil du wiki en anglais (`Home` ; le français est `Accueil`),
  description et sujets du dépôt en anglais. Images refaites en trois langues (`docs/img`, `docs/img/en`, `docs/img/de`), dont la page pendant
  l'écoute et les vumètres animés, par `tools/captures.py --langue fr|en|de`. Un changement du README se fait dans les trois langues.
  Au passage, textes corrigés en anglais et en allemand : Télécommande infrarouge 1.1.3 et MIDI 1.8.2, installés sur le Pi 3 le 2026-12-30 (envoi en ZIP).
  Reste à la main : l'image de partage (`docs/img/social-preview.png`), à envoyer dans les réglages du dépôt.
- [x] **Supprimer le plugin Platine vinyle (correction RIAA)** (demandé et fait le 2026-12-29 : pas pertinent, pas assez performant ;
  annule le chantier 35 ; moteur 2.14.0, page 2.48.0, Égaliseur automatique 1.0.2, installé sur le Pi 3, pas encore publié) : plugin,
  correction du moteur, carte, réglages, textes, essais, images, README et wiki en trois langues. `install.sh` ne touche pas aux
  plugins installés : la page désinstalle donc celui-ci elle-même au démarrage (`RETIRED` et `retire()` de `audiopitx_plugins.py`).
  Les anciens réglages et sauvegardes restent lisibles, leurs valeurs `ria_*` sont ignorées.
  Le Pi 3 n'avait plus ce plugin : la désinstallation automatique n'est vérifiée que par les essais.
- [x] **Sons 8 bits : bouton Maintenir** (demandé et fait le 2026-12-29 ; moteur 2.15.0, page 2.49.0, Sirène dub 1.2.0 ;
  installé sur le Pi 3 le 2026-12-29, pas encore publié) : le son choisi se répète jusqu'au prochain appui, 10 minutes au plus, sans silence ni claquement. Un autre son
  prend sa place, le même l'arrête ; les réglages sont suivis pendant qu'il sonne. Aussi dans la carte du plugin, et par
  `POST /api/siren {"chip": n, "mode": "latch" | "toggle" | "stop"}` (prêt pour les pads MIDI et l'appli). Vérifié sur le Pi 3 : son continu, arrêt à la demande,
  2,2 % d'un cœur en plus. Reste : le jugement à l'oreille.
- [x] **Autres défauts trouvés à la relecture du code** (2026-12-30 ; page 2.52.0, moteur 2.15.1, VBAN 1.1.2, AirPlay 1.0.4,
  Snapcast 1.2.1, Sendspin 1.2.4 ; installé sur le Pi 3 avec les plugins à jour le 2026-12-30, pas encore publié ; chaque correction a son essai, qui échoue sur l'ancien code) :
  - page : nom en « .box » seul refusé ; entrée ALSA « null » refusée ; une adresse ne prend plus toutes les connexions ; un
    seul envoi de plugin en mémoire ; clé du réseau Wi-Fi en cours mal tapée : ancienne clé remise ; arrêt du Pi, mise à jour
    et installation de plugin s'excluent (verrou commun), apt dans son unité ;
  - moteur : horloge revenue sans réouverture de la capture : alignement des voies revu, trou signalé ; VBAN : nom du
    récepteur cherché de nouveau toutes les 30 s ;
  - AirPlay : coupure pendant OPTIONS ou auth-setup, convertisseur en panne, reprise après coupure de courant, interface
    recréée ; Snapcast : snapserver figé relancé, réserve refaite ; Sendspin : envoi borné à 5 s sous le verrou ;
  - plugins : secrets masqués dans `GET /api/plugins` ; enregistreur : anciens fichiers effacés quand le disque est plein,
    8 Go par défaut ; `KillMode=mixed` ; signal-webhook : nouveaux essais ; MQTT « retain » ignoré ; dossiers `.new-*`
    nettoyés ; clavier MIDI de plus de 64 touches ; appairage Bluetooth non demandé refusé ; `config.txt` remplacé d'un coup ;
  - page (JavaScript) : volume Snapcast réel, écoute et vumètres repris seuls, stockage du navigateur bloqué, boutons gardés,
    mot de passe posé ailleurs, page rechargée après une mise à jour ; `signer_release.sh` refuse sans manifeste à jour ni
    contrôles réussis ; contrat de l'appli vérifié par chemin et par type (558 champs).
  Pas corrigé : chien de garde des plugins (demande un accord du SDK) ; archive qui reprend l'identifiant d'un plugin (la
  page le dit maintenant) ; heure de capture pendant un rattrapage ; fréquence réelle de la carte ; `/dev/shm` ; flux gardés
  après un changement de mot de passe ; `GET /api/wifi/scan` depuis un autre site ; préversions ; essais dépendant du temps.
  Pas vérifié sur du vrai matériel : fin du fichier FLAC à l'arrêt, appairage BlueZ, apt dans son unité en root, aiosendspin.
- [x] **Flux DLNA : défauts trouvés à la relecture du code** (2026-12-30 ; flux DLNA 1.3.8, installé sur le Pi 3 le 2026-12-30, pas encore publié ;
  essais dans `tools/test_robustesse.py`, relevés faits par `_poll` comme en service) :
  - lecture abandonnée pour de bon dès qu'un lecteur restait injoignable 12 s (redémarrage, Wi-Fi coupé) ou qu'une seule relance
    échouait (toutes les 2 h 04 en 96 kHz / 24 bits avec la taille « u32 ») : la lecture reste demandée et reprend au retour du
    lecteur, essais espacés de 15 s à 2 min pendant une heure, comme AirPlay. La reprise au démarrage du service réessaie de même.
    Un lecteur est dit perdu après 12 s sans aucune réponse, pas pour un relevé manqué. À son retour : à l'arrêt, il est relancé ;
    encore sur notre adresse, il l'est après 20 s ; sur une autre source, elle est laissée en place et la lecture est abandonnée
    (jamais de relance avant un relevé complet qui dit ce qu'il joue). Un arrêt ou une autre source choisis sur un lecteur resté
    joignable arrêtent toujours la lecture, et une demande de l'utilisateur refusée rend toujours son erreur ;
  - réponse à un événement UPnP lue sans limite : un appareil du réseau pouvait remplir la mémoire du Pi. Elle n'est plus lue,
    huit envois au plus à la fois ; même défaut pour le corps d'une redirection, que urllib lisait en entier. Le service a
    maintenant `MemoryMax=300M` et `TasksMax=384` ;
  - délai global (trois fois le délai par lecture) pour chaque échange avec un lecteur, redirections comprises : une réponse au
    compte-gouttes ne garde plus une place pendant des jours ;
  - place de recherche gardée jusqu'à la fin (demande des formats comprise) et rendue si le fil ne démarre pas ;
  - description d'un lecteur ignorée si son identifiant n'est pas celui annoncé : la limite de 64 lecteurs ne se contourne plus ;
  - WAV de taille « huge » : relance à la fin des 4 Go de l'en-tête.
  Page 2.51.2 : les trois nouveaux messages du flux, en anglais et en allemand.
  Aussi : préférences des lecteurs enregistrées une à la fois (deux enregistrements simultanés partageaient le fichier temporaire).
  Limites connues : un lecteur éteint puis rallumé dans l'heure est relancé (on ne le distingue pas d'un redémarrage) ; un arrêt
  fait sur le lecteur après 4 Go de WAV est suivi d'une relance, comme déjà avec les tailles « none » et « chunked » ; un lecteur
  resté joignable qui annonce toujours notre adresse sans la lire n'est pas relancé (ce peut être une entrée changée sur
  l'appareil), comme avant. Contre-vérifié trois fois par une relecture indépendante, avec de faux lecteurs.
  Sur le Pi 3 (Python 3.13) : `tools/test_robustesse.py` (100 essais) et `tools/test_services.py` (22 programmes) bons, service
  relancé sans erreur, premier événement UPnP reçu après un abonnement. Le noyau du Pi n'a pas le contrôleur mémoire
  (`cgroup.controllers` : cpuset cpu io pids) : `MemoryMax` y est sans effet, `TasksMax` s'applique.
  Reste : l'essayer avec un vrai lecteur (le débrancher en lecture, puis le rebrancher) ; aucun n'était visible ce jour-là. Non traités : pas de reprise
  après une coupure de courant de plus de 15 min, interface réseau recréée avec la même adresse (à essayer sur un Pi).
  Vu au passage : sur un PC chargé (Python 3.15), l'essai « arrêt demandé 1500 fois » met 33 à 40 s pour une limite de 40 s et
  échoue une fois sur deux, avant comme après ces corrections.
- [ ] **Rafraîchir l'interface** (noté le 2026-12-29, demande de l'utilisateur) : dessin plus professionnel, plus intuitif et plus
  épuré, sans texte inutile. Commencer par la carte Sirène dub et ses sons 8 bits, puis le reste de la page. Carte Sirène dub
  faite le 2026-12-29 d'après une maquette validée (page 2.51.0, puis 2.51.1 ; le Pi 3 est en 2.52.0, pas encore publiée) : courbe à glisser (hauteur, vitesse),
  réglages de la sirène et du son 8 bits repliés derrière une icône (choix retenu), boutons plats avec la valeur au centre, forme de
  chaque son sur sa touche, « Enregistrer le son » au lieu de Rec puis un numéro. Même carte dans l'appli Companion (build 26, 2026-12-29). Page 2.51.1 : police, titres,
  couleur des valeurs et boutons 1 2 3 Rec remis comme sur les autres cartes (sa demande) ; garder ces styles communs pour la suite. Reste : son avis en service, puis les autres cartes
  (`Slide`, `.sbtn`, `.wsel`, `.sirset` sont réutilisables). Images à jour : carte Sirène dub (wiki, page 2.51.1) et console (README et wiki, page 2.52.0).
- [x] **Sons 8 bits et Mixage depuis la surface MIDI et l'appli Companion** (faits le 2026-12-29 ; MIDI 1.8.0, page 2.50.0, appli non
  numérotée ; installés sur le Pi 3, le téléphone et la tablette, pas encore publiés) :
  - MIDI : huit pads de sons, Maintenir, niveau, hauteur et vitesse ; faders, départs, retours, coupures, bypass et préréglages du
    mixage. Les associations par défaut ne changent pas. Pas encore essayé avec une vraie surface ;
  - `POST /api/siren` : `"mode": "pad"` fait comme une touche de la console (un autre son prend la place du son maintenu, le même l'arrête) ;
  - appli : touches des sons, Maintenir et niveau dans la carte Sirène dub ; carte Mixage (entrée son, sirène, retours). Essayée dans
    l'émulateur avec la page 2.50.0, pas encore avec un vrai Pi.
- [x] **Défauts de la sirène dans le plugin MIDI** (notés et corrigés le 2026-12-29, MIDI 1.7.2, installé sur le Pi 3, pas encore publié ni
  essayé avec une vraie surface ; essais dans `tools/test_robustesse.py`) :
  - vitesse de la modulation (0,05 à 40 Hz) arrondie à l'entier : 0 Hz sur le premier tiers de la course du bouton. Ses décimales sont
    gardées et affichées, les 128 positions sont distinctes ;
  - « Sirène (tenir) » associée à un changement de programme, message sans relâchement : la sirène sonnait sans fin. Elle donne
    maintenant un coup d'une demi-seconde ;
  - même cause : une commande réglée sur « Suit la commande » s'allumait sans jamais s'éteindre. Un changement de programme la bascule.
- [x] **Ménage après Mixage et les sons 8 bits** (fait le 2026-12-29) : dossiers de travail et branches fusionnées retirés du PC ; sur le
  Pi 3, seul reste `~/pose-249` (sauvegardes des réglages, dont la plus ancienne), à retirer après l'écoute.
- [x] **Flux VBAN muet après un changement d'adresse du Pi** (2026-12-29, trouvé dans le journal du Pi 3 ; flux VBAN 1.1.1,
  publié en 0.9.4) : câble débranché, le Pi passé du câble au Wi-Fi, le flux échouait à chaque paquet (« Network is unreachable »),
  réseau pourtant revenu, jusqu'au redémarrage du service. La prise réseau est maintenant rouverte, et le journal n'a plus qu'une
  ligne par coupure. Essai : `vban/test_vban.c` ; sur le Pi 3, dans un réseau isolé : 0 paquet/s avant, 401 après.
- [x] **Ordre des voies : fausse trame I2S décalée sur certains morceaux** (2026-12-29, Pi 3, PCM1802 ; corrigé par le moteur 2.11.2,
  publié en 0.9.5) :
  la fiche RCA droite débranchée pendant la lecture a montré que la carte livrait les voies dans le bon ordre ; la correction mise à
  17:52:25 et retirée à 17:55:54 était donc fausse, et les voies ont été inversées pendant ce temps. Cause : le morceau a lui-même, entre
  ses voies, un retard proche d'un échantillon (0,9 à 1,2 à 96 kHz). La détection demande maintenant des voies très ressemblantes
  (corrélation 0,8 au lieu de 0,3) et un retard entier à 5 % près (25 % avant) ; un retard net mais non entier compte comme un
  doute, et une correction retirée n'est plus remise avant la prochaine ouverture de la capture. Sur quatre extraits (125 s), ancien
  moteur : fausse correction sur deux ; nouveau : aucune. Bilans des deux Pi, décalage simulé : toujours corrigé (8 et 78 s, contre 7
  et 66). Limite acceptée : sur un tel morceau ou sur le seul bruit de fond, un vrai décalage n'est plus corrigé ; il attend un
  morceau au centre plus marqué. Essais dans `engine/test_dsp.c`.
- [ ] **Fil de masse sur la PCM1802 du Pi 3** (noté le 2026-12-29, attend un fil) : fil court et épais entre la masse de l'entrée RCA
  et une broche GND libre du Pi (9, 14 ou 39 ; jamais 2 ni 4, en 5 V), Pi débranché pendant le branchement. Puis CD en pause,
  `capture_flux.py 32` et `analyser.py --silence`. À comparer : −65,4 dBFS RMS sans le fil, −101,7 / −98,5 câble RCA débranché.
  Si le bruit reste : isolateur de masse RCA à transformateur. Résultat à ajouter au bilan PCM1802 du wiki, en trois langues.
- [x] **Appli Companion en 0.9.6** : build 19 signé, release v0.9.6 du dépôt Companion (2026-12-24).
- [x] **Gain général déplacé dans la carte Niveaux** (2026-12-24, demande de l'utilisateur ; publié en 0.9.6) : gain de sortie appliqué en
  fin de chaîne, avec ou sans égaliseur (moteur 2.8.0, page 2.34.0, Égaliseur paramétrique 1.2.0, MIDI 1.6.2, appli :
  carte « Gains »).
- [x] **Recherche Wi-Fi depuis le point d'accès de secours** (2026-12-25, bug signalé par l'utilisateur ; publié en
  0.9.7) : après un changement de box et sans câble, le point d'accès était le seul moyen d'atteindre le Pi, et la
  recherche y était interdite. Elle passe maintenant par `iw`, point d'accès ouvert ; après une connexion ratée, le
  point d'accès rouvre tout de suite ; deux réseaux aux noms proches ne sont plus confondus. Essais sans matériel :
  `tools/test_wifi.py`. Reste à essayer : la recherche avec un téléphone connecté au point d'accès.
- [x] **Au moins dix réseaux Wi-Fi mémorisés** (2026-12-25, demande de l'utilisateur ; publié en 0.9.8) : leur nombre
  n'est pas limité, mais la carte lançait un `nmcli` par réseau à chaque affichage ; tous sont lus en un appel. Une
  seule connexion à la fois, surveillance qui reprend seule si la page s'arrête en pleine connexion, réseaux
  retentés du plus fort au plus faible.
- [x] **Numérotation reprise à 0.9.0** (2026-12-25, demande de l'utilisateur ; page 2.35.2, MIDI 1.6.4, Companion
  build 21) : un Pi en 0.9.6 à 0.9.8 refuse une version au numéro plus bas (protection contre un retour en arrière) ;
  il passe à la 0.9.0 **à la main, une fois** (wiki, Installation et mise à jour), puis les mises à jour d'un clic
  reprennent. Une version au numéro plus bas que l'installation n'est plus proposée. Corrigé aussi : à la surface
  MIDI, un « Rec » laissé sans choix pendant 8 s demandait deux appuis pour être armé de nouveau. Pi 3 passé
  de la 0.9.8 à la 0.9.1 par cette marche à suivre (2026-12-26 : une minute, réglages identiques).
  Reste à faire : le Pi 2 ; après cette installation à la main, la page annonce encore la 0.9.8 jusqu'à la vérification
  suivante (24 h au plus, ou *Vérifier maintenant*).

---

## 1. Limiter l'usure de la carte SD

Le Pi tourne en continu : chaque écriture évitable use la carte.

Déjà en place :
- état, niveaux et commandes en mémoire vive (`/dev/shm`, `/run/audiopitx`) ;
- égaliseur enregistré 2 s après le dernier changement seulement.

Fait :
- mesure sur les deux Pi de test, 30 min de marche normale : environ 5 Mo écrits par jour (Pi 3) ;
- Raspberry Pi OS garde déjà le journal en mémoire vive et monte la carte en `noatime` ;
- sa swap (zram) n'a rien écrit dans son fichier de débordement ;
- écritures sur la carte affichées dans l'onglet Système : moyenne sur 24 h et total depuis le démarrage ;
- Enregistreur en FLAC par défaut : deux fois moins d'écritures qu'en WAV ;
- conseils dans le README : carte d'endurance, système en lecture seule, alimentation ;
- enregistrements sur clé ou disque USB plutôt que sur la carte : chantier 8 (0.9.2) ;
- contrôle avec la 0.9.2 (10 min de marche normale, Enregistreur du Pi 3 sur clé USB) : 5,2 Mo par jour sur le Pi 2,
  4,7 Mo sur le Pi 3. Le compteur de l'onglet Système montrait 2,9 Go par jour sur le Pi 3 : c'était le banc d'essai
  (743 Mo d'enregistrements sur la carte, 20 installations, copies de fichiers), pas la marche normale.

## 2. Analyse des performances audio : carte ADC PCM1802

Le PCM1802 n'a pas de quartz : son horloge SCKI vient du Pi (GPIO4).

À mesurer avec le plugin Analyse audio et un disque de signaux de test :
- bruit de fond, dynamique, THD et THD+N selon le niveau ;
- réponse en fréquence, diaphonie, ronflement, marge avant saturation.

Effet propre à cette carte : la gigue de l'horloge fournie par le Pi.

Prêt : le disque de test (`generer_bilan.py`, 71 plages, 13 min 50 s), avec le J-test (raies de gigue autour
de 11 025 Hz), un sinus long de 3 150 Hz (stabilité de l'horloge), des repères de synchro pour l'écart d'horloge
sur un tour et des balayages pour la réponse impulsionnelle ; THD et diaphonie selon la fréquence (une voie à la
fois, 13 fréquences de 21 Hz à 20 kHz à −6 dBFS, choisies hors des raies du secteur), intermodulation CCIF
(19 + 20 kHz) ; impulsions et musique sans réverbération pour l'écho et la réverbération. `recaler.py` recale une
capture sur le fichier. Essayé sur de fausses captures à 96 kHz : la page du plugin Analyse audio lit la diaphonie à
0,4 dB près de 82 Hz à 20 kHz, et la THD de 314 Hz à 8 kHz.
Gravé, et bilan WM8782 refait avec lui (chantier 3) ; `regler_niveau.py` règle le niveau de la source et
`analyser.py` fait tout le bilan d'une capture. Reste à mesurer la PCM1802 de la même façon.

En cours (2026-12-23), Pi 2 mis à jour (page 2.27.0, moteur 2.4.1), tous les flux coupés, aucun traitement ;
chaîne CD-S300 → Rotel → PCM1802, 96 kHz / 24 bits :
- niveau réglé : gain de la chaîne −2,6 dB à gauche, −2,5 dB à droite, comme pour la WM8782 (ne plus toucher au
  volume du Rotel) ;
- premier constat : chute dans le grave propre à la carte, −12,5 dB à 20 Hz et −9 dB à 31,5 Hz par rapport à 1 kHz
  (la WM8782 sur la même chaîne restait à 0,7 dB près dès 20 Hz) : sans doute des condensateurs de liaison trop
  petits à l'entrée de la carte ; à confirmer par le bilan ;
- **bloquant : parasite à −62 dBFS RMS** (mono, 20 à 500 Hz, raie flottante vers 93 Hz et d'autres vers 151, 187
  et 246 Hz, presque rien à 50 Hz), 20 dB au-dessus du bruit de la chaîne WM8782 (−84,5 dBFS). Essais un geste à
  la fois :
  - pause du lecteur, autre entrée du Rotel : inchangé (ne vient ni du disque ni du lecteur) ;
  - charge du processeur du Pi 2 : inchangé ;
  - câble Ethernet du Pi 2 débranché : −62 → −66 dBFS, et reste à −66 après rebranchement ;
  - câble RCA débranché côté Rotel : raie de 93 Hz disparue (−128 dBFS), revenue au rebranchement ;
  - le Pi 3 n'est plus branché sur le Rotel.
  
  Diagnostic probable : boucle de masse entre le Rotel et le Pi 2, par la tresse du câble RCA, retour par
  l'alimentation du Pi 2 (à découpage ?) et en partie par l'Ethernet. Le Pi 3 (Wi-Fi seul, autre alimentation)
  n'avait pas ce chemin.
- prochains gestes : alimentation du Pi 2 sur la même multiprise que le Rotel, puis autre alimentation (celle du
  Pi 3, officielle) ; à défaut, isolateur de masse sur la liaison RCA ou coupleur Ethernet isolé ;
- ensuite : bilan complet (deux tours du disque, `capture_flux.py --tour 1700` vers flac sur la carte SD du Pi 2,
  `analyser.py` sur le PC), comparaison avec la WM8782, bruit de la carte seule entrée court-circuitée, et
  surveillance des « Trame I2S décalée » du journal (vues avec le moteur 2.4 avant la mise à jour) ;
- outil : le disque gravé n'a qu'une plage (impossible de répéter la plage 3) ; fait : `regler_niveau.py` écoute le
  flux du Pi et reconnaît tous les sinus du disque (fréquence, voies, phase), gain lu de 400 Hz à 5 kHz et réponse
  de la chaîne ailleurs, en lisant le disque normalement ; essayé sur le fichier du disque (56 plages de sinus, gain
  exact à 0,01 dB près, aucun faux sinus) et sur une capture de la PCM1802 ; 17 % d'un cœur sur Pi 2.

Fait (2026-12-24) : bilan complet, Pi 2 (page 2.32.0, moteur 2.7.1), CD-S300 **en direct** (22 kΩ en série, sans
Rotel), deux tours, 0 paquet perdu, aucune « Trame I2S décalée » ; fiche « Bilan PCM1802 » du wiki, figure
`docs/img/bilan-pcm1802.png`, capture et résultats gardés avec le fichier du disque de test
(`AudioPiTx-disque/bilans/2026-12-24-pi2-pcm1802-direct`). La puce est excellente de 500 Hz à 20 kHz (THD −92 à −99
dB de 1 à 4 kHz, −83 dB à 20 kHz, −146 dB/Hz, gigue 5 à 9 ps : l'horloge sans quartz convient). Trois défauts, hors
de la puce :
- boucle de masse par le câble RCA (−71 dBFS RMS, raies à 23,44 Hz × n = 96 000 / 4 096 et 375 Hz = 96 000 / 256,
  qui suivent les réveils du Pi ; période 512 : la raie passe à 187,5 Hz) ; câble débranché : −99,6 dBFS RMS ;
- grave : −6,7 dB et THD −46 dB à 20 Hz (H3, H5, H7) : condensateurs de liaison de la carte, sans doute céramiques
  et petits ; la résistance en série abaisse la coupure (avec le Rotel : −12,5 dB à 20 Hz) ;
- diaphonie capacitive, 6 dB par octave : −76 dB à 1 kHz, −49 dB à 20 kHz.
Outils corrigés au passage : `capture_flux.py --seuil` (et seuil relevé seul après 900 s), WAV « extensible » de
`flac -d` lu par `analyser.py`, `recaler.py`, `regler_niveau.py --wav` (`wavio.py`).

Second bilan le même jour, autre bloc d'alimentation du Pi 2 : bruit −72 dBFS RMS (−89 dB A), raies de 375 et
187 Hz en baisse, 23,4 et 93 Hz inchangées : la boucle de masse reste. Gain +0,36 dB (la pleine échelle de la carte
suit son 5 V) : le 0 dBFS du CD arrive à −0,4 dBFS.

**Troisième bilan (2026-12-29)**, sur le Pi 3 avec 20 kΩ, moteur 2.11.1, deux tours, 0 paquet perdu (wiki en trois langues ;
`AudioPiTx-disque/bilans/2026-12-29-pi3-pcm1802-20k`) : même gain (−0,7 dB), réponse, THD, diaphonie et gigue (8 ps) que
sur le Pi 2, mais un bruit de fond de −64 dBFS RMS avec le secteur à 50 Hz. Ampli et appareils voisins éteints : aucun
changement. Câble RCA débranché côté Pi : −101,7 / −98,5 dBFS RMS, donc boucle
de masse par le câble ; carte, Pi et alimentation propres. Même multiprise : −65,4 dBFS (1 dB de
mieux). À essayer : fil de masse court, isolateur. La « Trame I2S décalée » existe aussi avec la
PCM1802 : corrigée par le moteur 8 min après son démarrage, correction vérifiée sur une capture.

Clos le 2026-12-24 : livrable publié dans le wiki, fiche « Bilan PCM1802 » (méthode, résultats, section « Réglages
conseillés ») et section « Brancher la source » de « Branchement PCM1802 ». Les corrections sur le matériel n'ont pas
été faites ni mesurées ; elles restent des conseils, à essayer un geste à la fois avec un bilan après chacun :
- boucle de masse : fil de masse court entre l'entrée RCA et une broche GND du Pi ; Pi et lecteur sur la même
  multiprise ; sinon isolateur de masse ;
- condensateurs de liaison de la carte : film 2,2 à 4,7 µF (photo de la carte pour les repérer) ;
- niveau : 30 à 33 kΩ au lieu de 22 kΩ pour la marge habituelle (0 dBFS du CD → −2,5 dBFS) ; aujourd'hui −0,75 dBFS.

## 3. Analyse des performances audio : carte ADC WM8782

Mêmes mesures sur la carte WM8782, qui a son propre quartz, pour comparer les deux cartes dans les mêmes conditions
(même source, même méthode).

Fait (Pi 3, 96 kHz / 24 bits, lecteur CD Yamaha CD-S300, préampli Rotel pour régler le niveau), deux fois : avec un
premier disque de 32 plages, puis avec le disque de test de 71 plages. Rapport complet dans le
[wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki/Bilan-WM8782).
- Mesures sur la chaîne complète, lecteur et préampli compris :
  - réponse plate à 0,7 dB près de 20 Hz à 19 kHz ;
  - THD de −89 à −95 dB à fort niveau jusqu'à 1 kHz ; au-dessus, la 2ᵉ harmonique et la diaphonie montent
    d'environ 6 dB par octave (−71 et −69 dB à 20 kHz) ;
  - intermodulation SMPTE −78 dB, CCIF vers −100 dB ; gigue du J-test 50 à 67 ps crête ; aucun écho ;
  - pas de saturation, niveau réglé par le préampli ;
  - limite principale : le bruit de fond du préampli (−84,5 dBFS RMS, 81,5 dB de dynamique) ; la carte seule,
    entrée court-circuitée, fait −94,0 dBFS RMS, soit 91 dB de dynamique (94,9 dB A, fiche technique : 100 dB A).
- Défauts trouvés et corrigés :
  - le Pi prend parfois la trame I2S avec un échantillon de décalage (voies inversées) : l'émetteur 1.13 le
    reconnaît et le corrige ;
  - le moteur 2.4 prenait la diaphonie d'un sinus de 20 kHz d'une seule voie pour une trame décalée : corrigé en 2.4.1 ;
  - plugin Analyse audio 1.1.0 : sept défauts de mesure, dont la THD gonflée par le bruit, la trace du palier
    précédent et une fausse alerte de ronflement ;
  - `analyser.py` écartait de la THD les harmoniques qui tombent sur une raie parasite : il retire maintenant la
    puissance de la raie.

Reste, pour la comparaison avec la PCM1802 (chantier 2) : une mesure sans le préampli pour attribuer la polarité
inversée, la légère compression aux très bas niveaux et la 2ᵉ harmonique qui monte dans l'aigu.

## 4. Intégration du protocole Snapcast

Ajouter Snapcast (lecture synchronisée sur plusieurs pièces) comme nouveau flux, à côté de VBAN, Sendspin et DLNA :
- le Pi comme source d'un serveur Snapcast existant, ou serveur intégré ;
- marche / arrêt et réglages depuis la page web et l'appli Companion ;
- charge processeur mesurée sur Pi 2.

Fait (0.9.2, passerelle Snapcast 1.0.0, émetteur 1.14, page web 2.21.0), essayé avec le Pi 2 comme serveur et le
Pi 3 comme lecteur :
- deux modes : **serveur intégré** (`snapserver` du paquet Debian, lancé par le service avec une configuration écrite
  d'après le format de la source) ou **serveur existant** (envoi vers sa source TCP `mode=server` ; la page donne la
  ligne à ajouter à sa configuration et signale un format différent) ;
- son sans perte : capture du Pi 2 et sortie du lecteur identiques au bit près, dans les deux modes ; 24 bits passés
  sur 4 octets comme l'attend Snapcast ;
- écart d'horloge entre la carte ADC et le Pi mesuré et compensé (une trame retirée ou doublée là où le signal varie
  le moins) ; essai sur 10 min de dérive simulée à ±45 ppm : erreur restée sous 1 ms ;
- serveur intégré en priorité temps réel (`SCHED_RR` 10, sous l'émetteur) : sans elle, sur Pi 2, un recalage du flux
  toutes les 5 à 20 s et un à-coup chez les lecteurs ; avec elle, aucun en 5 min ;
- copie du flux demandée à l'émetteur seulement tant qu'un lecteur est connecté ; changement de format de la source
  suivi (serveur relancé, lecteurs reconnectés seuls) ; Opus rééchantillonné en 48 kHz par snapserver ;
- page web : zone Flux Snapcast (mode, nom, codec, retard, contrôle ouvert ou fermé au réseau), lecteurs avec volume,
  coupure et retard propre, pastille, chaîne audio, rangée dans l'onglet Statut ; sauvegarde de la configuration ;
  lien vers Snapweb s'il est installé ;
- `install.sh` installe `snapserver` (son propre service désactivé) et l'utilisateur `audiopitx-snapcast`
  (pas `DynamicUser` : Avahi a besoin du bus D-Bus du système) ;
- charge sur Pi 2, 96 kHz / 24 bits, un lecteur : snapserver 18,5 % d'un cœur en FLAC (8,8 % en PCM), passerelle
  10,7 %, émetteur + 6 % ; moins de 2 % sans lecteur.

Complété ensuite (0.9.2, appli Companion 0.9.2) :
- appli Companion : zone Snapcast (marche / arrêt, mode, codec, retard, contrôle), lecteurs avec volume, coupure et
  retard propre ;
- essai multipièce : Pi 3 serveur (musique du disque de test, FLAC 96 kHz / 24 bits, tampon 1 s), deux lecteurs
  Volumio (snapclient 0.26, carte son USB et JustBoom Digi) pendant 9 min : aucun recalage, 96 % des blocs de 10 ms
  identiques au bit près à l'entrée (le reste aux trames retirées ou doublées pour suivre l'horloge, 17 ppm) ;
  lecteurs revenus seuls après un redémarrage du service ; charge du Pi 3 : moteur 8 %, service Snapcast 15,6 %.

## 5. Plugin filtre résonant

Filtre passe-bas, passe-haut ou passe-bande avec résonance réglable, appliqué au flux en direct :
- fréquence et résonance réglables depuis la page ;
- pilotage possible par la surface de contrôle MIDI.

Fait (0.9.2, plugin Filtre résonant 1.0.0, moteur audio 2.2, page web 2.24.0, plugin MIDI 1.2.0, Companion 0.9.2),
essayé sur le Pi 2 (tests, charge) et le Pi 3 (musique, mesure en vrai) :
- filtre à variables d'état trapézoïdal dans le moteur, après les égaliseurs : passe-bas, passe-haut, passe-bande,
  12 ou 24 dB par octave, fréquence 20 Hz à 20 kHz, résonance 0 à 100 % (Q 0,71 à 12, bosse de +21,6 dB), gain
  −24 à +12 dB ; réglages lissés sur 10 ms, type, pente et bypass par un fondu de 20 ms ; en service tant que le
  plugin est activé (`FLT_ON`, écrit par la page seule), en bypass à l'installation ;
- console : carte avec courbe glissable (fréquence à l'horizontale, résonance à la verticale), boutons, gain maximal
  du réglage ; appli Companion : même carte ;
- plugin MIDI 1.2.0 : fréquence, résonance, gain, bypass, type, pente, et **balayage DJ** sur un bouton (milieu
  neutre, gauche passe-bas, droite passe-haut) ;
- tests du moteur : 3 types × 2 pentes × 3 résonances × 7 fréquences à 0,014 dB au plus de la théorie, balayage très
  rapide stable, bypass et plugin désactivé au bit près ; mesure en vrai sur le Pi 3 (sons purs du disque de test,
  `tools/bilan-sonore/mesure_filtre.py`) : ±0,1 dB de la théorie jusqu'au bruit de fond ;
- charge sur Pi 2, 96 kHz / 24 bits : moteur 9,5 % d'un cœur en 12 dB, 10,2 % en 24 dB (6,9 % tout en bypass) ;
  coefficients recalculés toutes les 32 trames et seulement quand un réglage bouge.

Avec, en 0.9.2 :
- **égaliseur paramétrique en plugin** (Égaliseur paramétrique 1.0.0, `EQ_ON`) : la console ne garde que le gain
  d'entrée et les vumètres ; mise à jour depuis une version antérieure : plugin installé et activé seul, réglages
  conservés (essayé sur les deux Pi) ; désactivé, il n'est plus calculé ;
- voyant **BitPerfect** dans la console et l'appli (sortie du moteur identique au bit près à la carte) ;
- en-tête de la page réservé aux flux : pastilles **Santé** (incidents de la dernière minute) et **Connexion**
  (Wi-Fi ou Ethernet, signal, ping de la box), à la place des pastilles égaliseur et format ; santé et connexion
  aussi dans l'appli.

## 6. Plugin émetteur infrarouge

Envoyer des codes infrarouges depuis le Pi (LED infrarouge sur une broche GPIO) pour piloter les appareils de la
chaîne, par exemple :
- allumer l'amplificateur quand le son arrive, l'éteindre après un silence ;
- changer d'entrée.

Prévoir l'apprentissage ou la saisie des codes de la télécommande.

Fait (0.9.2, plugin Télécommande infrarouge 1.0.0, page web 2.20.0) :
- LED sur GPIO12 (broche 32), pilote `pwm-ir-tx` : porteuse du PWM matériel. Mesuré sur Pi 2 et Pi 3 : aucun
  débordement de la capture audio, même avec des rafales de 300 ms. L'autre pilote, `gpio-ir-tx`, en provoquait
  au-delà de 100 ms (interruptions coupées) ; il ne sert que sur Pi 5, trame par trame ;
- matériel déclaré par le plugin (`"hardware"` dans `plugin.json`) et mis en service par la page web : overlay
  chargé à chaud et bloc à elle dans `config.txt`, broches choisies par la page (jamais celles de l'I2S ni de SCKI) ;
- bibliothèque de 30 appareils de 14 marques (Yamaha, Marantz, Sony, Pioneer, Denon, Onkyo, NAD, Rotel…), tirée
  d'IRDB et de Flipper-IRDB (`tools/ir/make_codes.py`) ; apprentissage avec un récepteur 38 kHz (NEC, Sony, RC5,
  RC6, Denon, Kaseikyo, JVC, ou relevé brut), saisie par protocole ou code Pronto ;
- page « Télécommande » (port 8943) ; séquences quand le son arrive et après un silence ;
- Home Assistant : entités créées par la découverte MQTT (boutons, entrée, marche, son présent, automatique), ou
  API HTTP ;
- essai d'endurance d'une heure sur Pi 3, flux VBAN en marche : près de 2 000 envois, 430 apprentissages (par le
  module `rc-loopback`), commandes Home Assistant, broker coupé, plugin redémarré, rafales de 80 demandes. Aucun
  débordement ni paquet perdu ; plugin à 2 % d'un cœur en moyenne, mémoire stable (30 Mo) ;
- signal relevé sur la broche 32 pendant un envoi : trame NEC complète, porteuse 38 kHz, rapport cyclique 31 %.

Reste : essai avec une vraie LED devant un appareil (seul le signal sur la broche a été relevé) ; Pi 5.

## 7. Wiki de documentation

Fait : la documentation est dans le [wiki](https://github.com/AlexandreLuce/AudioPiTx/wiki), en cinq parties :
- **Démarrer** : démarrage rapide pas à pas, matériel et comparatif des cartes ADC, branchements, installation ;
- **Utiliser** : page web, égaliseur, Wi-Fi, sauvegarde et entretien, sécurité, appli Android ;
- **Flux** : VBAN, Sendspin, DLNA, Snapcast ;
- **Plugins** : une page par plugin, écrire un plugin (SDK) ;
- **Aide et projet** : dépannage par thème, questions fréquentes, glossaire, mesures, fonctionnement interne et
  API, participer.

Le README est devenu une présentation (points forts, formats, images) avec le sommaire du wiki. Formulaires de
tickets « Retour d'essai » et « Problème » ajoutés au dépôt.

La page Snapcast a suivi avec le chantier 4.

**En trois langues (2026-12-29)** : les 46 pages sont aussi en anglais (`EN-…`) et en allemand (`DE-…`), avec un choix de
langue en haut de chaque page (l'accueil est en anglais depuis le 2026-12-30) ; barre latérale et pied de page en trois langues. Le français fait référence : une page
changée l'est dans les trois langues, et `tools/test_liens.py` contrôle les liens des 140 pages.

## 8. Stockage externe pour le plugin Enregistreur

Enregistrer sur une clé ou un disque USB plutôt que sur la carte SD. L'Enregistreur est de loin ce qui écrit le plus :
environ 1,4 Go par heure en FLAC 96 kHz / 24 bits, 2 Go en WAV. En mode automatique, il efface les plus anciens fichiers
pour faire de la place, ce qui use la carte en continu.

Fait (0.9.2, Enregistreur 1.3.0, essayé sur Pi 2 et Pi 3 avec une clé FAT32 et des images FAT32, exFAT et ext4) :
- montage automatique par la page web, au démarrage ou à chaud, dans `/media/audiopitx/usb` : dossier ouvert au seul
  groupe `audiopitx-usb`, donné aux plugins qui déclarent `"storage": ["usb"]` ; jamais exécutable ; un disque déjà
  utilisé par le système (Pi démarré sur USB) n'est pas touché ;
- réglage « Support des enregistrements » (carte SD ou clé USB) ; place libre de chacun dans la carte du plugin, sa
  page et l'onglet Système ; sans clé, rien n'est écrit sur la carte à la place ;
- bouton « Éjecter » (carte du plugin, sa page, onglet Système) : fichier fermé, puis démontage, en 1 s environ ;
- clé arrachée pendant un enregistrement : fichier fermé, retour à l'arrêt dans la seconde, clé remontée seule au
  retour ; les dernières secondes encore en mémoire sont perdues (fichier tronqué, signalé) ;
- SDK 1.3.0 : `ap.usb()` et droit `storage` de l'API, pour d'autres plugins.

## 9. Moteur audio indépendant des protocoles

Le DSP produit un flux audio commun que VBAN, Sendspin, DLNA, Snapcast, l'écoute et les plugins consomment
indépendamment. Jusqu'ici, l'émetteur fabriquait des paquets VBAN et en envoyait une copie UDP à chaque destinataire :
chaque protocole recevait le format VBAN, un destinataire de plus chargeait l'émetteur, et changer un réglage VBAN
coupait la capture.

Fait (0.9.2, moteur audio 2.0, flux VBAN 1.0, Sendspin 1.2.0, DLNA 1.2.0, Snapcast 1.1.0, SDK 1.4.0, page web 2.22.0),
essayé sur le Pi 2 (armhf, PCM1802) et le Pi 3 (arm64, WM8782, musique) :
- `audiopitx-engine` (ex-émetteur) : capture, gain, égaliseurs, niveaux ; écrit le son une seule fois dans
  `/run/audiopitx/audio` (anneau en mémoire partagée de 2¹⁸ trames, entiers 32 bits à 24 bits utiles, verrou de
  séquence, réveil par futex, heure de capture, état et discontinuités) ; plus rien sur le réseau ;
- chaque lecteur garde sa position : un lecteur lent ne perd que son propre son, sans gêner le moteur ni les autres ;
  moteur redémarré : nouveau fichier repris seul ;
- `audiopitx-vban` : service à part, sans droits ; marche / arrêt et réglages sans couper la capture ; résolution et
  canaux propres à VBAN ;
- Sendspin, DLNA, Snapcast, écoute et plugins lisent le flux commun : toujours 24 bits stéréo ; Snapcast et Sendspin
  horodatent sur l'heure de capture donnée par le moteur ;
- tests : `engine/test_bus.c` (contenu trame par trame, réveil ≈ 375 fois par seconde, retard de lecture 0,05 ms,
  lecteur lent rattrapé, moteur sans horloge puis redémarré) et `engine/test_bus.py`, sur les deux Pi ; Snapcast
  (Pi 3 serveur, lecteur sur le Pi 2) et DLNA WAV identiques au bit près au flux commun ; Sendspin : 50 blocs par
  seconde, horodatages continus à 1 µs près ; lecture depuis le bac à sable d'un plugin vérifiée ;
- charge sur Pi 2, 96 kHz / 24 bits : VBAN seul, 19,2 % d'un cœur (moteur 15,1 %, VBAN 4,1 %) contre 16,4 % pour
  l'émetteur 1.14 ; avec un lecteur Snapcast, 29 % (moteur 16 %, VBAN 5 %, passerelle 8 %) contre 33,6 % (émetteur
  22,9 %, passerelle 10,7 %).

Reste : l'appli Companion n'a pas besoin de changer (API compatible) ; plugins d'autres langages : lire le flux
commun (`engine/audiobus.h`), la copie UDP n'existe plus.

## 10. Plugin écho et réverbération

Ajouté à la demande de l'utilisateur : un écho et une réverbération appliqués au flux en direct, après le filtre
résonant, avec cinq préréglages.

Fait (plugin Écho et réverbération 1.0.0, moteur audio 2.3, page web 2.25.0, plugin MIDI 1.3.0) :
- **écho** « à bande » dans le moteur : niveau (envoi), temps 10 ms à 2 s (tap tempo dans la console et au MIDI),
  répétitions 0 à 95 %, tonalité (passe-bas sur chaque répétition), stéréo ou ping-pong ; temps changé : la tête de
  lecture glisse (vitesse 0,5 à 1,5), puis retard entier exact ;
- **réverbération** : pré-délai, 4 diffuseurs par voie, 8 lignes bouclées par une matrice de Hadamard ; taille, durée
  (vraie RT60), amortissement (RT60 à 4 kHz), pré-délai ; niveau de la traîne indépendant de la durée ;
- niveaux = envois : au **bypass**, répétitions et traîne s'éteignent d'elles-mêmes, puis plus rien n'est calculé et
  la sortie redevient identique au bit près ; plugin désactivé : retours coupés en 20 ms ;
- console : carte avec réponse dans le temps (son direct, échos, enveloppe de la traîne), pastille « traîne » ;
  **préréglages** 1 à 5 (rappel ; « Rec » puis un numéro pour enregistrer), gardés par le plugin, 5 d'usine ;
- plugin MIDI 1.3.0 : tous les réglages, bypass, ping-pong, tap tempo, préréglages et Rec ;
- page web : un plugin peut déclarer jusqu'à 16 actions (8 avant) ;
- tests du moteur (`engine/test_dsp.c`, `FX_ONLY=1` pour ceux-là seuls) : temps de l'écho à la trame près, niveaux
  des répétitions à 0,01 dB de la théorie, tonalité, ping-pong, RT60 mesurée à 1 % de la durée réglée (0,5 à 6 s,
  tailles 0 à 100 %, 48 à 192 kHz), traîne puis sortie au bit près, ancien son jamais relu, réglages tournés au
  hasard toutes les 10 ms : stable ;
- charge sur Pi 2, 96 kHz / 24 bits (calcul seul) : écho +3,9 % d'un cœur, réverbération +12 % ; rien en bypass une
  fois la traîne finie. Moteur en service sur le Pi 2 (96 kHz) : 15,5 % d'un cœur effets coupés, 21,2 % avec
  l'écho, 35,2 % avec écho + réverbération ;
- signal réel (Pi 3, sons purs du disque de test) : 1re et 2e répétitions de l'écho à 0,1 % du niveau réglé, de 4 à
  19 kHz, retard exact ; décroissance de la réverbération cohérente (0,53 s pour 0,5 s), mais imprécise sur un sinus
  seul (battements entre modes) : à refaire sur les salves de bruit rose et les impulsions du disque de test ;
- page : graphique dans le temps qui suit sa largeur (texte à 11 px), préréglages publiés à plat dans le statut du
  plugin (`p1`…`p5`, `p1d`…`p5d` : le statut n'admet que des valeurs simples).

Reste : la carte dans l'appli Companion.

## 11. Intégration d'un émetteur Bluetooth

Envoyer le son vers une enceinte ou un casque Bluetooth (profil A2DP, le Pi en source), comme un flux de plus à côté
de VBAN, Sendspin, DLNA et Snapcast.

Fait (plugin « Émetteur Bluetooth » 0.1.0, expérimental, page web 2.28.0) :
- plugin sans droits qui lit le flux commun, le rééchantillonne (soxr) à la fréquence du codec et l'envoie par
  bluez-alsa ; recherche, appairage sans saisie, connexion et reconnexion automatique depuis sa carte ; état de la
  liaison, codec, retard estimé ;
- clé `hardware` « bluetooth » : la page débloque la radio et règle bluez-alsa en émetteur seul (SBC, aptX, aptX HD,
  LDAC) tant que le plugin est activé ; utilisateur système au nom du plugin, seul accepté par le bus D-Bus ;
- codec automatique : aptX HD (24 bits) si l'appareil l'accepte, sinon aptX, sinon SBC (qualité réglable) ;
- mesures sur Pi 3 en Wi-Fi :
  - vers un Volumio : aptX HD à −80 dB de bruit + distorsion à 1 kHz, silence à −127 dBFS ; SBC à −66 dB ;
  - pertes de son : 0 à 105 ms en 2 min ;
  - vers un PC Windows (SBC) : retard bout à bout de 0,51 à 0,53 s, 3 à 10 coupures en 150 s ;
  - charge de 12 % d'un cœur ; le Wi-Fi du Pi 3 souffre de l'envoi (même puce) ;
  - détails dans le wiki, page « Émetteur Bluetooth ».
- essai de 2 h (2026-12-23), Pi 3 en Wi-Fi vers le Volumio en aptX HD, avec DLNA, WLED, écho, filtre, MIDI et une
  écoute VBAN 96 kHz sur un PC en marche :
  - une coupure de liaison, reconnectée seule en 3 s ;
  - 9,7 s de son perdu par la radio (0,13 %) : 969 paquets de 10 ms en 228 sauts de 10 à 280 ms, réguliers sur les
    2 h, sans lien avec la charge du Wi-Fi ;
  - côté Pi : ni débordement, ni trou, ni redémarrage ; plugin à 10 % d'un cœur, mémoire stable ;
  - la connexion lancée par le Pi échouait (« In Progress ») : elle a été lancée depuis le Volumio ; à regarder.
- **avec les autres flux** (2026-12-28, demande de l'utilisateur ; page 2.45.0, plugin 0.3.4, publié en 0.9.3) : carte du plugin
  dans *Flux & réglages*, et case « Bluetooth » dans la chaîne audio. Il reste un plugin : installé depuis l'onglet *Plugins*,
  qui renvoie vers sa carte. Pas installé : une ligne le propose. Seul ce plugin est relu (`/api/plugins?id=`), onglet affiché.

Fait (plugin 0.1.1 puis 0.2.0, 2026-12-23, essayés sur le Pi 3 vers ce PC Windows 11 ; le Volumio .85 n'existe
plus) :
- 0.1.1 : connexion du seul profil son (ConnectProfile A2DP), busctl attend 60 s, « In Progress » : attente de la
  connexion déjà en cours puis un nouvel essai ; essais : connexion lancée par le Pi en 2 s (son en 6 s), connexion
  demandée pendant une reconnexion automatique « fait » en 3 s, liaison coupée hors du plugin reconnectée en 3 s ;
- 0.2.0 (demande de l'utilisateur : choix des codecs selon le récepteur) : fréquences de chaque codec lues sur
  l'appareil (GetCodecs), fréquence demandée à la connexion (SelectCodec, propriété Sampling) : celle du moteur si
  l'appareil la prend, sinon la plus haute qui la divise exactement (96 -> 48 kHz, 88,2 -> 44,1) ; refusée : même
  codec à la fréquence de l'appareil ; essai : liaison forcée en 44,1 kHz remise en 48 kHz en 6 s ;
- tools/test_bt_connexion.py (10 cas) et tools/test_bt_codec.py (22 cas) ; réception sur un PC Windows par l'API
  AudioPlaybackConnection (script PowerShell, hors dépôt).

Reste :
- un appareil aptX / aptX HD pour revoir le choix automatique avec la 0.2.0 (le Volumio .85 n'existe plus) ;
- moins de pertes radio : essayer le Pi en Ethernet (Wi-Fi coupé) et d'autres distances ;
- Pi 2 : la clé KY-BT100 essayée ne démarre pas (noyau 6.18) ; essayer une clé plus récente ;
- AAC indisponible dans bluez-alsa de Debian ; LDAC proposé mais pas essayé (pas d'appareil).

## 12. Plugin WLED Audio Sync

Faire réagir des rubans LED pilotés par WLED (version « Sound Reactive ») à la musique captée par le Pi, sans micro
sur les modules : le plugin envoie les données « Audio Sync » de WLED par UDP (multicast 239.0.0.1, port 11988 par
défaut).

Fait (plugin `wled` 1.0.1, 2026-12-23) : plugin simple, sans page ni carte dans la console (réglages, boutons et état
dans sa carte de l'onglet Plugins), à la demande de l'utilisateur.
- lit le flux commun après le gain et les égaliseurs, ramené à 44,1 ou 48 kHz, par blocs de 20 ms ; paquets v2 de
  44 octets 50 fois par seconde : niveau brut et lissé, 16 bandes de WLED (43 Hz à 9,3 kHz, ramenées à l'octave : un
  bruit rose donne 16 bandes égales), battement sur les graves, fréquence dominante et son amplitude ;
- réglages : destination (multicast ou modules listés, IP ou noms `.local`), port, gain automatique (niveau fort
  amené à −12 dB), gain, seuil de bruit, lissage ; boutons suspendre / reprendre / vérifier les modules ;
- état : niveau et spectre envoyés, gain, battements, état de chaque module listé (`/json/info` : AudioReactive,
  réception, données reçues), **autre émetteur Audio Sync** repéré sur le même port (les modules mélangeraient les
  deux flux) ;
- pas de découverte mDNS : les noms `wled-xxxx.local` se résolvent déjà sur le Pi (avahi), et le multicast touche
  tous les modules sans les connaître ;
- vérifié : calcul juste sur bruit rose et sinus (fréquence dominante à 1 Hz près) ; le module WLED-1M
  (192.168.1.11, WLED 16.0.1, ESP32, 426 LED) passe en « UDP sound sync – receiving » avec nos seuls paquets en
  envoi direct ; charge en service à 96 kHz **15 % d'un cœur de Pi 2** (au départ 28 %), **10 % sur Pi 3**, 31 Mo ;
- essai sur le Pi 3 avec le disque de bilan (1.0.1) : les LED suivent les sons et s'éteignent dans les silences ;
  décalage mesuré par la vue en direct de WLED (WebSocket) et des créneaux envoyés au module : **5 à 120 ms (souvent
  40) avec Gravimeter**, 0,6 à 1,2 s avec Waterfall (effet qui défile par pas, sur le niveau lissé) ; le protocole
  temps réel de WLED donne 20 à 70 ms par le même chemin, donc la réception Audio Sync n'ajoute rien de notable ;
  50 paquets/s gardés (pas mieux à 33 ou 20) ;
- 1.0.1 : compteur de paquets à sa place (octet 17, 8 bits, comme WLED), pression sonore remplie, vérification des
  modules qui ne s'arrête plus sur une réponse HTTP invalide ;
- doc : page du wiki « Plugin WLED Audio Sync ».

À savoir : 192.168.1.88 (Music Assistant / Home Assistant) émet lui aussi de l'Audio Sync vers 239.0.0.1:11988
(environ 39 paquets/s quand il joue) ; le plugin le signale.

À savoir aussi : le plugin ne voit pas un autre AudioPiTx qui envoie en direct aux mêmes modules (seulement le
multicast) ; un seul Pi par groupe de modules. Le module essayé, au Wi-Fi faible, a raté la première résolution
d'adresse (ARP) du Pi 3.

Publié dans la 0.9.2 (release mise à jour le 2026-12-23). Installé sur le Pi 3 (en service, envoi direct vers
192.168.1.11) et le Pi 2 (désactivé).

## 13. Surface MIDI compatible avec les principales surfaces de contrôle

Ajouté à la demande de l'utilisateur : le plugin MIDI ne connaissait que l'Akai MPK mini ; il doit reconnaître les
surfaces de contrôle courantes et en tirer parti (encodeurs sans fin, voyants, curseurs motorisés, écran).

Fait (plugin MIDI 1.5.0) :
- **profils** (`plugins/midi/profiles.py`) : disposition d'usine, associations par défaut et retour d'état pour
  Akai MPK mini mk2 et mk3, APC mini et APC mini mk2, Novation Launch Control XL et Launchkey Mini mk3, Korg
  nanoKONTROL2, Behringer X-Touch Mini, Arturia MiniLab 3, surfaces **Mackie Control** (X-Touch, X-Touch One,
  iCON, QCon…) ; reconnus d'après le nom ALSA, ou choisis dans la page ; un jeu d'associations par profil ;
- profil **générique** : chaque commande reçue apparaît dans le dessin de la page, prête à recevoir une fonction ;
- **encodeurs relatifs** (codages 1 / 127, 65 / 63 et 1 / 65 Mackie, accélération), reconnus seuls à
  l'apprentissage ; **CC 14 bits** ; **changement de programme** (pédaliers) ; pad en mode « suit la commande »
  (kill tant qu'il est enfoncé) ;
- **retour vers le contrôleur**, 10 fois par seconde : voyants (fonctions en marche, préréglage en cours, bande
  choisie, enregistrement), pads en couleur de l'APC mini mk2, voyants SysEx du Launch Control XL, anneaux et
  écran Mackie, curseurs motorisés ; une commande que la main vient de bouger n'est pas reprise pendant 0,4 s ;
- associations de la version 1.4 reprises ; essais sans matériel : faux SDK, messages injectés (504 vérifications),
  page vue dans Edge sans fenêtre.

Reste : essayer chaque profil avec le vrai contrôleur (seul le MPK mini mk2 l'a été) ; profils à ajouter selon les
retours (MPK mini Plus, Launchkey mk4, Launch Control XL 3, contrôleurs DJ).

## 15. Outil de collecte de statistiques anonymes

Ajouté à la demande de l'utilisateur (2026-12-23) : savoir sur quelles configurations AudioPiTx tourne, pour
orienter les essais avant la 1.0 (voir l'objectif en tête de cette liste).

À définir :
- ce qui est collecté : par exemple modèle de Pi, système, carte ADC, format, versions, flux et plugins utilisés,
  santé (débordements de la capture, redémarrages) ; jamais d'adresse, de nom de réseau, de mot de passe ni de
  réglage personnel ;
- consentement : désactivé par défaut, activé par l'utilisateur dans la page web, avec l'aperçu exact de ce qui est
  envoyé ;
- envoi et réception : identifiant aléatoire, révocable ; où les données arrivent et qui les lit ;
- publication : synthèse des configurations vues (wiki ou page de mesures).

Décision de l'utilisateur (2026-12-23) : **sans serveur d'abord** ; l'envoi automatique pourra venir après.

Fait (page web 2.30.0, `web/audiopitx_report.py`) :
- zone **Rapport anonyme** dans l'onglet Système : rapport construit à la demande (`GET /api/report`), affiché en
  entier, **Copier**, **Ouvrir un retour d'essai sur GitHub** (formulaire « Retour d'essai » pré-rempli : version,
  Pi, carte, et le rapport dans un nouveau champ « Rapport de la page ») ; le Pi n'envoie rien ;
- liste blanche : modèle de Pi, mémoire (taille du commerce), architecture, système, noyau ; carte de capture (avec
  ou sans quartz), fréquence, format, trame I2S corrigée ; noms des cartes son (sans chemin USB) ; versions ; flux
  en marche et leur format ; plugins installés et en marche ; type de réseau ; durée depuis le démarrage,
  débordements, redémarrages du moteur, alertes d'alimentation, température ;
- `tools/test_rapport.py` : faux Pi rempli de noms, d'adresses, de jetons et de mots de passe ; rien ne ressort,
  ni dans le texte, ni dans le lien, ni dans les données ;
- essayé par un relais local (page de la copie de travail, données du Pi 3) dans Edge, largeur PC et téléphone.

Essayé sur le Pi 3 (page 2.30.2, publiée dans la v0.9.3) : rapport juste (Pi 3, 1 Go, aarch64, carte à quartz en
96 kHz, flux et plugins en marche, Wi-Fi, santé), aucun nom, adresse IP ou Bluetooth, réseau Wi-Fi ni chemin dans le
texte, le lien ou les données ; lien GitHub de 1 928 caractères. La page 2.30.2 corrige la hauteur du texte, réduit
à 4 px quand il était préparé zone repliée ou après un changement d'onglet ou une rotation. Exemple réel dans le
wiki (Participer). `main` mis à jour : le champ « Rapport » du formulaire GitHub est en service.

Plus tard, si l'utilisateur le veut : envoi automatique (serveur à choisir), synthèse publiée ; appli Android.

## 16. Vérification automatique des mises à jour

Ajouté à la demande de l'utilisateur (2026-12-23) : que le Pi signale lui-même qu'une nouvelle version d'AudioPiTx
est publiée, au lieu d'aller voir sur GitHub.

Fait (page web 2.29.0, `web/audiopitx_update.py`) :
- **manifeste** `release.json` à la racine : versions de la page, du moteur, des flux, du SDK et de chaque plugin
  fourni (`python3 web/audiopitx_update.py --manifest . release.json`, `--check-manifest` avant de publier) ;
  `install.sh` écrit celui de l'installation dans `/opt/audiopitx-web`. La comparaison se fait composant par
  composant : une version republiée sous le même numéro (v0.9.2 rafraîchie) est vue aussi ;
- **vérification** : 2 min après le démarrage de la page puis au plus une fois par jour, et « Vérifier
  maintenant » ; dernière release du dépôt (préversions comprises) par l'API GitHub, puis son `release.json` ; rien
  d'envoyé que la requête (`User-Agent: AudioPiTx`) ; désactivable (`/etc/default/audiopitx-update`) ;
- **affichage** : zone « Mises à jour » de l'onglet Système (installé, dernière version publiée, ce qui change,
  notes, journal) et pastille « Mise à jour » dans l'en-tête ; `/api/status` porte un indice `update` ;
- **installation d'un clic** : service `audiopitx-update` (survit au redémarrage de la page), archive de la release
  téléchargée en HTTPS, décompressée sans chemin dangereux, puis `install.sh` ; réglages gardés ;
- **retour en arrière** : `install.sh` garde les sources installées (`/var/lib/audiopitx/src/current`, 2 Mo) et les
  précédentes (`previous`) ; « Réinstaller la version précédente » échange les deux ;
- **essayé sur le Pi 2** avec un faux GitHub servant une page 2.29.1 : vérification, installation en 83 s, retour en
  82 s, réglages identiques, moteur sans débordement ; puis vérification contre le vrai GitHub (v0.9.2 sans
  manifeste : « à jour », sans erreur) ;
- **release v0.9.2 republiée avec `release.json`** (tag sur cd25156) : le Pi 2 lit le manifeste de GitHub, « à jour ».

- **Pi 3 (Wi-Fi) mis à jour** (page 2.29.0, moteur 2.5.0) : réglages identiques, santé « ok », sources gardées à
  root ; vérification contre le vrai GitHub : « à jour », sans erreur. `install.sh` ne demande plus de redémarrer
  que si la configuration de démarrage a changé.

- **appli Android** (Companion build 14, release v0.9.2 rafraîchie) : bandeau en haut des onglets (indice `update` de
  `/api/status`), carte « Mises à jour » dans Système (installer, suivre, revenir en arrière, vérifier, vérification
  quotidienne) ; essayée sur l'émulateur avec un faux Pi (installation et retour simulés, page coupée 6 s) et avec le
  Pi 3.

À faire à la prochaine release qui change un composant : une vraie mise à jour de bout en bout depuis GitHub.

## Bilan avant la 1.0 (2026-12-23)

Ce qui est solide :
- fonctions complètes pour l'usage visé : capture, quatre flux, traitements, plugins, page web, appli Android ;
- mesures sonores publiées (WM8782), charge mesurée sur Pi 2 et Pi 3, carte SD ménagée (≈ 5 Mo par jour) ;
- essais de robustesse : 8 h d'endurance sans défaut, services tués revenus seuls, page sous charge, requêtes
  hostiles, réseau coupé, point d'accès de secours ; audit de sécurité du 2026-12-21 ;
- mises à jour depuis la page et l'appli, avec retour à la version précédente.

Ce qui manque :
- **matériel** : deux Pi seulement (Pi 2 et Pi 3), une seule carte ADC mesurée ; aucun essai sur Pi 4, Pi 5 ou
  Pi Zero 2 W ; la PCM1802 n'a pas son bilan (chantier 2) ;
- **installation neuve** : `install.sh` est relancé sur des Pi déjà installés depuis des semaines ; aucune
  installation récente sur une carte SD neuve, en suivant seulement le Démarrage rapide ;
- **durée** : rien au-delà de 8 h ; aucune coupure de courant (les essais l'ont exclue, par prudence pour le banc) ;
- **non-régression** : des tests existent (`engine/test_dsp.c`, `engine/test_bus.c`, outils de robustesse) mais
  rien ne les lance à chaque modification ; la page web et l'API n'ont pas de test ;
- **essais par d'autres** : aucun retour extérieur pour l'instant, alors que c'est le critère de la 1.0 ;
- **branches** : `main` a 9 commits de retard sur `dev`, d'où partent les releases (depuis : tout se fait sur
  `main`, `dev` supprimée le 2026-12-24) ;
- **fonctions expérimentales** : décision de l'utilisateur (2026-12-23) : l'**émetteur Bluetooth (11) est à finir
  avant la 1.0** ; la **seconde entrée (14) reste expérimentale** et ne bloque pas la 1.0 (chantier 14 abandonné
  le 2026-12-24, son code retiré) ;
- **statistiques anonymes** (15) : utiles pour savoir ce qui tourne chez les autres, à définir.

## 17. Installation neuve et matériel couvert

But : qu'une personne qui suit le Démarrage rapide arrive à un Pi qui diffuse, sur le matériel annoncé.
- installation sur une **carte SD neuve**, Raspberry Pi OS Lite trixie 32 et 64 bits, en suivant seulement le
  Démarrage rapide (chronométrée) ; noter chaque écart avec la doc ;
- `install.sh` relancé deux fois de suite sans effet de bord ; installation sans accès à Internet pendant
  `install.sh` : message clair si un paquet manque ;
- **Pi 4 et Pi 5** (et Pi Zero 2 W si possible) : capture, flux, page, charge ; matériel à trouver ;
- **autres cartes ADC I2S** (PCM1808, cartes « HiFiBerry DAC+ADC », carte USB) : au moins une de plus ;
- tableau « matériel essayé » dans le wiki, mis à jour à chaque retour.
Critère : deux installations neuves sans aide extérieure, et un tableau de compatibilité publié.

## 18. Fiabilité dans la durée

- endurance de **7 jours** sur les deux Pi, flux et plugins habituels (outil `tools/robustesse`, mêmes relevés que
  l'essai de 8 h) : mémoire, débordements, redémarrages, écritures sur la carte ;
- **coupures de courant** (avec l'accord de l'utilisateur, une à la fois) : le Pi revient seul, réglages et
  égaliseurs intacts, carte SD saine (`fsck`) ; essayer aussi pendant un enregistrement et pendant une mise à jour ;
- option documentée de **système en lecture seule** (overlay de Raspberry Pi OS) : ce qui marche encore
  (réglages, enregistreur sur clé USB, mises à jour) ;
- **vraie mise à jour de bout en bout depuis GitHub** (chantier 16), puis retour à la version précédente ;
- arrêt propre depuis la page et l'appli, redémarrage après une longue coupure du réseau.
- **chien de garde de systemd** : fait le 2026-12-26 (moteur 2.8.1, VBAN 1.0.2, page, DLNA, Snapcast, Sendspin, Wi-Fi) :
  un service figé est relancé après 30 s à 3 min sans signe de vie. À essayer sur un Pi (`kill -STOP` du service) ;
- **contrôle de santé après une mise à jour** (fait le 2026-12-26, page 2.36.0 ; à essayer sur un Pi avec une version
  cassée exprès ; relecture du 2026-12-24) : après `install.sh`, le Pi vérifie que le
  moteur tourne, que le flux commun avance et que la page répond ; sinon il revient seul à la version précédente.
  Les mises à jour se font depuis l'appli ou par ZeroTier, sans SSH pour réparer à la main.
Critère : 7 jours sans défaut, 10 coupures de courant sans perte de réglage ni carte abîmée.

## 19. Contrôles automatiques (non-régression)

- **GitHub Actions** à chaque poussée :
  - compilation du moteur et des flux en armhf et arm64 (compilateur croisé), avec avertissements bloquants ;
  - `test_dsp` et `test_bus` ;
  - Python : compilation de tous les fichiers, et un démarrage de la page web sur une fausse arborescence ;
  - `shellcheck` sur `install.sh` et les scripts ;
  - `release.json` identique au manifeste régénéré ; `plugin.json` valides ;
  - appli Android : compilation debug ;
- **tests de l'API** de la page : chaque route GET et POST, l'en-tête `X-AudioPiTx`, le mot de passe, le contrôle de
  l'en-tête Host, les erreurs ;
- liste de contrôle avant chaque release : installation neuve, mise à jour depuis la précédente, retour en arrière,
  essai d'écoute sur chaque flux.
Critère : une modification qui casse la compilation, un test ou l'API est vue avant d'être publiée.

**Fait le 2026-12-24**, vert sur GitHub du premier coup (moteur : environ 2 min par cible sous QEMU ; page web et
Python : 18 s ; appli : 2 min) :
- `tools/verifier.sh` : toutes les étapes (`c`, `python`, `api`, `plugins`, `shell`, `release`), les mêmes sur GitHub
  et sur un Pi ; essayé sur le Pi 2 (armhf NEON, 253 s) et le Pi 3 (arm64, 147 s), tout est bon ;
- `.github/workflows/controles.yml` : Debian trixie ; moteur, flux VBAN, overlays et tests du traitement en armhf NEON,
  armhf sans NEON et arm64 (compilateur croisé, tests sous QEMU) ; page web, Python, plugins, shellcheck et
  release.json sans droits root ; `release.json` et tag bloquants sur un tag `v*`, simple avertissement sinon ;
- `tools/test_api.py` : chaque route GET et POST, `X-AudioPiTx`, mot de passe, Host (421), jeton des plugins, JSON
  abîmé, vumètres et écoute en continu, sur une fausse arborescence avec des leurres des commandes système (9 s sur
  un Pi 2). Il a trouvé un défaut : un jeton de plugin non ASCII faisait couper la connexion sans réponse
  (`hmac.compare_digest` sur du texte) ; corrigé, page 2.32.2 ;
- shellcheck : `cp -r` → `cp -R` dans install.sh, rien d'autre au niveau « warning » ;
- appli Companion : `.github/workflows/compilation.yml` (JDK 17, `assembleDebug`, APK gardé 7 jours) ;
- liste de contrôle avant chaque release : wiki, page Participer, « Publier une version ».

Plus tard : tests unitaires de l'appli (aucun pour l'instant).

## 20. Sécurité pour la production

- **mot de passe proposé à la première installation** (ou au premier affichage de la page), au lieu d'une page
  ouverte par défaut ; la page explique le risque si l'on refuse ;
- **intégrité des mises à jour** : somme de contrôle de l'archive publiée avec la release, vérifiée par le Pi avant
  `install.sh` (aujourd'hui, seule la connexion HTTPS à GitHub protège) ;
- revoir les dépendances (paquets Debian, modules Python des plugins : versions figées, failles connues) ;
- relire l'audit du 2026-12-21 avec ce qui a été ajouté depuis (mises à jour, Bluetooth, seconde entrée, WLED) ;
- page « Sécurité » du wiki : ce qui est exposé sur le réseau local, port par port.

Constats de la relecture du 2026-12-24, à traiter dans ce chantier :
- **mot de passe lisible par tous sur le Pi** : réglé comme le dit le wiki (`systemctl edit`, variable
  `AUDIOPITX_WEB_PASSWORD`), il est dans un fichier lisible par tous et `systemctl show` le montre à tout
  utilisateur, plugins compris. À garder sous forme d'empreinte, dans un fichier lisible par root seul, réglé depuis
  la page ; l'ancien réglage est repris puis retiré à la mise à jour ;
- **mises à jour signées** plutôt qu'une simple somme : archive et signature jointes à la release, signées hors de
  GitHub (une somme publiée au même endroit que l'archive ne protège pas d'un compte GitHub piraté), vérifiées par le
  Pi avec la clé publique fournie dans le dépôt ; une release sans signature, ou plus ancienne que la version
  installée, est refusée ;
- **services en root sans protection** (page web, moteur, Wi-Fi) : options de systemd qui ne gênent pas leur
  travail ; DLNA et Sendspin (déjà sans droits) : mêmes protections que VBAN ;
- **bac à sable des plugins** : `/home` caché, appels système limités (`@system-service`), familles de sockets
  selon le matériel déclaré, processeur borné (un plugin qui s'emballe ne ralentit ni la page ni les flux) ;
- petits défauts : requête POST plus grosse que la limite lue en partie, la suite prise pour une autre requête
  (répondre 413 et fermer) ; `install.sh` compile dans des chemins fixes de `/tmp` (dossier de `mktemp -d`).
Critère : aucune action possible sans mot de passe quand l'utilisateur en a mis un, et mises à jour vérifiées.

Fait (2026-12-24, page 2.33.0, publié en 0.9.5) :
- **mot de passe** (`web/audiopitx_auth.py`) : fenêtre au premier affichage (*Protéger*, *Laisser la page ouverte*,
  *Plus tard*) avec le risque expliqué, zone « Mot de passe de la page » dans Système (choisir, changer, retirer) ;
  empreinte PBKDF2-SHA256 (100 000 tours : 0,33 s sur un Pi 3, une fois par session grâce à un cache) dans
  `/etc/default/audiopitx-web-auth` (600) ; 429 après 5 échecs par minute et par adresse ; ancienne variable reprise
  par la page et par `install.sh` (`--migrate-dropins`, seule la variable est retirée de la ligne) ;
- **mises à jour signées** : clé ed25519 `~/.keystores/audiopitx-release` (sans phrase de passe, comme la clé de
  l'APK ; empreinte `SHA256:hrzybS7e…XnXAo`), clé publique `web/release-signers`, `tools/signer_release.sh vX.Y.Z
  --envoyer` ; le Pi télécharge l'archive et sa signature jointes à la release et les vérifie (`ssh-keygen -Y
  verify`, clé de la version installée) avant `install.sh` ; refus aussi d'une autre version ou d'une plus ancienne ;
  la page n'offre plus l'installation d'une release sans signature ;
- **services en root** (page, moteur, Wi-Fi) et DLNA / Sendspin : protections systemd ; exposition selon
  `systemd-analyze security` sur le Pi 3 : moteur 5,9, page 6,6, Wi-Fi 6,6, DLNA 4,8 ;
- **plugins** : `/home` caché, `SystemCallFilter=@system-service` (EPERM), familles de sockets selon le matériel,
  `CPUQuota=80%` ; services régénérés au démarrage de la page, tous les plugins du Pi 3 repartis sans erreur ;
- **fuite trouvée en route** : `install.sh` affichait le mot de passe du point d'accès, et la mise à jour d'un clic le
  gardait dans des fichiers lisibles par tous (`install.log`, `update-job.json`) : affiché seulement dans un
  terminal, fichiers de la mise à jour en 600 ;
- petits défauts : POST trop gros → 413 et connexion fermée ; compilation dans un dossier de `mktemp -d` ;
- **dépendances** : `pip-audit` sur les versions figées : Sendspin sans faille connue ; Discord : PyNaCl 1.5.0
  (PYSEC-2026-1448 / -3002, fonction de libsodium non utilisée par la voix), 1.6.2 impossible tant que discord.py
  exige < 1.6 : risque accepté, noté dans `requirements.txt` ; paquets Debian : ceux du système (`apt upgrade`) ;
- tests : `tools/test_api.py` (mot de passe repris, choisi, changé, retiré, 429, 413, reprise du service) et
  `tools/test_signature.py` (archive signée, modifiée, autre clé, sans signature, autre version, plus ancienne),
  dans `verifier.sh` et sur GitHub ; tout bon sur le Pi 3, avec `verifier.sh` complet ;
- wiki : Sécurité (mot de passe, signature, ports un par un, services protégés), Installation et mise à jour
  (vérifier une archive à la main), Plugins (bac à sable), Participer (signer la release), Fonctionnement interne.
- **relecture du moteur** (2.7.4) : filet contre les valeurs non finies (un NaN dans un filtre ou un effet donnait
  un claquement à pleine échelle puis un son cassé jusqu'au redémarrage) : silence à sa place, traitements remis à
  zéro avec les mêmes réglages, compteur `blown` dans les niveaux et dans la pastille Santé ; 4 essais dans
  `test_dsp.c` ;
- **relecture des plugins** : SDK 1.4.1, la limite des essais de mot de passe compte par visiteur sur les pages des
  plugins (avant : tous par 127.0.0.1, un visiteur qui se trompait bloquait tout le monde), 429 transmis tel quel ;
  pages Analyse 1.2.1, Infrarouge 1.0.1, MIDI 1.6.1, Enregistreur 1.3.1 : connexion muette fermée au bout de 30 s,
  JSON trop imbriqué → 400 ; Enregistreur : nouveau fichier avant 4 Go (limite du WAV et du FAT32 ; 720 min en WAV
  96 kHz · 24 bits faisaient 25 Go et l'en-tête plantait) ; WLED 1.0.2 : réponse inattendue d'un module notée au
  lieu d'arrêter la vérification des modules.
- essais : `verifier.sh` complet sur les deux Pi (228 essais du moteur), copie de travail installée sur le Pi 3 et le
  Pi 2, réglages identiques avant et après ; Pi 2 : moteur protégé avec la PCM1802 (horloge SCKI par `/dev/mem`)
  sans défaut, exposition `systemd-analyze` 9,6 → 5,9.
- publié le 2026-12-24 : release v0.9.5, première signée (archive et signature jointes), appli Companion 0.9.5
  (build 18 : texte d'aide du mot de passe) ; le Pi 3 et le Pi 2 l'ont installée d'un clic, signature vérifiée (59 s
  et 87 s), réglages et plugins identiques ; anciennes releases et tags supprimés (AudioPiTx v0.9.4, Companion v0.9.2
  à v0.9.4). Remplacée le même jour par la v0.9.6 (releases et tags v0.9.5 supprimés dans les deux dépôts).

## 21. Essais par d'autres utilisateurs

C'est le critère annoncé de la 1.0.
- trouver quelques testeurs (forums Raspberry Pi, Volumio, Music Assistant, audio DIY), avec des Pi, des cartes et
  des lecteurs différents ;
- modèle d'issue « Retour d'essai » déjà prêt ; ajouter dans la page un bouton qui copie d'un clic le résumé (modèle de
  Pi, système, carte, versions, santé des flux) ;
- tenir une page « Problèmes connus » et corriger ce qui bloque ;
- statistiques anonymes (chantier 15) si elles sont faites d'ici là.
Critère : au moins 5 installations extérieures sur au moins 3 modèles de Pi, sans problème bloquant ouvert.

## 22. Publication de la 1.0

- émetteur Bluetooth (11) fini (mention « expérimental » retirée le 2026-12-28, à la demande de l'utilisateur, plugin 0.3.4) ;
- **figer les interfaces** : API HTTP de la page (utilisée par l'appli) et SDK des plugins 1.x, avec la règle de
  compatibilité (ce qui peut changer dans une 1.x, ce qui demande une 2.0) ;
- **branches** : tout se fait sur `main` (branche `dev` supprimée le 2026-12-24) ; la release part de `main` ;
- **historique des versions** (CHANGELOG ou notes par release) à partir de la 1.0 ;
- passage 0.9.x → 1.0 par la mise à jour de la page, essayé sur les deux Pi ;
- relecture du wiki et du README (l'anglais du README à jour) ; captures d'écran actuelles ;
- appli Companion 1.0 en même temps (versionName = numéro de la release), signée avec la même clé ;
- annonce : notes de version, endroits où les testeurs ont été trouvés.
Critère : release v1.0.0 publiée depuis `main`, installable neuve et par mise à jour depuis la dernière 0.9.x.

## 23. Plugin délai analogique

Demandé par l'utilisateur (2026-12-23) : un délai de studio façon analogique, avec un mélange réglable entre le son
direct et les répétitions (et non un retard d'alignement).

Fait (moteur 2.6.0, page 2.31.0, plugin « Délai analogique » 1.0.0) :
- deux caractères : **bande** (pleurage lent, scintillement, dérive aléatoire, saturation douce asymétrique, passe-bas
  12 dB) et **BBD** (puce à 4 096 étages : passe-bas 24 dB d'autant plus bas que le temps est long, chorus en
  triangle, voie droite décalée d'un quart de tour) ;
- réglages : mélange (0 % son direct seul, 50 % les deux à −3 dB, 100 % répétitions seules, loi à puissance
  constante), temps 10 ms à 2 s (glissé sans saut, comme une bande), répétitions 0 à 110 % (au-delà de 100 %,
  auto-oscillation tenue par la saturation), tonalité, coupe-bas, saturation, modulation ;
- console : carte avec répétitions dans le temps, bande / BBD, tap tempo, préréglages 1-2-3 + Rec, bypass (les
  répétitions s'éteignent d'elles-mêmes, voyant TRAÎNE) ; BitPerfect gardé en bypass ;
- tests du moteur (`DLY_ONLY=1 ./test_dsp`) : retard à l'échantillon, mélange, répétitions, filtres, modulation,
  bornes, auto-oscillation bornée, réglages tournés au hasard ; charge 6,7 % (bande) et 7,0 % (BBD) d'un cœur du
  Pi 3 à 96 kHz, calcul seul.

Fait ensuite (2026-12-24) :
- en service sur le Pi 3 (moteur 2.7.0, page 2.32.0) : réglé en direct par l'utilisateur (BBD 20 ms, répétitions
  110 %), charge réelle du moteur 14,0 % d'un cœur avec le délai en marche ;
- surface MIDI 1.6.0 : groupe Délai analogique (7 boutons rotatifs, bypass, BBD, tap tempo, préréglages, Rec) ;
- appli Companion (build 16) : carte Délai analogique (bande / BBD, tap tempo, répétitions dans le temps, alertes ;
  tonalité, coupe-bas, saturation et modulation dans « Couleur des répétitions ») ;
- page du wiki « Délai analogique ».

Charge sur le Pi 2 (2026-12-24, 96 kHz, musique, moteur en service) : transparent 10,2 % d'un cœur, délai bande
23,6 %, BBD 24,4 % (moteur 2.7.0). Moteur 2.7.1 : boucle du délai en simple précision, lecture des quatre
échantillons à la suite, rampes pas à pas : calcul seul 13,2 → 10,5 % (bande), 13,9 → 11,0 % (BBD) sur le Pi 2,
5,7 / 6,1 % sur le Pi 3.

Critère : délai réglé pendant la lecture sans clic ni saut, bypass au bit près, charge mesurée sur Pi 2 et Pi 3.

## 24. Chaîne audio de « Flux & réglages » : détails sur plusieurs lignes

Demandé par l'utilisateur (2026-12-24) : dans la chaîne audio en haut de l'onglet « Flux & réglages », les détails
du nœud Égaliseur (paramétrique, 10 bandes, filtre, délai, effets, gain d'entrée) tiennent sur une seule ligne :
avec plusieurs plugins, la carte de la chaîne prend un ascenseur horizontal.
- un traitement par ligne, retour à la ligne plutôt qu'ascenseur, à toutes les largeurs d'écran (téléphone,
  tablette 1024 px, PC).

Critère : aucun ascenseur dans la carte de la chaîne, tous les plugins de traitement en marche.

Fait (page 2.32.0) : nœud « Traitements », une ligne par traitement ; vérifié sur le Pi 3 à 1280, 1024, 768 et
412 px de large (largeur du contenu = largeur de la carte), sans erreur JavaScript. La barre des onglets, qui défile
sur un téléphone, n'affiche plus d'ascenseur non plus.

## 25. Remise à zéro, par défaut, à plat : un même bouton sur toutes les cartes

Demandé par l'utilisateur (2026-12-24) : les cartes des plugins ont chacune leur bouton texte (« Remise à zéro »
pour le paramétrique, « À plat » pour le 10 bandes, « Par défaut » pour les effets, rien pour le filtre et le délai).
- une même icône, à la même place dans l'en-tête de chaque carte, avec l'explication au survol ;
- ce qu'elle remet est dit au survol (bandes à 0 dB, réglages par défaut…) ; jamais le bypass ni les préréglages ;
- même chose dans l'appli Companion.

Fait (page 2.32.0, Companion build 16) : icône ↺ dans l'en-tête des cartes paramétrique, 10 bandes, filtre, sirène,
délai, écho ; deux appuis (le premier arme le bouton 3 s, en jaune) ; ce qu'elle remet est dit au survol (et à
TalkBack dans l'appli). Essayé sur l'émulateur avec le Pi 3 (un appui : rien ; deux : réglages remis).

## 26. Interrupteur Wi-Fi sur sa carte de l'onglet Système

Demandé par l'utilisateur (2026-12-24) : couper ou rallumer le Wi-Fi depuis la carte Wi-Fi de l'onglet Système.
- refus de couper le Wi-Fi quand c'est la seule connexion du Pi (sinon la page devient injoignable), ou
  confirmation explicite avec retour automatique ;
- le point d'accès de secours ne doit pas se lancer parce que le Wi-Fi est coupé volontairement ;
- état gardé après un redémarrage.

Fait (page 2.32.0) : interrupteur dans l'en-tête de la zone Wi-Fi ; Ethernet branché : coupé pour de bon
(`WIFI_ENABLED=0` dans `/etc/default/audiopitx-wifi`) après confirmation ; Wi-Fi seule connexion : refus, sauf pour
1 à 60 min (`/run/audiopitx/wifi-off-until`, retour automatique) ; le service de surveillance pilote seul la radio et
n'ouvre pas le point d'accès quand le Wi-Fi est coupé exprès. Essais sur le Pi 3 (qui a maintenant aussi l'Ethernet,
192.168.1.32) : coupure d'une minute, retour et reconnexion à 70 s ; coupure pour de bon puis rallumage : réseau en
5 s. Refus « Wi-Fi seule connexion » vérifié par un test unitaire (pas de Pi sans Ethernet sous la main).

Défaut vu par l'utilisateur (2026-12-30) : Wi-Fi réglé sur Arrêt puis plus d'Ethernet, le Pi restait injoignable, sans
point d'accès. Corrigé (page 2.51.3) : sans Ethernet depuis 3 min, le service rallume le Wi-Fi en secours sans toucher
au réglage ; réseaux connus d'abord, point d'accès de secours 45 s après si aucun ne répond ; au retour de l'Ethernet
(adresse obtenue), point d'accès fermé et Wi-Fi recoupé. La coupure pour un temps n'est pas concernée (elle finit
seule). La page dit que le Wi-Fi est rallumé en secours. Essai sur le Pi 3 : Wi-Fi sur Arrêt, `nmcli device disconnect
eth0` à 05:07:14, Wi-Fi rallumé à 05:10:32 et réseau connu rejoint, Ethernet rendu, Wi-Fi recoupé à 05:11:15.
Pas essayé sur le Pi : l'ouverture du point d'accès dans ce cas (un réseau connu était à portée) ; tests unitaires seuls.

## 27. Plugin sirène dub

Demandé par l'utilisateur (2026-12-24) : une sirène dub complète et ergonomique, jouable en direct.
- générateur dans le moteur audio, mélangé au son avant le délai et l'écho (la sirène part dans les répétitions,
  comme sur une table de mixage dub) ;
- oscillateur (sinus, triangle, carré, dent de scie), hauteur, modulation (LFO à plusieurs formes, vitesse,
  profondeur), glissé de hauteur, enveloppe, niveau ; déclenchement momentané (tant qu'on appuie) ou maintenu ;
- préréglages de sirènes classiques ; pilotage par la surface MIDI (pads) ;
- jamais de son sans geste de l'utilisateur ; niveau borné, fondu à l'arrêt (aucun clic).

Fait (moteur 2.7.0, page 2.32.0, plugin « Sirène dub » 1.0.0, MIDI 1.6.0, Companion build 16) : oscillateur à bande
limitée (PolyBLEP), modulation à 5 formes, glissé au relâchement, attaque, relâchement (−60 dB au temps réglé),
tonalité, niveau −60 à −3 dBFS ; pad tenu (renouvelé chaque seconde, relâchée par le Pi 2,5 s après le dernier
renouvellement) ou maintenu (10 min au plus) ; `GET/POST /api/siren` ; préréglages Sirène classique, Alerte, Laser.
Tests du moteur OK (muette au bit près, crête, hauteur, extinction, glissé, modulation, borne). Essais sur le Pi 3 par
le flux d'écoute (aucun lecteur actif) : son 0,1 s après l'appui, relâchée seule page fermée ; pad de l'appli tenu 4 s
(renouvellements vus sur le Pi), Maintenir, arrêt depuis ailleurs suivi par l'appli ; action du plugin. Charge
+1,9 % d'un cœur du Pi 3 quand elle sonne. Pi 2 (2026-12-24, moteur 2.7.2) : +4,7 % quand elle sonne, +0,6 %
plugin en marche et sirène muette.

## 28. Filtre résonant double, avec un kill par filtre

Demandé par l'utilisateur (2026-12-24) : le filtre résonant devient deux filtres résonants complets, chacun avec
son kill, intuitifs et ergonomiques.
- deux filtres en série, chacun avec type, pente, fréquence, résonance, gain, bypass et kill (coupe la bande que
  le filtre laisse passer : façon isolateur de DJ, sans clic) ;
- une courbe commune où l'on glisse l'un ou l'autre point ; préréglages des deux filtres ensemble ;
- réglages du filtre actuel repris à la mise à jour (filtre 1) ; MIDI et appli Companion suivent.

Fait (moteur 2.7.0, page 2.32.0, plugin « Filtre résonant » 2.0.0, MIDI 1.6.0, Companion build 16) : deux filtres en
série, kill = filtre complémentaire (passe-bas ↔ passe-haut Butterworth, passe-bande → réjecteur de même Q), préchauffé
6 ms puis fondu de 12 ms ; appui bref = enclenché, appui long = momentané (page et appli) ; courbe commune, points
glissés ; préréglages des deux filtres (Sourdine, Téléphone, Fenêtre DJ), anciens préréglages repris pour le filtre 1.
Tests du moteur OK (kills sans clic, kill en bypass au bit près, série, bornes). En vrai sur le Pi 3 (sinus 1 kHz) :
passe-bas 250 Hz −24,1 dB, avec kill 0,0 dB ; passe-bande avec kill −84,5 dB. Charge Pi 3 : +2,4 % les deux en 24 dB ;
pendant un kill tenu, seul le complément est calculé (+0,7 %). Pi 2 (2026-12-24, musique) : 17,0 % d'un cœur les deux
en 24 dB, 16,9 % les deux kills tenus, contre 10,2 % transparent.

## 29. Interfaces épurées pour le direct

Demandé par l'utilisateur (2026-12-24), règle pour toutes les cartes : en direct, ne montrer que ce qui sert à
jouer. Les explications vont au survol ou dans le wiki, pas dans la carte ; une valeur n'est affichée qu'une fois ;
pas de texte d'état qui répète ce que montrent les voyants.

Appliqué (page 2.32.0, Companion build 16) : filtre (seule l'alerte de gain > 6 dB), délai et écho (tempo et
alertes seulement), chaîne « Traitements » ; dans l'appli, réglages secondaires de la sirène et du délai repliés
(« Son, modulation et enveloppe », « Couleur des répétitions »), lignes d'explication retirées des cartes 10 bandes et
écho. À garder pour toute nouvelle carte.

## 30. Non-régression, suite

Relecture du 2026-12-24 : ce que les contrôles automatiques (chantier 19) ne voient pas encore.
- **la page dans un navigateur sans écran** (Chromium), sur la fausse arborescence de `tools/test_api.py` : chaque
  onglet ouvert, chaque carte de plugin affichée, aucune erreur JavaScript ; `index.html` fait 4 000 lignes et n'est
  essayé qu'à la main (relais local + CDP) ;
- **liens du wiki** : pages et ancres (une ancre cassée trouvée le 2026-12-24 : Égaliseur → Fonctionnement interne) ;
- **contrat de l'API avec l'appli Companion** : l'appli lit sans erreur les réponses de la fausse arborescence
  (`/api/status`, `/api/eq`, `/api/console`…) ; prépare le gel de l'API du chantier 22.
Critère : une page cassée, un lien mort ou un champ de l'API renommé est vu avant d'être publié.

**Fait le 2026-12-24** (vert sur GitHub, étapes `page`, `liens`, `contrat` de `tools/verifier.sh`) :
- `tools/test_page.py` : la page sur la fausse arborescence de `test_api.py`, tous les plugins fournis installés et en
  marche, moteur et flux avec un lecteur connecté (`tools/page/statuts.json` et `services.json` : relevés du Pi 3,
  adresses et noms remplacés ; Snapcast, Sendspin et VBAN d'après leur code ; mise à jour proposée) ; Chromium sans
  écran piloté par DevTools (WebSocket écrit à la main, sans module) ; ordinateur et téléphone : chaque onglet et ses
  cartes dépliées, cartes de la console affichées et repliables, une carte par plugin, fenêtre du mot de passe,
  aucune erreur JavaScript ni texte « undefined », « NaN », « [object Object] » ou mal décodé ; une capture par
  onglet, gardée 7 jours sur GitHub (artefact « captures-page ») ; aussi lançable sur une page déjà en marche
  (`--url`, essai fait ici avec Edge) ;
- `tools/test_liens.py` : 424 liens (wiki, page, README, sources) : pages et ancres du wiki selon la règle de GitHub,
  fichiers du dépôt visés ; sans réseau ; il retrouve l'ancre cassée Égaliseur → Fonctionnement interne ;
- `tools/test_contrat.py` : les 169 champs que l'appli lit (`optString`…, `obj`, `str`…) cherchés dans les réponses de
  la page : 166 trouvés, 3 expliqués dans `tools/page/contrat_appli.json` (réglages du téléphone, signal Wi-Fi) ;
  toute autre absence échoue ;
- GitHub : Chromium dans le conteneur, wiki et appli clonés à côté du dépôt ; plus de branche `dev` dans les
  déclencheurs.

## 31. Relecture complète et audit de sécurité

**Fait le 2026-12-25** (page 2.35.0, SDK 1.5.0, plugin Bluetooth 0.3.2 ; publié dans la 0.9.8 rafraîchie) :
- relecture de tout le code : réglages et états abîmés, demandes simultanées, serveurs des flux et des plugins bornés ;
- **sécurité** : un environnement Python livré dans l'archive d'un plugin était exécuté en root ; un paquet Debian
  écrit « nom- » était désinstallé ; un lien sur une clé USB ext4 faisait changer les droits d'un dossier du système ;
  un plugin pouvait deviner le mot de passe sans limite d'essais ; fichiers secrets lisibles un instant à leur
  écriture ; plugin accepté en `http://` depuis internet ; redirections DLNA vers une autre machine ;
- **Émetteur Bluetooth** : plusieurs appareils mémorisés, choisis dans le réglage « Appareil » ; appairage provisoire
  signalé et remplacé par un vrai (vérifié avec une enceinte B&W Zeppelin : reconnectée sans nouvel appairage) ;
- nouveaux contrôles, dans `tools/verifier.sh` et sur GitHub : `test_securite`, `test_services`, `test_fuzz`,
  `test_donnees`, `test_html`, `test_robustesse`, étape `strict`.

**Deuxième relecture, 2026-12-26** (page 2.36.0, DLNA 1.3.3, Sendspin 1.2.2, MIDI 1.6.5, Analyse audio 1.2.3 ;
publiée dans la 0.9.1) :
- clé USB : montée par la page depuis son service protégé, elle restait invisible des plugins ; montage confié à
  systemd (`systemd-run`), relevés jamais deux à la fois. Vérifié sur le Pi 3
  (voir plus bas) ;
- mise à jour ratée en route : la version qui marchait est réinstallée toute seule ;
- `config.txt` : un bloc du plugin infrarouge sans repère de fin faisait effacer tout le reste du fichier ;
- DLNA : arrêt demandé dans la seconde avant une relance, la lecture repartait ; sans réseau au démarrage du Pi, aucun
  lecteur n'était plus trouvé ; adresse du Pi changée : annonce et recherche refaites ;
- MIDI : curseur et bouton S d'un nanoKONTROL2 (ou deux potentiomètres d'un Launch Control XL) bougés ensemble pris
  pour une seule commande de 14 bits ;
- page web : état abîmé d'un service ou d'un plugin (NaN, imbrication) qui rendait la page illisible ; flux figé jamais
  signalé dans *Santé* ; corps de requête par morceaux pris pour une autre requête ; réglages et sirène bloqués après
  une coupure du Wi-Fi ; page cachée : vumètres coupés (charge du Pi) ;
- Sendspin : un refus de l'appairage arrêtait la publication de l'état.

**Essais de la 0.9.1 sur le Pi 3, 2026-12-26** (détail dans le wiki, *Essais de robustesse*) :
- services gelés un à un : les 7 relancés par le chien de garde, en 26 s (moteur) à 186 s (Wi-Fi) ;
- trois mises à jour cassées exprès (compilation, page qui plante, moteur muet) : version d'avant remise en place à chaque
  fois, réglages et services identiques ; vraie release installée depuis la page, signature et contrôle passés, en 78 s ;
- clé USB virtuelle (USB/IP), en FAT32, exFAT et ext4 : montage, enregistrement, éjection, clé arrachée. Trouvé et corrigé
  (page 2.37.1, publiée dans la 0.9.2) : page redémarrée clé branchée, puis clé éjectée, « Monter de nouveau » échouait au
  premier appui. Reste à essayer : une clé physique.
- vu par les contrôles de GitHub, corrigé (page 2.37.2, publiée en 0.9.3) : sur un Pi très lent, une version saine pouvait
  être annulée après 150 s, « un service redémarre sans cesse », sans qu'aucun n'ait redémarré.
- vu de même, corrigé (page 2.37.3, publiée en 0.9.3) : deux demandes d'appairage Sendspin, ou deux vérifications des
  mises à jour, arrivées au même instant : l'une recevait une erreur 500 (réglages non concernés, déjà protégés).

**Troisième relecture, 2026-12-28** (page 2.39.1, DLNA 1.3.4, Sendspin 1.2.3, AirPlay 1.0.1 ; publiée en 0.9.3, sans Pi) :
- retour à une version d'avant AirPlay : service inconnu de cette version pris pour une panne, retour annulé tout seul ;
- DLNA et AirPlay tués net (mémoire, plantage) : la lecture reprend, même des heures après son début ;
- Sendspin : fichier des appairages abîmé par une coupure de courant, la passerelle ne démarrait plus jamais ; il est
  maintenant mis de côté, et l'appairage est à refaire ;
- nouveaux contrôles : `test_install` (fichiers copiés, services systemd) et `test_machine` (installation, mise à jour, pannes et
  retour en arrière sur une machine jetable de GitHub, avec un vrai systemd). Ils ne remplacent pas l'essai sur un Pi : ni
  carte ADC, ni vrai Wi-Fi, ni vrai appareil AirPlay.

**Quatrième relecture, 2026-12-28** (page 2.44.3, SDK 1.7.1, DLNA 1.3.6, Télécommande infrarouge 1.1.1 ; publiée en 0.9.3,
installée sur le Pi 3) :
- mot de passe posé, changé ou retiré : les pages des plugins le suivent aussitôt ; l'ancienne réponse y valait encore 30 s ;
- paquet Python hostile d'un plugin : il pouvait laisser un programme détaché, qui touchait ensuite aux fichiers rendus à
  root. pip tourne dans un service passager de systemd, arrêté en entier à la fin, qui n'écrit que dans ses deux dossiers ;
- DLNA : abonnement fait pour bloquer le service, rafale de lecteurs qui passait la limite, fin d'un message trop long prise
  pour une nouvelle requête ;
- deux réglages du Wi-Fi envoyés au même instant : l'un pouvait effacer l'autre ; code infrarouge avec un nombre infini :
  erreur du plugin au lieu d'un refus clair ;
- `test_securite` rejoue ces attaques ; `test_machine` le lance aussi, avec un vrai systemd.
- essayée sur le Pi 3 le même jour : réglages gardés, 11 plugins mis à jour, paquets de Discord installés pour de bon dans le
  service passager, mot de passe suivi aussitôt, six lecteurs DLNA codés sur douze servis sans perte de son, services tués
  puis relancés. Trouvé et corrigé : dossier d'archive avec un « $ » dans son nom, paquets non installés (page 2.44.3) ; état
  « appairé, non connecté » du Bluetooth resté en français (plugin 0.3.3).

**Alertes de l'analyse de code de GitHub, 2026-12-28** (page 2.45.1, moteur 2.11.1, DLNA 1.3.7, AirPlay 1.0.3, Enregistreur 1.5.1,
WLED 1.0.3 ; publiée en 0.9.3) : 41 alertes ouvertes, relues une par une ; CodeQL relancé sur le PC n'en trouve plus qu'une.
- DLNA : XML qui déclare des entités refusé (mémoire remplie en quelques lignes) ; retours à la ligne retirés des en-têtes ;
- ports UDP ouverts pour une seule adresse au lieu de toutes : DLNA et WLED sur celle de leur groupe, AirPlay sur celle du Pi que
  l'appareil connaît ;
- plugins et enregistrements : le nom demandé est repris de la liste des dossiers ou fichiers présents, jamais mis tel quel dans
  un chemin ; programmes lancés : nom toujours écrit dans le code ;
- état du Wi-Fi lu dans un terminal : plus de mot de passe ; sirène : l'état retenu est celui du fichier lu ;
- **gardées** : MD5 du mot de passe AirPlay (imposé par AirPlay 1, seul moyen d'ouvrir ces appareils) ; clé Ed25519 des
  releases (l'alerte demande une signature résistante aux ordinateurs quantiques, que l'OpenSSH de Debian 13 ne connaît pas ;
  OpenSSL 3.5 la connaît : seconde signature possible plus tard, absente de Debian 12).

## 32. Page web en français, anglais ou allemand

**Fait le 2026-12-26** (page 2.37.0, publiée dans la 0.9.1) :
- liste **Français / English / Deutsch** dans l'en-tête ; à la première visite, langue du navigateur ; choix retenu par le
  navigateur (cookie `apx_lang`) ;
- le français reste la langue du code : `web/lang/lang.js` traduit ce qui s'affiche, avec `web/lang/en.json` et `de.json`
  (1 884 textes : page, cartes des plugins, messages du serveur et des flux). Rien n'est envoyé en plus à une page en français ;
- contrôles : `tools/langues.py` (texte sans traduction, traduction périmée), `test_page` (page entière en anglais et en
  allemand, sans texte français ni débordement), `test_api` (choix de la langue) ;
- au passage, page trop large sur téléphone dans *Flux & réglages* (long avertissement de Snapcast) corrigée.

**Pages propres des plugins, fait le 2026-12-28** (page 2.40.0, SDK 1.7.0, MIDI 1.7.1, Télécommande infrarouge 1.1.0,
Analyse audio 1.3.0, Enregistreur 1.5.0 ; publié en 0.9.3) :
- `ap.web_lang` : la page d'un plugin suit la langue choisie dans la page web ; dictionnaires dans `plugins/ID/lang` ;
- `tools/langues.py` les contrôle aussi ; `tools/test_pages_plugins.py` ouvre chaque page dans un navigateur, dans les trois
  langues et plusieurs situations, et cherche les mots restés en français.

Reste à faire : noms des préréglages rangés par l'utilisateur laissés tels quels ; traductions à faire relire par des
personnes de langue anglaise et allemande.

## 33. Prise en charge du protocole AirPlay

Envoyer l'entrée ligne vers les enceintes, amplis et TV compatibles AirPlay de la maison, comme le flux DLNA le fait pour
ses lecteurs : appareils trouvés tout seuls sur le réseau, lecture, arrêt et volume depuis la page.

**Fait le 2026-12-27** (AirPlay 1.0.0, page 2.39.0 ; publié en 0.9.3) :
- **flux intégré** comme DLNA et Snapcast (`airplay/audiopitx_airplay.py`, service `audiopitx-airplay`, sans droits), arrêté
  par défaut ; bibliothèque standard de Python seulement, plus ffmpeg, déjà installé pour DLNA ;
- **AirPlay 1 (RAOP)** : 44,1 kHz / 16 bits sans perte. Les programmes libres comparés (pyatv, libraop, OwnTone) demandaient
  des dépendances ou une compilation pour le même résultat ;
- **un ou plusieurs appareils ensemble** : mêmes paquets, même horloge, retard réglable de 0,5 à 4 s (2 s par défaut), volume,
  mot de passe, renvoi des paquets perdus ;
- **reprise après une coupure** ; un appareil arrêté chez lui, ou pris par une autre source, n'est pas relancé ;
- pastille, *Statut*, *Santé*, sauvegarde, rapport anonyme, page en trois langues, page du wiki ;
- **essais** (`tools/test_airplay.py`) : son comparé au bit près, joué 2 s après la capture à 5 ms près, deux appareils à moins
  de 2 ms l'un de l'autre, pertes, coupures, réponses abîmées ; à chaque envoi sur GitHub, un vrai récepteur (shairport-sync)
  reçoit le flux et rend le son au bit près, avec et sans mot de passe.

**Reste à faire** :
- essai sur au moins un vrai appareil AirPlay (ampli, enceinte, AirPort Express) ;
- charge sur un Pi 2 et un Pi 3, retard mesuré à la sortie d'une enceinte ;
- zone AirPlay dans l'appli Android Companion, qui ne pilote pas encore ce flux ;
- **AirPlay 2** pour les HomePod et les Apple TV récentes (appairage et chiffrement) : seulement avec un tel appareil sur le
  banc, car aucun récepteur libre n'accepte la même variante du protocole.

## 34. Boîte noire, enregistrements protégés, entretien du code

**Fait le 2026-12-27** (page 2.38.0, SDK 1.6.0, Enregistreur 1.4.0 ; publié en 0.9.3) :
- **derniers événements du Pi** dans *Statut*, gardés après un redémarrage : démarrages, coupures de courant, services relancés
  et raison, alimentation trop faible, surchauffe, versions installées (`web/audiopitx_events.py`, `tools/test_events.py`) ;
- **enregistrements** écrits pour de bon toutes les 5 s ; `tools/test_coupure.py` copie un disque virtuel en plein
  enregistrement (FAT32, exFAT, ext4) et relit ce qui y était vraiment, sur les machines de GitHub ;
- **six plugins d'effets** : préréglages et boucle en commun dans le SDK (`ap.Presets`, `ap.effect`) ; anciens et nouveaux
  comparés sur 108 suites d'actions et de pannes, résultats identiques ;
- **page web** découpée en morceaux (`web/page`), rassemblés par `install.sh` : page identique à l'octet près au moment du
  découpage ;
- **GitHub** : actions à jour ; un lien du wiki d'aujourd'hui ne fait plus échouer le contrôle d'une release passée ;
- **images** du README et du wiki refaites par `tools/captures.py` (valeurs d'exemple).

Reste à faire : essai sur un vrai Pi (coupure de courant réelle, clé arrachée, charge du relevé) ; images des pages des plugins
Analyse audio, MIDI et Télécommande, à refaire sur un vrai Pi.

## 35. Platine vinyle : correction RIAA

**Supprimé le 2026-12-29** à la demande de l'utilisateur (voir « Hors chantiers »). Ce qui suit décrit ce qui existait.

**Fait le 2026-12-28** (plugin « Platine vinyle » 1.0.0, moteur 2.9.0, page 2.41.0 ; publié en 0.9.3) :
- correction de la norme calculée par le moteur, juste après le gain d'entrée : moins de 0,02 dB d'écart dès 88,2 kHz ; gain de
  0 à 60 dB, filtre subsonique de 10 à 40 Hz, composante continue de la carte toujours retirée ; au bit près en bypass ;
- carte dans la console (courbe, gain, filtre, trois préréglages), en trois langues, page du wiki.

Écarté : découpage automatique des enregistrements en morceaux.

**Reste à faire** : essai avec une vraie platine (cellule MM en direct sur la WM8782 et la PCM1802, puis préampli sans
correction) : niveau, bruit, ronflement ; charge sur un Pi 2.

## 36. Qualité du son : relecture de toute la chaîne

**Fait le 2026-12-28** (moteur 2.10.0, VBAN 1.1.0, Snapcast 1.2.0, DLNA 1.3.5, Discord 1.1.0, page 2.42.0 ; publié en 0.9.3) :
- **égaliseurs** : filtres ajustés sur leur courbe analogique jusqu'à 20 kHz (`design_eq`). Écart au pire, tous réglages permis :
  0,03 dB au lieu de 1,4 dB à 96 kHz, 0,5 dB au lieu de 8 dB à 44,1 kHz ; +6 puis −6 dB s'annulent exactement ;
- **sorties en 16 bits** (VBAN, écoute de l'appli, plugins, DLNA sans ffmpeg) : tramage au lieu d'une troncature. Sinus à
  −80 dBFS : harmoniques sous −137 dBFS au lieu de −108, plus de composante continue ; bruit repoussé vers les ultrasons ;
- **Discord** : ffmpeg et soxr au lieu du module audioop, qui perdait 4,5 dB à 15 kHz et repliait les ultrasons dans l'audible ;
- **Snapcast** : la trame gagnée ou perdue pour suivre l'horloge est étalée sur 2,5 ms (défaut 24 à 36 dB plus bas) ;
- **écoute dans le navigateur** : contexte audio à la fréquence du flux, échantillons joués tels quels ; avant, un son de
  30 kHz ressortait à 18 kHz ; MP3 de DLNA : plus d'arrondi à 16 bits avant le codeur ;
- essais : `EQ_ONLY=1 test_dsp`, `tools/test_sorties.py`, écoute dans `tools/test_page.py`.

Sans changement, vérifié : bypass au bit près, sorties en 24 bits, calcul du moteur (double précision, arrondi à 24 bits, 45 dB
sous le bruit des cartes ADC).

**Reste à faire** : charge et écoute sur un vrai Pi ; courbe de l'égaliseur de l'appli Companion, qui dessine encore l'ancienne
formule (écart d'affichage seulement, dans l'aigu).

## 37. Plugins rangés par catégorie

**Fait le 2026-12-28** (page 2.43.0 ; publié en 0.9.3) :
- champ `category` de `plugin.json`, une seule par plugin : `tone` (correction et égalisation), `effects` (effets pour le
  direct), `capture` (enregistrement et mesure), `stream` (diffusion du son), `control` (pilotage et domotique), `network`
  (réseau et accès à distance), sinon `other` (autres plugins) ; liste et ordre dans `web/audiopitx_plugins.py` ;
- onglet Plugins : plugins installés et catalogue sous le titre de leur catégorie, en trois langues ;
- plugin installé avant ce champ : catégorie du catalogue, sans réinstallation ; champ absent ou inconnu : « Autres plugins » ;
- `verifier.sh plugins` refuse un plugin fourni sans catégorie connue ;
- **illustration** de chaque plugin (`image.svg` à côté de `plugin.json`, facultative), sur sa carte et dans le catalogue ; servie par
  `/api/plugins/image`, sans script possible.

## 38. Limiteur de sortie

**Fait le 2026-12-28** (moteur 2.11.0, page 2.44.0 ; publié en 0.9.3) :
- dernier traitement du moteur, après le gain général, **éteint par défaut** (`LIM_ON`) : ni calcul ni retard, son au bit près ;
- allumé : aucune crête au-dessus de −1 dBFS (garanti par le calcul), au lieu d'un son coupé net à 0 dBFS. Le son est retardé de
  1,3 ms, le gain descend avant la crête, est tenu 25 ms, puis remonte en 150 ms ; le même gain sur les deux voies ;
- sons purs de 40 Hz à 6 kHz poussés 9 dB trop fort : harmoniques sous −140 dB, contre −8 dB quand le son est coupé ;
- rien à retenir : le son est seulement retardé, sinon identique ; allumé ou éteint en cours de lecture : fondu de 20 ms ;
- carte Niveaux : interrupteur et réduction en cours, en trois langues ; essai : `LIM_ONLY=1 test_dsp` ;
- appli Companion : interrupteur dans la carte Gains, réduction en cours aussi dans les vumètres de l'onglet Direct ; ligne
  absente avec un Pi plus ancien. Essayée sur l'émulateur avec un faux Pi.

**Essayé le 2026-12-29 sur le Pi 3** (PCM1802, disque de test) : gain +9 dB sur des sinus à −6 dBFS, sortie à −1,00 dBFS et
distorsion de la carte seule (−91 à −96 dB) ; +6 dB sur la musique : crête à −1,0 dBFS, 2 dB de réduction au plus ; aucun
débordement ; charge du moteur + 0,7 point (8,0 → 8,7 %).

**Reste à faire** : écoute ; publier l'appli avec la prochaine version.

## 39. Égaliseur automatique

**Fait le 2026-12-28** (plugin Égaliseur automatique 1.0.0, `plugins/autoeq` ; publié en 0.9.3) :
- « Régler maintenant » : écoute 20 s de son (silences exclus), mesure l'énergie de chaque octave, compare à une courbe visée
  (neutre, chaleureuse, soirée, voix, disque de référence mémorisé) et règle une fois l'égaliseur 10 bandes ;
- le plugin entend le son après les traitements : l'effet des deux égaliseurs est retiré de la mesure. Recommencer donne le même
  réglage, et l'égaliseur paramétrique garde son effet ;
- correction limitée (±6 dB) et dosée (75 %), niveau perçu conservé, crêtes du son écouté tenues sous −1 dBFS ; une bande sans
  son n'est pas remontée ;
- mesure refusée si le filtre, le délai, l'écho, la sirène ou un kill faussent le son ; arrêtée si un réglage change ;
- courbe neutre : moyenne des disques du commerce (Pestana, Ma et Reiss, AES 135, 2013), lue sur les figures de l'article ;
- essai : `tools/test_autoeq.py`, plugin en boucle fermée avec un faux moteur (écart à la courbe visée sous 0,5 dB).

**Essayé le 2026-12-29 sur le Pi 3** avec la musique du disque de test (courbe neutre) : correction réelle de −6,4 à +5,6 dB par
octave, écart moyen à la courbe de 6,3 à 2,9 dB (calcul indépendant), pas de saturation ; 7 % d'un cœur pendant l'écoute. Un curseur
peut descendre sous −6 dB (−8,9 pour le 16 kHz) pour compenser ses voisins : voulu, expliqué dans le wiki.

**Reste à faire** : charge sur un Pi 2 ; courbes visées à juger à l'oreille.
Ensuite, si le résultat plaît : mode « suivi » (sans user la carte SD), puis choix de la courbe selon le type de son.

## 40. Mixage : départs et retours d'effets

**Fait le 2026-12-29** (plugin Mixage 1.0.0, `plugins/mixer`, moteur 2.12.0, page 2.46.0 ; pas encore publié) :
- carte **Mixage** dans la console : deux voies (entrée son, sirène), chacune avec fader, coupure, vumètre et un départ vers le
  filtre résonant, le délai, l'écho et la réverbération ; un retour par effet, avec fader, coupure, vumètre et mise en service ;
- trois préréglages, comme les autres effets (faders, départs, retours, coupures) ;
- routage dans les réglages du plugin : départs avant ou après le fader, filtre en départ et retour ou en série sur une voie,
  retour d'un effet dans un suivant (jamais en arrière : pas de boucle) ;
- moteur : une matrice de gains, dont la chaîne en série est un cas particulier : on passe de l'une à l'autre sans clic. Sans
  mixage, le son est identique au bit près à celui du moteur 2.11.2 (60 suites de réglages au hasard) ;
- l'égaliseur automatique (1.0.1) tient compte des départs : mesure possible si l'entrée ne part dans aucun effet en service ;
- à part, même page : dans l'en-tête, plus de pastille pour un flux désactivé (activé mais en défaut : toujours affichée) ;
- essais : `MIX_ONLY=1 ./test_dsp` (45), carte essayée au clavier et à la souris par `tools/test_page.py`.

**Essayé sur le Pi 3** le 2026-12-29 (installé par-dessus la 0.9.5, réglages intacts) : 236 essais du moteur réussis sur place ;
filtre double, délai, écho et réverbération allumés : moteur à 24,0 % d'un cœur en série, 26,2 % par le mixage, aucune coupure.

**Reste à faire** : à juger à l'oreille ; charge sur un Pi 2. Surface MIDI et appli : faits (voir « Hors chantiers »).

## 41. Sons 8 bits dans le plugin Sirène dub

**Fait le 2026-12-29** (plugin Sirène dub 1.1.0, moteur 2.13.0, page 2.47.0 ; pas publié) :
- générateur dans la voie de la sirène du moteur, donc envoyé lui aussi dans le délai et l'écho : impulsion 12,5, 25 et 50 %,
  triangle en marches, deux bruits, volume en 15 pas ; hauteur, glissé, motif (huit suites de notes) et sa vitesse, durée, tenue ;
- huit sons mémorisés, un appui par son : Pièce, Saut, Laser, Explosion, Bonus, Victoire, Alarme, Perdu, dans l'esprit des consoles
  8 bits (aucun n'est repris d'un jeu). Rec puis un son : remplacé par les réglages en cours ; « Sons 8 bits d'usine » dans la carte
  du plugin. Niveau commun à tous ;
- `POST /api/siren {"chip": 1 à 8}` joue un son mémorisé, `{"chip": 0}` celui des réglages en cours ; jouer n'écrit rien sur la
  carte SD ; une demande de plus d'une seconde est ignorée (pas de son au démarrage du moteur) ;
- aucun son en cours : rien de calculé, son au bit près. Essais : `CHP_ONLY=1 test_dsp`, `tools/test_api.py`.

**Essayé sur le Pi 3 le 2026-12-29**, réuni avec le mixage (chantier 40), pendant que de la musique passait : les huit sons sortent
au niveau prévu (à 1 % près), 10 à 20 ms après la demande ; moteur à 11,0 % d'un cœur au lieu de 9,8 % en les jouant à la suite,
aucune coupure.

**Documentation** : wiki en trois langues (page de la sirène, avec image) et README, écrits le 2026-12-29.

**Reste à faire** : jugement à l'oreille ; charge sur un Pi 2. Pads MIDI et appli : faits (voir « Hors chantiers »).

## 43. Plan d'amélioration DSP

**Ajouté le 2026-12-31. Fait et fusionné dans `main` le même jour** (4554cff, contrôles GitHub réussis), installé sur le Pi 3 (192.168.1.45 ; version
d'avant dans `~/avant-limiteur`) ; pas encore publié en version. Concerne le moteur (`engine/audiopitx_engine.c`), donc ce dépôt.

**Validation mathématique indépendante** (par un calcul qui ne reprend pas le code du moteur) :
- [x] balayage fréquentiel très fin des biquads ;
- [x] vérification des pôles et des zéros ;
- [x] vérification de la stabilité des cascades ;
- [x] tests de valeurs extrêmes et de changements rapides.

Faite le 2026-12-31 : `engine/test_filtres.c`, lancé par `verifier.sh c` (armhf, arm64) et `strict` à chaque envoi sur
GitHub ; `FIN=1` : grilles plus serrées. Les filtres du moteur y sont vus comme des boîtes noires et comparés aux filtres analogiques, écrits par leurs pôles :
- **égaliseurs** : 0,03 dB d'écart au plus dès 88,2 kHz, mais 0,58 dB en 44,1 kHz (plateau aigu, Q 2, vers 11 kHz) et non 0,5 comme annoncé ;
  pôles et zéros toujours dans le cercle, inverses exacts ; **filtre résonant** : exact, module et phase ;
- **cascade** des 14 bandes et des 2 filtres : égale au produit des filtres à 0,01 dB et 0,1 degré près ; réglages aux bornes : toujours fini,
  silence numérique retrouvé en moins de 4 s ; arrondis à −217 dBFS ;
- **défaut trouvé et corrigé** : un égaliseur dont les réglages changeaient d'un coup (préréglage, contrôleur MIDI) claquait : la mémoire des
  filtres datait des anciens coefficients. Elle est refaite à partir du son. Son de 100 Hz à −20 dBFS, ce qui sort au-dessus de 4 kHz : 10 bandes de
  −12 à +12 dB, −7,7 → −44 dBFS ; une bande, −60 → −94. Préréglage « loudness » : plus grand saut 16 fois plus haut que la normale → 1,7 ;
- `design_eq` peut retomber sur le filtre d'origine (kill de l'aigu vers 13 kHz, Q 2, 96 kHz) : stable et sans conséquence.

**Amélioration du limiteur** (chantier 38 ; faite le 2026-12-31, moteur 2.18.0, page 2.56.0 ; mesurée sur le Pi 3 le même jour) :
- [x] détection True Peak : 8x en 44,1 et 48 kHz, 4x en 88,2 et 96, 2x en 176,4 et 192 (toujours vers 384 kHz) ;
- [x] mesure du facteur de crête : carte Niveaux, entrée et sortie, sur 3 secondes (« crête/RMS ») ;
- [x] tests de signaux complexes : `LIM_ONLY=1 test_dsp`, crête vraie mesurée à part du moteur (16x) ;
- [x] mesure de la distorsion en conditions réelles : disque de test enregistré sur le Pi 3.

Mesures (calcul sur PC, son poussé 6 dB trop fort, 44,1 à 192 kHz) : crête vraie au pire à −0,95 dBTP, contre +2,0 dBTP avant (sinus à
fs/4) et +0,1 (musique écrêtée, 48 kHz). Retard : 1,4 à 1,8 ms au lieu de 1,3 à 1,4. Aucune distorsion ajoutée : intermodulation 60 Hz + 7 kHz sous −150 dB ;
accords et multitons au niveau de l'ancien limiteur (−34 à −45 dB à plus de 25 Hz des raies, dus aux mouvements du gain). Un relâchement de
300 ms au lieu de 150 y gagnerait 1 à 3 dB, mais laisserait le son plus bas après chaque crête : à juger à l'oreille, pas changé.

**Mesures sur le Pi 3 B** (2026-12-31, 96 kHz, périodes de 256, PCM1802) :
- charge du limiteur seul, en % d'un cœur (temps de calcul de chaque période) : 2,4 % éteint, 3,1 % son faible, 6,4 % son poussé de 12 dB ; période la plus
  chargée 5,4, 8,0 et 11,0 %. En 48 kHz : 1,2, 1,6 et 5,1 %. Avec synthé, TB-303 et TR-808 à 300 bpm : moteur 38,7 % éteint, 39,7 % allumé,
  45 % au plus, aucune coupure ;
- distorsion : un tour du disque de test (860 s, aucun paquet perdu), repassé dans le moteur avec 0, 6 et 12 dB de gain. Crête vraie −0,92 dBTP au pire, contre
  +0,22 pour l'ancien limiteur. THD des sons purs inchangée. THD+N à +12 dB, prise / ancien / nouveau : 8 kHz, −71 / −40 / −66 dB ; 16 kHz,
  −70 / −28 / −53. Multiton de 31 raies : −20 dB comme l'ancien (−26 écrêté) : le gain y bouge sans cesse, à revoir avec le relâchement.

**Reste à faire** :
- [ ] écouter le limiteur sur le Pi 3 (il est éteint : carte Niveaux) ;
- [x] Pi 2 : pas de crête vraie (décision de l'utilisateur, 2026-12-31, pour AudioPiTx et AudioPiRx). Le moteur 2.18.1 reconnaît le modèle au démarrage
  et ne mesure que les échantillons, comme l'ancien limiteur : plafond de −1 dBFS, la page 2.56.1 le dit. Vérifié par calcul, pas sur un vrai Pi 2 ;
- [ ] à étudier : relâchement plus lent (300 ms au lieu de 150), pour les accords et le multiton ; à juger à l'oreille. Prévenir AudioPiRx s'il change ;
- [x] wiki, trois langues : précision des égaliseurs en 44,1 kHz (0,6 dB, pas 0,5) ; `test_filtres` dans les pages Participer et Fonctionnement interne (2026-12-31) ;
- [ ] publier une version avec le limiteur, la TB-303, la TR-808 et la voie « Instruments » du Mixage.

**Validation de la phase** :
- [x] réponse de phase de chaque filtre ;
- [x] retard de groupe ;
- [x] comportement des filtres en cascade ;
- [x] vérification des transitions.

Faite le 2026-12-31 par calcul : parties 8 et 9 de `engine/test_filtres.c`, contre les filtres analogiques.
- **Égaliseurs** : la phase s'écarte de l'analogique en montant vers l'aigu. Sous 5 kHz, 13 degrés au pire en 44,1 kHz, 3 en 88,2 et 96, 1,4 en 192 ;
  à 20 kHz, 80 degrés en 44,1 kHz (plateau aigu, Q 2), 14 en 88,2, 6 en 192. C'est le prix de courbes de niveau justes ; la transformation bilinéaire
  courante fait 88 degrés en 44,1 kHz, mais moins que nous dès 88,2 kHz pour les cloches (6 contre 14). Retard de groupe à 30 µs près
  en 44,1 kHz, 2,2 µs dès 88,2 kHz ; il va jusqu'à 119 ms (cloche à 20 Hz, Q 5), comme sur un filtre analogique.
- **Filtre résonant** : phase exacte à la fréquence réglée, sans retour en arrière. **Voies** gauche et droite : même phase.
  **Chaîne** : retard de groupe égal à la somme de ceux des filtres (l'écart, 0,1 ms sur 37, vient de l'arrondi à 24 bits). **Limiteur** : retard pur, qu'il retienne ou non.
- **Transitions** : aucun saut de phase ni creux pour les égaliseurs et le filtre 12 dB. Deux creux brefs, laissés tels quels car ils viennent du fondu
  de 20 ms entre deux sons décalés : bypass du passe-bas 24 dB (à sa fréquence de coupure, −30 dB, 12 ms sous −3 dB) et mise en service du
  limiteur (−10 dB à 1 kHz, 13 ms).

**Défauts trouvés et corrigés en chemin** :
- limiteur, présent aussi dans la 0.9.6 (signalé par AudioPiRx) : après une crête, le gain restait bloqué à 0,998 (−0,017 dB) ; le son n'était plus au bit
  près et le calcul du gain ne s'arrêtait plus. Il revient à 1 en 2 s environ ; essai au bit près ajouté à `test_dsp` ;
- indicateur du plateau grave, faussé par l'arrondi en simple précision (calcul : jusqu'à 0,6 dB en 96 kHz, 3 dB en 192) : 0,13 dB jusqu'à 96 kHz ;
  en 192 kHz, il reste 1 dB vers 20 Hz. Le son n'était pas touché.
