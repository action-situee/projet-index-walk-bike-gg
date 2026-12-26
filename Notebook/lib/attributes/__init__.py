"""Un module par attribut de l'Excel (nom du fichier = colonne `attribute`), rangé par territoire :
  - GE/, GG/        : méthode propre à un territoire ;
  - common_GG_GE/   : méthode commune à GG et GE, liée à une donnée locale ;
  - common/         : méthode valable partout (OSM, réseau, n'importe quel fichier).
Ordre de recherche : `attribute_folders` de territories.py, pour le territoire de config.py (dossier
du territoire, puis dossiers communs). Un module qui n'a pas de méthode pour le réseau est passé.

Préparation (1_1, prepare_attributes.prepare_all) : le module définit
  - prepare(run, row, ctx)                  méthode commune aux deux réseaux, ou
  - prepare_walk(...) / prepare_bike(...)   une méthode par réseau ;
  - DEPENDS (facultatif)  : liste, ou dict par réseau, de ce qui doit être prêt avant :
        "segments" (1_0), "vitesse_edges" (step-1), "ouvrages_osm" (ponts et tunnels), ou un
        autre attribut ;
  - NO_SOURCE = True (facultatif) : calculé sans fichier de l'Excel.
La fonction rend la couche dans le format attendu par la méthode `how` de 2_2 (OPERATION_CRS,
colonne `filtered`). ctx (prepare_attributes.PrepContext) donne ctx.files (fichiers de la ligne,
dans l'ordre de file_name), ctx.segments, ctx.aoi et ctx.get(<dépendance>).

Attribut dérivé (how = derived, 2_2, apply_attributes.apply_all) : derive(features, ctx).

Les paramètres de la méthode sont en tête de chaque module. Un attribut de l'Excel sans module
arrête le calcul (pour lire une couche telle quelle : attributes_common.generic). Briques partagées : lib/attributes_common.py.
"""
