# Phone Discovery

Moteur de constitution de fichiers de prospection téléphonique B2B.

## Démarrage

    cp .env.example .env
    docker compose up -d --build
    curl localhost:8000/health

## Job minimal

    curl -X POST localhost:8000/v1/searches -H "X-Api-Key: $SECRET_KEY" \
      -H 'Content-Type: application/json' \
      -d '{"naf_codes":["62.01Z"],"dept_codes":["75"],
           "include_sources":["annuaire_entreprises","insee_sirene"],"max_tasks":20}'

## Invariants à vérifier

- `pending_tasks` atteint 0 exactement une fois
- `status` vaut `done` ou `partial`
- `prospect_count` <= prospects distincts du job
- aucun `IntegrityError` dans les logs

## Sources réellement opérationnelles

Sans clé : `annuaire_entreprises`, `bodacc`, `decp`, `finess`, `overpass`, `brreg_no`.
Avec clé gratuite : `insee_sirene`, `opencorporates`, `companies_house`, `foursquare`,
`tomtom`, `bing_maps`.
Payant : `pappers`, `google_places`, `phone_lookup`.
Désactivées : `pagesjaunes` (Datadome), `phone_lookup` (validation seulement).

## Maintenance

- `tasks.maint.sweep` toutes les 5 min : resynchronise les jobs bloqués
- `tasks.maint.load_ranges` : import ARCEP, swap atomique
- `tasks.maint.import_dnc` : normalise avant insertion
- `tasks.maint.rescore` : recalcule via l'expression SQL issue des mêmes poids