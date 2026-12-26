# rez_actif.py
"""Attribut marche `rez_actif` (GE) : établissements du registre des entreprises (SITG REG_ENTREPRISE_ETABLISSEMENT)
dont la branche contient un des mots-clés (commerces, restauration, services avec guichet, loisirs)."""
from __future__ import annotations

from lib import attributes_common as ac

# Gardé (filtered = 1) si BRANCHE, en minuscules, contient un de ces textes
MOTS_CLES = [
    # Commerce de détail (générique)
    "commerce de détail",  # capte toutes les branches "commerce de détail ..."
    "grands magasins",
    "hypermarchés",
    "grands supermarchés", "petits supermarchés",
    "grands commerces", "petits commerces",
    "autres commerces de détail en magasin spécialisé",
    "autres commerces de détail en magasin non spécialisé",
    # "autres commerces de détail hors magasin, éventaires ou marchés",
    "commerce de détail alimentaire sur éventaires et marchés",

    # Hotel-restauration
    "restaurants, cafés, snack-bar",  # ligne exacte dans ta liste
    "restaurants avec possibilité d'hébergement",
    "services des traiteurs",
    "autres services de restauration",
    "bars",
    "boulangeries – tea-rooms",
    "salons de dégustation",
    "hôtels, auberges et pensions avec restaurant",
    "hôtels, auberges et pensions sans restaurant",
    # "hébergement collectif",
    # "autres hébergements",

    # Services de proximité et bien-être
    "salons de coiffure",
    "instituts de beauté",
    "parfumeries",
    "autres activités visant au bien-être physique",
    "centres de gymnastique et de fitness",
    "studios photographiques",
    "blanchisserie",
    "nettoyage à sec",
    "réparation de chaussures",
    "réparation d'autres biens personnels et domestiques",
    "réparation d'articles d'horlogerie et de bijouterie",
    "réparation de meubles et d'équipements du foyer",

    # Banques et assurances avec guichet
    "banques cantonales",
    "banques commerciales",
    "banques raiffeisen",
    "grandes banques",
    "autres banques",
    "succursales de banques étrangères",
    # "banquiers privés",
    # "établissements spécialisés dans le prêt personnel",
    # "caisses maladie",
    # "caisses de compensation",
    # "assurances contre les accidents et les dommages",
    # "assurance vie",
    # "autres assurances (sans la sécurité sociale obligatoire)",

    # Agences en contact avec le public
    "agences immobilières",
    "activités des marchands de biens immobiliers",
    "promotion immobilière",
    "activités des agences de voyage",
    "voyagistes; tour operator",
    "agences de placement de main-d'oeuvre",
    "agences de travail temporaire",
    # je n’inclus plus : centres d'appels, portails internet, agences de recouvrement (souvent en étage / back-office)

    # Culture / loisirs à rez de chaussée
    "gestion de salles de spectacles",
    "salles de spectacles",  # si présent
    "projection de films cinématographiques; cinémas",
    "cinémas",
    "discothèques, dancings, night clubs",
    "discothèques", "night clubs",
    "organisation de jeux de hasard et d'argent",

    # Funéraire
    "services funéraires",
]


def prepare_walk(run, row, ctx):
    gdf = ac.read_source(run, row, ctx)
    branche = gdf["BRANCHE"].fillna("").str.lower()
    gdf["filtered"] = branche.apply(lambda b: any(mot in b for mot in MOTS_CLES)).astype(int)
    return gdf
