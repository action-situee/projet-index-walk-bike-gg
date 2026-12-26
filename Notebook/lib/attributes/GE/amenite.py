# amenite.py
"""Attribut marche `amenite` (GE) : établissements du registre des entreprises (SITG REG_ENTREPRISE_ETABLISSEMENT)
dont la branche contient un des mots-clés (santé, éducation, culture, sport, culte, services publics)."""
from __future__ import annotations

from lib import attributes_common as ac

# Gardé (filtered = 1) si BRANCHE, en minuscules, contient un de ces textes
MOTS_CLES = [
    # Santé et social
    "hôpital", "hôpitaux", "soins généraux",
    "hôpitaux spécialisés",
    "médecin", "médecins", "médecins généralistes",
    "dentair",  # dentaire, dentaires
    "laboratoires médicaux", "laboratoire médical",
    "paramédical", "paramédicales",
    "psychothérap", "psychologie",
    #"physiothérapie", "physio",
    #"infirmières", "soins à domicile",
    #"organisations pour la santé",
    #"institutions pour personnes handicapées",
    #"maisons pour personnes âgées",
    #"foyers pour enfants", "foyers pour enfants et adolescents",
    #"établissements pour les traitements psychosociaux",
    #"toxicomanes",
    #"action sociale",  # avec ou sans hébergement

    # Éducation
    "enseignement pré-primaire",
    "écoles primaires",
    "écoles obligatoires",
    "écoles de degré secondaire",
    "écoles de degré secondaire ii",
    "enseignement post-secondaire",
    "formation professionnelle de base",
    "formation professionnelle supérieure",
    "formation professionnelle",
    #"cours de langues",
    "enseignement culturel",
    "autres activités d'enseignements",
    "hautes écoles universitaires",
    "hautes écoles spécialisées",
    "hautes écoles pédagogiques",
    "écoles à programmes d'enseignement spécial",
    "cours de perfectionnement professionnel",

    # Culture, loisirs publics
    "gestion des bibliothèques", "bibliothèques", "archives",
    "gestion des musées",
    "gestion des sites et monuments historiques",
    "attractions touristiques similaires",
    "projection de films cinématographiques; cinémas",
    "cinémas",  # certaines lignes écrites différemment
    "orchestres, choeurs, musiciens",
    "troupes de théâtre et de ballet",
    "autres activités récréatives et de loisirs",
    "parcs d'attractions", "parcs à thèmes",
    "jardins botaniques", "jardins zoologiques", "réserves naturelles",

    # Sport
    # Virgule manquante après "natation" (reprise de l'ancien code) : les deux textes sont collés, donc
    # « Gestion d'installations sportives » n'est pas gardé. Ajouter la virgule pour le garder.
    "associations sportives", "piscine", "centre aquatique", "natation",
    "gestion d'installations sportives",
    "activités liées au sport",
    "enseignement de disciplines sportives",
    # (les centres de fitness peuvent être aussi rez actifs, on les met dans les deux)

    # Culte
    "paroisses et associations religieuses",
    "couvents et congrégations",

    # Services publics et sécurité
    #"administration publique générale",
    #"administration publique (tutelle)",
    #"poste dans le cadre d'une obligation de service universel",
    #"services du feu et de secours",
    #"activités d'ordre public et de sécurité",
    #"défense",
    "protection civile",
    "ambassades",
    "consulats",
    #"assurance-vieillesse et survivants",  # AVS, AI, AC
    #"assurance-invalidité",
    #"assurance-chômage",

    # Social élargi
    #"maisons d'éducation",
    #"foyers pour enfants et adolescents",
    #"appartements, maisons de vacances",  # si tu veux compter comme aménités touristiques
]


def prepare_walk(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    branche = gdf["BRANCHE"].fillna("").str.lower()
    gdf["filtered"] = branche.apply(lambda b: any(mot in b for mot in MOTS_CLES)).astype(int)
    return gdf
