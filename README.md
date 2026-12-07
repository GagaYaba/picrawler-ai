# picrawler-ai

Service d'IA de PeeWee, robot compagnon à domicile construit sur le SunFounder PiCrawler. Il tourne sur le PC, sur le même réseau que le robot, et implémente l'interface `AIPort` de [picrawler-backend](https://github.com/GagaYaba/picrawler-backend). Dépôt du projet : [picrawler-control](https://github.com/GagaYaba/picrawler-control).

## Rôle

- Reconnaissance vocale (Whisper, petite taille).
- Modèle de langage quantifié de 1 à 3 milliards de paramètres.
- Synthèse vocale (Piper).
- API de secours à coût plafonné, désactivée par défaut. Les valeurs de référence (fournisseur, plafond, seuil de blocage) sont dans `docs/decisions.md` de picrawler-control.

## Principes

- L'IA renvoie un texte et une émotion tirée d'une liste fermée. Elle ne commande jamais les servomoteurs.
- Aucune conservation de l'audio par défaut ; silence de 22 h à 7 h.
- Aucune clé d'API dans le dépôt ; les tests utilisent une IA simulée et n'appellent aucun service payant.
- Chaque chiffre de performance vient d'une mesure datée.

## Branches

Le développement se fait sur `develop`. Les branches de travail partent de `develop` et sont fusionnées par pull request.
