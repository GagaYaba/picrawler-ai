# picrawler-ai

Service d'IA de PeeWee, robot compagnon à domicile (SunFounder PiCrawler). Ce dépôt s'appelait `picrawler-infra` avant son renommage ; c'est un sous-module de [picrawler-control](https://github.com/GagaYaba/picrawler-control).

## État

Dépôt vide : aucun code n'est écrit à ce jour. Les choix de modèles (reconnaissance vocale, modèle de langage) dépendent de mesures `[À MESURER]`.

## Rôle prévu

Le service tourne sur le PC et implémente l'interface `AIPort` du [backend](https://github.com/GagaYaba/picrawler-backend) :

- reconnaissance vocale (Whisper, petite taille) ;
- modèle de langage quantifié de 1 à 3 milliards de paramètres ;
- synthèse vocale (Piper) ;
- API de secours à coût plafonné, désactivée par défaut. Les valeurs de référence (fournisseur, plafond, seuil de blocage) sont dans `docs/decisions.md` de picrawler-control.

## Principes

- L'IA renvoie un texte et une émotion tirée d'une liste fermée. Elle ne commande jamais les servomoteurs.
- Aucune conservation de l'audio par défaut ; silence de 22 h à 7 h.
- Aucune clé d'API dans le dépôt ; les tests utilisent une IA simulée et n'appellent aucun service payant.

## Branches

La branche par défaut affichée par GitHub est `main` ; le développement se fait sur `develop`. Les branches de travail partent de `develop` et sont fusionnées par pull request.
