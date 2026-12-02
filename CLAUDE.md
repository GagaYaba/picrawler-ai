# picrawler-ai

Service d'IA de PeeWee sur le PC (GTX 1050 4 Go) : reconnaissance vocale (Whisper), modèle de langage quantifié, synthèse vocale (Piper) ; API de secours à coût plafonné. Implémente `AIPort` du backend.

Règles :
- Tests avec IA simulée en CI ; aucun appel réseau payant dans les tests.
- Le plafond de coût est appliqué par le code et testé.
- Aucune conservation audio par défaut ; aucune clé d'API dans le dépôt.
- Chaque chiffre de performance vient d'une mesure datée (`picrawler-control/docs/mesures/`).
- Branches depuis `develop`, commits Conventional Commits en anglais, aucune mention d'IA.
- Aucune ligne Co-Authored-By, Claude-Session, « Requested by » ni « Generated with Claude Code » dans les commits ni dans les descriptions de PR.
