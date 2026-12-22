from typing import Type, Optional, List
from datetime import date

from pydantic import BaseModel, Field

from document_ia_schemas import BaseDocumentTypeSchema
from document_ia_schemas.base_document_type_schema import FuzzyDate
from document_ia_schemas.field_metrics import Metric


class VolModel(BaseModel):
    """Ligne de vol du carnet (1 ligne = 1 vol ou une série de vols regroupés).
    Les colonnes suivent le modèle de l'AMC1 FCL.050 ; les carnets plus anciens
    n'en ont qu'une partie.
    """

    date_vol: FuzzyDate = Field(
        default=None,
        description=(
            "Colonne 'Date' = date du vol. Si la ligne ne porte que le jour et le "
            "mois, prendre l'année dans l'en-tête de la page ('Année'). Si la "
            "date est illisible, `null`."
        ),
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    lieu_depart: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Départ / Departure - Lieu / Place' : code OACI ou nom du "
            "terrain, tel qu'écrit. Si le carnet n'a pas cette colonne, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    heure_depart: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Départ / Departure - Heure / Time', au format hh:mm (ex. "
            "'0603' ou '6h03' donne '06:03'). Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    lieu_arrivee: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Arrivée / Arrival - Lieu / Place' : code OACI ou nom du "
            "terrain, tel qu'écrit. Si le carnet n'a pas cette colonne, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    heure_arrivee: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Arrivée / Arrival - Heure / Time', au format hh:mm. Si "
            "absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    type_aeronef: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Aéronef - Constructeur, modèle, variante / Make, model, "
            "variant' (ou 'Type'), telle qu'écrite (ex. 'DR400', 'PA-34', "
            "'ASK13')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    immatriculation: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Immatriculation / Registration', telle qu'écrite (ex. 'F-ABCD')."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    type_exploitation: Optional[str] = Field(
        default=None,
        description=(
            "Colonne du temps de vol monopilote ou multipilote dans laquelle le "
            "vol est inscrit ou coché : 'SE' (monopilote monomoteur), 'ME' "
            "(monopilote multimoteur) ou 'MP' (multipilote). Si le carnet ne fait "
            "pas cette distinction, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    temps_vol: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Durée totale du vol / Total time of flight', au format "
            "hh:mm. Si le carnet n'a pas cette colonne, reprendre la durée "
            "inscrite pour ce vol dans la colonne de fonction."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    commandant_de_bord: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Nom du commandant de bord / Name of PIC', telle qu'écrite ; "
            "'SELF' quand le titulaire du carnet était lui-même commandant de "
            "bord. Si absente, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    atterrissages_jour: Optional[int] = Field(
        default=None,
        description=(
            "Colonne 'Atterrissages / Landings - Jour / Day'. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    atterrissages_nuit: Optional[int] = Field(
        default=None,
        description=(
            "Colonne 'Atterrissages / Landings - Nuit / Night'. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.COMPARE_NUMBER},
    )
    temps_nuit: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Temps en conditions opérationnelles - Nuit / Night', au "
            "format hh:mm. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    temps_ifr: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Temps en conditions opérationnelles - IFR' (ou 'Vols aux "
            "instruments'), au format hh:mm. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    temps_commandant_de_bord: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Temps comme pilote en fonction - Commandant de bord / "
            "Pilot-in-command', au format hh:mm. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    temps_copilote: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Temps comme pilote en fonction - Copilote / Co-pilot', au "
            "format hh:mm. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    temps_double_commande: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Temps comme pilote en fonction - Double commande / Dual', "
            "au format hh:mm. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    temps_instructeur: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Temps comme pilote en fonction - Instructeur / Instructor', "
            "au format hh:mm. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    nature_vol: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Nature du vol' des carnets qui en ont une, telle qu'écrite "
            "(ex. 'local', 'campagne', 'N - LFXX, LFYY'). Sinon `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    mode_lancement: Optional[str] = Field(
        default=None,
        description=(
            "Carnet de planeur : colonne 'Mode de lancement', telle qu'écrite "
            "(ex. '1T', '2R'). Sinon `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )
    remarques: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Remarques et appositions / Remarks and endorsements' (ou "
            "'Observations et visa') : texte écrit sur la ligne du vol, tel quel "
            "(nature de l'exercice, mention de test, qualité de l'instructeur). "
            "Ne pas décrire les signatures ni les tampons. Case vide : `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )


class SeanceSimulateurModel(BaseModel):
    """Ligne de la rubrique 'Séances sur entraîneurs synthétiques de vol / FSTD
    sessions' (1 ligne = 1 séance).
    """

    date_seance: FuzzyDate = Field(
        default=None,
        description="Colonne 'Date' de la séance de simulateur.",
        json_schema_extra={"metrics": Metric.STRING_DATE_EQUALITY},
    )
    type_simulateur: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Type', telle qu'écrite : type d'aéronef simulé et numéro de "
            "qualification du simulateur, ou catégorie d'entraîneur (ex. 'FNPT "
            "II', 'B747-400 (Q1234)')."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    duree: Optional[str] = Field(
        default=None,
        description=(
            "Colonne 'Durée de la session / Total time of session', au format hh:mm."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )


class CarnetDeVolModel(BaseModel):
    """Carnet de vol de pilote, ou extrait de quelques pages (FCL.050 du règlement
    (UE) 1178/2011). L'AMC1 FCL.050 en donne le contenu minimal et un modèle à 12
    colonnes sur double page.
    """

    # --- Titulaire (page de garde ou en-tête, rarement jointe) ---
    nom: Optional[str] = Field(
        default=None,
        description=(
            "Nom de famille du titulaire du carnet, s'il figure sur une page de "
            "garde ou en en-tête ('Holder's name'). Ne pas le déduire de la "
            "colonne du commandant de bord. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    prenom: Optional[str] = Field(
        default=None,
        description="Prénom(s) du titulaire du carnet. Si absent, `null`.",
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )
    numero_licence: Optional[str] = Field(
        default=None,
        description=(
            "Numéro de licence du titulaire ('Holder's licence number'), s'il "
            "figure sur une page de garde ou en en-tête. Si absent, `null`."
        ),
        json_schema_extra={"metrics": Metric.LEVENSHTEIN_DISTANCE},
    )

    # --- Lignes ---
    vols: List[VolModel] = Field(
        default_factory=list,
        description=(
            "Lignes de vol, dans l'ordre du carnet. Sur un carnet à double page, "
            "une ligne se lit d'un bord à l'autre : la page de droite prolonge la "
            "page de gauche, rang par rang. Ignorer les lignes vides, les lignes "
            "entièrement barrées et les lignes de totaux ou de report. Extraction "
            "au mieux : l'écriture est manuscrite ; si une page est illisible, "
            "liste vide."
        ),
        json_schema_extra={"metrics": Metric.SKIP},
    )
    seances_simulateur: List[SeanceSimulateurModel] = Field(
        default_factory=list,
        description=(
            "Séances de simulateur inscrites dans la rubrique 'Séances sur "
            "entraîneurs synthétiques de vol / FSTD sessions'. S'il n'y en a pas, "
            "liste vide."
        ),
        json_schema_extra={"metrics": Metric.SKIP},
    )

    # --- Totaux ---
    total_heures_vol: Optional[str] = Field(
        default=None,
        description=(
            "Cumul général des heures de vol inscrit en bas de la dernière page "
            "('Total temps / Total time', 'Total général des heures de vol'), au "
            "format hh:mm (ex. '106h27' donne '106:27'). Ne pas le calculer : si "
            "la ligne de total est vide, `null`."
        ),
        json_schema_extra={"metrics": Metric.EQUALITY},
    )


class CarnetDeVolExtractSchema(BaseDocumentTypeSchema[CarnetDeVolModel]):
    type: str = "dsac_carnet_de_vol"
    name: str = "Carnet de vol de pilote"
    description: list[str] = [
        "Carnet de vol d'un pilote (pilot logbook), ou plus souvent copie de "
        "quelques pages, jointe à un dossier pour justifier une expérience : vol "
        "de nuit, heures d'instruction, vols récents avant une prorogation",
        "Tableau manuscrit, une ligne par vol, le plus souvent sur une double "
        "page : à gauche la date, le départ et l'arrivée (lieu, heure), l'aéronef "
        "(modèle, immatriculation), le temps monopilote ou multipilote, la durée "
        "totale, le nom du commandant de bord et les atterrissages ; à droite les "
        "temps de nuit et IFR, les temps par fonction (commandant de bord, "
        "copilote, double commande, instructeur), les séances de simulateur et "
        "les remarques",
        "En-têtes en anglais ou bilingues, colonnes souvent numérotées de 1 à 12 "
        "('DEPARTURE', 'ARRIVAL', 'AIRCRAFT', 'SINGLE PILOT TIME', 'TOTAL TIME OF "
        "FLIGHT', 'NAME OF PIC', 'LANDINGS', 'PILOT FUNCTION TIME', 'REMARKS AND "
        "ENDORSEMENTS'). Les carnets plus anciens et les carnets de planeur ont "
        "moins de colonnes ('Fonction à bord', 'Nature du vol', 'Mode de "
        "lancement', 'Observations et visa')",
        "Les deux moitiés d'une double page peuvent arriver sur deux pages du "
        "fichier, dans le désordre ou pivotées. Les lieux sont en général des "
        "codes OACI à quatre lettres",
        "Les durées sont notées en heures et minutes, souvent dans deux petites "
        "cases ; certains carnets sont tenus en heures et centièmes d'heure (une "
        "case de droite supérieure à 59 le signale) : convertir alors en heures "
        "et minutes",
        "Le bas de page porte des lignes de totaux ('Total de la page', 'Total "
        "des pages précédentes', 'Total temps') et certains carnets commencent "
        "par une ligne de report : ce ne sont pas des vols",
        "À distinguer du carnet de route de l'aéronef et du relevé d'heures "
        "établi par un exploitant ou un aéroclub",
    ]
    examples: list[CarnetDeVolModel] = [
        CarnetDeVolModel(
            nom=None,
            prenom=None,
            numero_licence=None,
            vols=[
                VolModel(
                    date_vol=date(2026, 10, 8),
                    lieu_depart="LFBO",
                    heure_depart="18:05",
                    lieu_arrivee="LFBO",
                    heure_arrivee="19:10",
                    type_aeronef="DR400",
                    immatriculation="F-ABCD",
                    type_exploitation="SE",
                    temps_vol="01:05",
                    commandant_de_bord="DURAND",
                    atterrissages_jour=None,
                    atterrissages_nuit=5,
                    temps_nuit="01:05",
                    temps_ifr=None,
                    temps_commandant_de_bord=None,
                    temps_copilote=None,
                    temps_double_commande="01:05",
                    temps_instructeur=None,
                    nature_vol=None,
                    mode_lancement=None,
                    remarques="Vol de nuit - tours de piste - FI(A)",
                ),
                VolModel(
                    date_vol=date(2026, 10, 11),
                    lieu_depart="LFBO",
                    heure_depart="09:20",
                    lieu_arrivee="LFCL",
                    heure_arrivee="10:02",
                    type_aeronef="DR400",
                    immatriculation="F-ABCD",
                    type_exploitation="SE",
                    temps_vol="00:42",
                    commandant_de_bord="SELF",
                    atterrissages_jour=1,
                    atterrissages_nuit=None,
                    temps_nuit=None,
                    temps_ifr=None,
                    temps_commandant_de_bord="00:42",
                    temps_copilote=None,
                    temps_double_commande=None,
                    temps_instructeur=None,
                    nature_vol=None,
                    mode_lancement=None,
                    remarques=None,
                ),
            ],
            seances_simulateur=[
                SeanceSimulateurModel(
                    date_seance=date(2026, 10, 14),
                    type_simulateur="FNPT II",
                    duree="02:00",
                ),
            ],
            total_heures_vol=None,
        ),
        CarnetDeVolModel(
            nom=None,
            prenom=None,
            numero_licence=None,
            vols=[
                VolModel(
                    date_vol=date(2026, 7, 19),
                    lieu_depart=None,
                    heure_depart=None,
                    lieu_arrivee=None,
                    heure_arrivee=None,
                    type_aeronef="ASK13",
                    immatriculation="F-CABC",
                    type_exploitation=None,
                    temps_vol="00:45",
                    commandant_de_bord=None,
                    atterrissages_jour=None,
                    atterrissages_nuit=None,
                    temps_nuit=None,
                    temps_ifr=None,
                    temps_commandant_de_bord=None,
                    temps_copilote=None,
                    temps_double_commande="00:45",
                    temps_instructeur=None,
                    nature_vol="local",
                    mode_lancement="2T",
                    remarques="Exercices de décrochage",
                ),
                VolModel(
                    date_vol=date(2026, 7, 26),
                    lieu_depart=None,
                    heure_depart=None,
                    lieu_arrivee=None,
                    heure_arrivee=None,
                    type_aeronef="Pégase",
                    immatriculation="F-CDEF",
                    type_exploitation=None,
                    temps_vol="02:40",
                    commandant_de_bord=None,
                    atterrissages_jour=None,
                    atterrissages_nuit=None,
                    temps_nuit=None,
                    temps_ifr=None,
                    temps_commandant_de_bord="02:40",
                    temps_copilote=None,
                    temps_double_commande=None,
                    temps_instructeur=None,
                    nature_vol="campagne",
                    mode_lancement="1R",
                    remarques=None,
                ),
            ],
            seances_simulateur=[],
            total_heures_vol="106:27",
        ),
    ]
    document_model: Type[CarnetDeVolModel] = CarnetDeVolModel
