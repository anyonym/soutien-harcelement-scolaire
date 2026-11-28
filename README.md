# Plateforme conversationnelle de soutien — harcèlement scolaire

Workflow conversationnel [Mistral Workflows](https://docs.mistral.ai/studio/workflows) qui
**pose un cadre sur une situation de harcèlement scolaire**, **oriente l'utilisateur dans sa
démarche**, puis **propose un email récapitulatif structuré** envoyé via le connecteur Gmail.

Conçu pour être publié comme assistant dans **Vibe** (interface de chat Mistral) : le workflow
étend `InteractiveWorkflow` et retourne un `ChatAssistantWorkflowOutput`.

## Parcours utilisateur

| Étape | Ce que fait la plateforme |
| --- | --- |
| 1. Cadrage | Rappel immédiat des numéros d'urgence (17/112, 3018, 3019, 119), puis récit libre de la situation. |
| 2. Analyse | Un LLM (Mistral) analyse le récit : formes de harcèlement, gravité, danger immédiat, points à clarifier. |
| 3. Compléments | Formulaire structuré (niveau scolaire, contexte, adulte informé, preuves) + questions de clarification. |
| 4. Plan d'action | Étapes immédiates, démarches dans l'établissement (référent harcèlement, protocole p-REES), recours extérieurs (3018/3019, 119, défenseur des droits, plainte), preuves à conserver. |
| 5. Email récapitulatif | Génération d'un email structuré (objet + corps HTML/texte), confirmation explicite de l'utilisateur, envoi via Gmail `send_email` au nom de l'utilisateur connecté (`on_behalf_of`). |

Toutes les interactions importantes (envoi d'email) passent par une **confirmation explicite**,
et le parcours se termine proprement en cas d'absence de réponse (timeout à 7 jours).

## Structure

```
apps/worker/src/worker/workflows/soutien_harcelement.py   # le workflow conversationnel
apps/worker/tests/test_soutien_harcelement.py             # tests d'orchestration (LLM et Gmail mockés)
deploy/docker/Dockerfile.worker                           # image du worker
```

## Prérequis

- `MISTRAL_API_KEY` dans le `.env` à la racine (https://console.mistral.ai/api-keys/new)
- Le connecteur **Gmail** configuré et connecté dans Mistral Studio (nom : `gmail`)

## En local

```bash
bash tools/uv.sh sync --all-packages
mistral apps dev --filter worker --json        # démarre le worker avec rechargement à chaud
```

Tests et vérifications :

```bash
bash tools/uv.sh run --all-packages pytest apps/worker/tests/
bash tools/uv.sh tool run ruff@0.14.10 check apps/worker/src apps/worker/tests
bash tools/uv.sh tool run semgrep@1.176.0 --config .agents/skills/capability-workflows/scripts/linting/rules --metrics=off apps/worker/src/worker/workflows
```

## Déploiement

```bash
git push                      # le commit doit être poussé avant le déploiement
mistral apps deploy           # déploiement géré nommé harcelement-scolaire-worker
```

Puis publier le workflow comme assistant dans Vibe depuis Mistral Studio. Chaque exécution
envoie l'email **depuis le compte Gmail de l'utilisateur qui lance le parcours** (credentials
résolus dynamiquement via `on_behalf_of=True`).

## Cadre éthique et limites

- L'outil **oriente** ; il ne remplace ni un professionnel (psychologue, médecin), ni une
  procédure officielle, ni le 17/119 en cas de danger.
- Aucune donnée du parcours n'est stockée par ce dépôt ; les conversations vivent dans
  l'exécution du workflow sur la plateforme Mistral.
- Les recommandations s'appuient sur le cadre français (loi du 2 mars 2022, programme pHARe,
  3018/3019) et restent des généralités à adapter à chaque situation.
