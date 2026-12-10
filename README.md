# picrawler-ai

Service d'IA de PiWee, robot compagnon à domicile construit sur le SunFounder PiCrawler. Il tourne sur le PC, sur le même réseau que le robot, et implémente l'interface `AIPort` de [picrawler-backend](https://github.com/GagaYaba/picrawler-backend). Dépôt du projet : [picrawler-control](https://github.com/GagaYaba/picrawler-control).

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

## Service local

Le service expose le pipeline (reconnaissance vocale, modèle, synthèse) en HTTP local, avec une réponse en flux NDJSON, une phrase par ligne.

```
cp .env.template .env      # AI_MODE n'a pas de valeur par défaut : fake ou off
pip install -e ".[dev]"
python -m picrawler_ai.server
```

- `AI_MODE=fake` : réponses scriptées, pour les essais seulement. Le statut l'indique (`"mode": "fake"`). `AI_MODE=off` : l'assistant est désactivé. `local` et `fallback` sont refusés tant qu'aucun adaptateur réel n'existe.
- `POST /v1/respond` : une demande à la fois (409 sinon). Corps : `text` ou `audio_pcm_base64` et `sample_rate_hz`, plus `deadline_s`.
- `POST /v1/cancel` : interrompt la réponse en cours. `GET /v1/status` : état du service.
- Chaque flux se termine par `end` (réponse complète) ou `error` (réponse échouée ou coupée, avec `truncated`). Un flux qui s'arrête sans l'un des deux est une réponse coupée : le client ne doit jamais la prendre pour une réponse finie. Le format est décrit dans `src/picrawler_ai/protocol.py`.
- Le service n'a pas d'authentification : il refuse de démarrer si `AI_HOST` n'est pas `127.0.0.1` (boucle locale, décision D-17). Le backend doit donc tourner sur la même machine que le service.
- Aucun audio ni texte de demande n'est écrit ni journalisé.

## Mesures

`tools/bench/bench.py` produit les fichiers CSV bruts des mesures sur le PC (mémoire, délais, taux d'erreur de mots, fiabilité de la ligne d'émotion, délai de bout en bout). Le protocole est dans l'en-tête du script. Il se lance à la main, jamais en CI.
