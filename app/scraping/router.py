"""
router.py -- Sélectionne le scraper approprié selon le domaine de l'URL.
Turfoo.fr est la source primaire recommandée (structure HTML vérifiée en
conditions réelles le 29/07/2026, voir turfoo.py). Geny.com est une des 4
sources principales de collecte (avec Turfoo, CanalTurf, Zone-Turf) : son
ancien format (/partants-pmu/...) et son nouveau format Next.js
(/course/{id}/partants-pronostics) sont tous deux acceptés -- voir geny.py
pour la stratégie table HTML puis repli sur le payload RSC embarqué.

CORRECTIF 19/09/2026 (Golden) : le nouveau format Geny était auparavant
rejeté en dur ici en le présumant "rendu en JavaScript, non exploitable en
scraping HTTP classique" (évaluation du 29/07/2026). Vérification en
conditions réelles le 19/09/2026 (fetch direct d'une page /course/{id}/...) :
c'est faux -- la page est bien rendue côté serveur (Next.js SSR), le HTML
brut contient déjà toutes les données (partants, arrivée, cotes) sans
exécution JS. L'hypothèse de juillet n'avait jamais été retestée depuis.
Le rejet en dur est retiré : on laisse scrape_geny_race() tenter (table
HTML, puis repli RSC JSON) et échouer proprement avec un message clair si
aucune des deux stratégies ne trouve de partants -- au lieu d'un refus
systématique qui empêchait même l'essai. Les autres domaines passent par
un parseur générique best-effort.
"""
from __future__ import annotations
from urllib.parse import urlparse
from typing import List, Tuple
import logging

from bs4 import BeautifulSoup

from app.models import RaceContext, Cheval
from app.scraping.base import fetch_html, validate_chevaux
from app.scraping.turfoo import scrape_turfoo_race
from app.scraping.canalturf import scrape_canalturf_race
from app.scraping.zoneturf import scrape_zoneturf_race
from app.scraping.geny import scrape_geny_race, _find_partants_table, _parse_partants_table, \
    _extract_race_context, _parse_int, _parse_float, _parse_sexe_age
from app.scraping.hippodrome_normalize import hippodromes_match
from app.scraping.identity import (
    identite_incoherente, identite_depuis_urls, parse_label_rc, noms_concordent,
)

logger = logging.getLogger("vantage.scraping.router")

_JS_HEAVY_DOMAINS = {
    "turf.bzh", "www.turf.bzh", "pmu.fr", "www.pmu.fr",
    "letrot.com", "www.letrot.com",
}


def _generic_scrape(url: str) -> Tuple[RaceContext, List[Cheval], List[str]]:
    html = fetch_html(url)
    soup = BeautifulSoup(html, "lxml")
    race = _extract_race_context(soup, url)
    table = _find_partants_table(soup)
    if table is None:
        raise ValueError(
            f"Impossible d'extraire un tableau de partants exploitable depuis {url}. "
            "Ce domaine n'est pas encore couvert par un parseur dédié -- utilise de "
            "préférence une URL geny.com (voir README, section Sources)."
        )
    rows = _parse_partants_table(table)
    chevaux = []
    warnings = []
    for i, row in enumerate(rows, start=1):
        numero = _parse_int(row.get("numero")) or i
        sexe, age = _parse_sexe_age(row.get("sexe_age"))
        chevaux.append(Cheval(
            numero=numero, nom=row.get("nom", f"Cheval{numero}").strip(), age=age, sexe=sexe,
            driver_jockey=row.get("driver"), entraineur=row.get("entraineur"),
            musique=row.get("musique"), valeur_pmu=_parse_float(row.get("valeur")),
            cote_matin=_parse_float(row.get("cote_matin")) or _parse_float(row.get("cote_avant_course")),
            cote_avant_course=_parse_float(row.get("cote_avant_course")),
        ))
    if len(chevaux) < 3:
        raise ValueError(f"Seulement {len(chevaux)} partant(s) extrait(s) depuis {url}.")
    validate_chevaux(chevaux, url)
    return race, chevaux, warnings


def scrape_race(url: str) -> Tuple[RaceContext, List[Cheval], List[str]]:
    domain = urlparse(url).netloc.lower()

    if domain in _JS_HEAVY_DOMAINS:
        raise ValueError(
            f"{domain} charge son contenu en JavaScript : un scraping HTTP classique ne "
            "peut pas le récupérer de façon fiable (vérifié le 29/07/2026 -- voir README, "
            "section Sources). Utilise une URL turfoo.fr pour cette course."
        )

    if "turfoo.fr" in domain:
        return scrape_turfoo_race(url)

    if "canalturf.com" in domain:
        return scrape_canalturf_race(url)

    if domain in ("zone-turf.fr", "www.zone-turf.fr"):
        return scrape_zoneturf_race(url)
    if domain in ("zoneturf-fr.com", "www.zoneturf-fr.com", "zone-turf-fr.com", "www.zone-turf-fr.com"):
        raise ValueError(
            f"{domain} est un site clone/miroir de zone-turf.fr, PAS le site réel (vérifié le "
            "03/08/2026) -- rejeté explicitement pour éviter toute donnée non fiable. "
            "Utilise https://www.zone-turf.fr/ (avec tiret, sans 'fr' après turf)."
        )

    if "geny.com" in domain:
        # Ancien format (/partants-pmu/...) et nouveau format Next.js
        # (/course/{id}/partants-pronostics, éventuellement avec slug
        # canonique /course/{id}-AAAA-MM-JJ-hippo-prix/...) passent tous
        # les deux par scrape_geny_race, qui tente une table HTML puis un
        # repli sur le payload RSC JSON embarqué (voir geny.py). Si aucune
        # des deux stratégies ne trouve de partants, scrape_geny_race lève
        # une ValueError explicite -- pas de refus préventif ici.
        return scrape_geny_race(url)

    logger.info("Domaine %s sans parseur dédié -- tentative générique.", domain)
    return _generic_scrape(url)


def _score_richesse(race: RaceContext, chevaux: List[Cheval]) -> int:
    """Score de richesse d'une source (nombre de champs non-vides utiles).
    Sert à choisir la meilleure base quand plusieurs sources réussissent."""
    score = 0
    if race.penetrometre is not None:
        score += 3
    if race.allocation_eur is not None:
        score += 2
    if race.distance_m:
        score += 1
    champs_cheval = (
        "cote_matin", "cote_avant_course", "musique", "gains_totaux_eur",
        "valeur_pmu", "poids_actuel_kg", "deferre", "driver_jockey",
        "entraineur", "fiche_url", "delai_j", "victoires_carriere",
        "numero_autostart", "ferrure_type",
    )
    for c in chevaux:
        for ch in champs_cheval:
            v = getattr(c, ch, None)
            if v is not None and v != "" and v != []:
                score += 1
    return score


def _discipline_family(value) -> str:
    s = str(getattr(value, "value", value) or "").upper()
    if "TROT" in s or "ATTEL" in s or "MONTE" in s:
        return "TROT"
    if "PLAT" in s or "GALOP" in s:
        return "PLAT"
    if "HAIE" in s or "STEEP" in s or "OBST" in s:
        return "OBSTACLE"
    return s


def _identity_mismatch(race: RaceContext, expected_hippodrome: str | None) -> str | None:
    """Rejette une page explicite d'un autre hippodrome."""
    if not expected_hippodrome:
        return None
    actual = str(getattr(race, "hippodrome", "") or "").strip()
    if not actual or actual.upper() in {"INCONNU", "UNKNOWN"}:
        return None
    try:
        matches = hippodromes_match(expected_hippodrome, actual)
    except Exception:
        matches = expected_hippodrome.strip().lower() in actual.lower()
    if not matches:
        return f"hippodrome incohérent: attendu={expected_hippodrome!r}, trouvé={actual!r}"
    return None


def _discipline_exacte_pmu(attendu: dict, race: RaceContext):
    """Arbitre PMU d'une égalité de discipline entre sources (v1.29.40, restauré en v1.29.74.2).

    Interroge les métadonnées course de l'API PMU (gratuite) quand date + réunion + course
    sont connues ; renvoie une Discipline, ou None si l'arbitrage est impossible (jamais
    d'exception : un arbitre en échec ne doit pas bloquer la collecte)."""
    try:
        from app.models import Discipline
        from app.scraping.pmu_api import fetch_course_meta, extraire_reunion_course
        d = str(attendu.get("date") or getattr(race, "date_course", "") or "")[:10]
        r, c = attendu.get("reunion"), attendu.get("course")
        if (r is None or c is None) and d:
            rc = extraire_reunion_course(race)
            if rc:
                r, c = rc
        if not d or r is None or c is None:
            return None
        meta = fetch_course_meta(d, int(r), int(c)) or {}
        raw = str(meta.get("discipline") or meta.get("specialite") or "").upper()
        if "ATTEL" in raw:
            return Discipline.TROT_ATTELE
        if "MONT" in raw:
            return Discipline.TROT_MONTE
        if "STEEP" in raw or "CROSS" in raw:
            return Discipline.STEEPLE
        if "HAIE" in raw:
            return Discipline.HAIES
        if "PLAT" in raw:
            return Discipline.PLAT
    except Exception as e:      # noqa: BLE001 -- l'arbitre est un bonus, jamais bloquant
        logger.info("Arbitrage discipline PMU indisponible : %s", e)
    return None


def scrape_race_with_fallback(
    urls: List[str], expected_hippodrome: str | None = None,
    expected_identity: dict | None = None,
) -> Tuple[RaceContext, List[Cheval], List[str], str]:
    """Collecte multi-sources intégrale (4 sources principales).

    Principe (exigé 19/09/2026) :
      1. TOUTES les URLs fournies sont tentées (jamais d'arrêt au 1er succès).
      2. Parmi les sources qui réussissent, on choisit la plus riche comme base.
      3. On fusionne ensuite TOUTES les autres sources réussies dans la base
         (comble les champs manquants, n'écrase jamais une valeur déjà présente,
         sauf cote absurde).
      4. Rapport clair : sources réussies / échouées / champs comblés.

    Ensuite l'orchestrateur lance l'enrichissement obligatoire (sources
    secondaires : API PMU, fiches, Frequence-Turf, Equidia, Turf.bzh…)
    pour combler ce qui reste encore vide.
    """
    errors: List[str] = []
    warnings: List[str] = []
    succes: List[Tuple[str, RaceContext, List[Cheval], List[str], int]] = []

    urls_propres = [u.strip() for u in urls if u and u.strip()]
    if not urls_propres:
        raise ValueError("Aucune URL fournie pour la collecte.")

    # v1.29.74.1 : identité attendue (URLs + param) — requis pour secours PMU et garde-fous
    attendu = dict(identite_depuis_urls(urls_propres))
    for k, v in (expected_identity or {}).items():
        if v not in (None, ""):
            attendu[k] = v
    if expected_hippodrome:
        attendu["hippodrome"] = expected_hippodrome

    for url in urls_propres:
        try:
            race, chevaux, w = scrape_race(url)
            mismatch = identite_incoherente(race, attendu)
            if mismatch:
                raise ValueError(f"IDENTITE_SOURCE_REJETEE: {mismatch}")
            # Label R/C : l'identité attendue (découverte ou vote des URLs) fixe la réunion quand la
            # source n'expose que « C4 » (jamais de repli silencieux sur R1). Un label explicite
            # cohérent n'est jamais écrasé (une contradiction a déjà été rejetée ci-dessus).
            if attendu.get("reunion") is not None and attendu.get("course") is not None:
                _r_act, _c_act = parse_label_rc(getattr(race, "reunion_course_label", None))
                if _r_act is None and (_c_act is None or _c_act == int(attendu["course"])):
                    race.reunion_course_label = f"R{int(attendu['reunion'])}C{int(attendu['course'])}"
            richesse = _score_richesse(race, chevaux)
            succes.append((url, race, chevaux, w, richesse))
            logger.info("Source OK %s — %d chevaux, richesse=%d", url, len(chevaux), richesse)
        except Exception as e:
            logger.warning("Échec source %s : %s", url, e)
            errors.append(f"{url} -> {e}")
            warnings.append(f"Source échouée : {url} ({e})")

    if not succes:
        # v1.29.74 : secours gratuit API PMU (aucun HTML n'a fonctionné)
        try:
            from app.version import FUSION_FLAGS
            use_pmu = FUSION_FLAGS.get("pmu_collecte_secours", True)
        except Exception:
            use_pmu = True
        if use_pmu:
            try:
                from app.scraping.pmu_api import try_pmu_collecte_from_identity
                pmu = try_pmu_collecte_from_identity(attendu)
            except Exception as _e_pmu:
                logger.warning("PMU collecte secours indisponible: %s", _e_pmu)
                pmu = None
            if pmu is not None:
                race_p, che_p, w_p = pmu
                warnings.extend(w_p)
                warnings.append("COLLECTE_SECOURS_PMU_ACTIVEE")
                return race_p, che_p, warnings, race_p.url_source
        raise ValueError(
            "Aucune des sources fournies n'a pu être exploitée :\n"
            + "\n".join(f"- {e}" for e in errors)
        )

    # Une source peut parser une page mais annoncer une discipline erronée.
    # Quand au moins deux sources concordent, les outliers sont exclus avant
    # de choisir la base primaire et de fusionner les champs.
    from collections import Counter
    familles = Counter(_discipline_family(item[1].discipline) for item in succes)
    famille_majoritaire, nb_majoritaire = familles.most_common(1)[0]
    if len(succes) >= 2 and nb_majoritaire >= 2:
        incoherentes = [
            item for item in succes
            if _discipline_family(item[1].discipline) != famille_majoritaire
        ]
        for url_bad, race_bad, _, _, _ in incoherentes:
            warnings.append(
                f"Source rejetée: discipline incohérente ({url_bad} -> "
                f"{race_bad.discipline}, majorité={famille_majoritaire})"
            )
            errors.append(
                f"{url_bad} -> discipline incohérente: {race_bad.discipline}"
            )
        if incoherentes:
            succes = [item for item in succes if item not in incoherentes]
    if not succes:
        raise ValueError("Toutes les sources ont été rejetées pour incohérence d'identité.")

    # Consensus de NOMS (v1.29.40, restauré en v1.29.74.2) : avec ≥ 3 sources, celle qui ne
    # concorde avec aucune autre alors que deux autres concordent entre elles décrit une autre
    # course : exclue avant le choix de la base.
    if len(succes) >= 3:
        def _noms(item):
            return {c.numero: c.nom for c in item[2] if getattr(c, "nom", None)}
        concord = {i: [j for j in range(len(succes)) if j != i
                       and noms_concordent(succes[i][2], _noms(succes[j]))[0]]
                   for i in range(len(succes))}
        if any(len(v) >= 1 for v in concord.values()):
            hors_groupe = [i for i, v in concord.items() if not v]
            if hors_groupe and len(hors_groupe) < len(succes) - 1:
                for i in hors_groupe:
                    warnings.append(f"IDENTITE_SOURCE_REJETEE: noms de chevaux hors groupe majoritaire ({succes[i][0]})")
                    errors.append(f"{succes[i][0]} -> noms de chevaux hors groupe majoritaire")
                succes = [it for k, it in enumerate(succes) if k not in hors_groupe]

    # Choisir la source la plus riche comme base primaire
    succes.sort(key=lambda x: x[4], reverse=True)
    url_primaire, race, chevaux, w_prim, score_prim = succes[0]
    warnings = list(w_prim) + warnings
    warnings.append(
        f"Source primaire retenue : {url_primaire} "
        f"(richesse={score_prim}, {len(succes)}/{len(urls_propres)} sources OK)"
    )


    # Fusionner TOUTES les autres sources réussies dans la base
    total_combles = 0
    for url, race_supp, chevaux_supp, _, score_supp in succes[1:]:
        ok_noms, ratio_noms = noms_concordent(chevaux, {c.numero: c.nom for c in chevaux_supp if getattr(c, "nom", None)})
        if not ok_noms:
            warnings.append(f"IDENTITE_SOURCE_REJETEE: noms de chevaux discordants avec la base ({url}, concordance={ratio_noms:.0%})")
            errors.append(f"{url} -> noms de chevaux discordants (concordance={ratio_noms:.0%})")
            continue
        nb = _fusionner_champs_manquants(chevaux, chevaux_supp)
        # Race-level fields (date/R/C/discipline) — critiques pour audit + PMU
        for attr in (
            "date_course", "reunion_course_label", "distance_m", "hippodrome",
            "penetrometre", "allocation_eur", "terrain_qualificatif",
            "type_course", "depart", "nom_course",
        ):
            cur = getattr(race, attr, None)
            alt = getattr(race_supp, attr, None)
            if cur in (None, "", 0) and alt not in (None, "", 0):
                setattr(race, attr, alt)
                nb += 1
        # Discipline : jamais d'écrasement PLAT→autre par une source minoritaire (v1.29.40) ; seul
        # un champ vide est comblé. Les égalités sont arbitrées plus bas par l'API PMU.
        if getattr(race, "discipline", None) is None and getattr(race_supp, "discipline", None) is not None:
            race.discipline = race_supp.discipline
            nb += 1
        # Label R/C plus complet (R1C4 > C4)
        lab = getattr(race, "reunion_course_label", None) or ""
        lab2 = getattr(race_supp, "reunion_course_label", None) or ""
        if lab2 and (not lab or (lab.upper().startswith("C") and "R" in lab2.upper())):
            race.reunion_course_label = lab2
            nb += 1
        total_combles += nb
        if nb:
            warnings.append(
                f"Fusion depuis {url} (richesse={score_supp}) : {nb} champ(s) comblé(s)"
            )
        else:
            warnings.append(
                f"Source {url} exploitée (richesse={score_supp}) mais rien de nouveau à combler"
            )

    # Égalité de discipline entre sources restantes : arbitre PMU, sinon base conservée + drapeau.
    familles_restantes = {_discipline_family(it[1].discipline) for it in succes}
    if len(familles_restantes) > 1:
        arbitre = _discipline_exacte_pmu(attendu, race)
        if arbitre is not None:
            if arbitre != race.discipline:
                warnings.append(f"DISCIPLINE_ARBITREE_PMU: {race.discipline} -> {arbitre}")
            race.discipline = arbitre
        else:
            warnings.append(
                f"DISCIPLINE_CONFLIT_NON_ARBITRE: base conservée ({race.discipline}), "
                f"familles en désaccord : {sorted(familles_restantes)}"
            )

    if len(succes) > 1:
        warnings.append(
            f"Collecte multi-sources : {len(succes)} sources fusionnées, "
            f"{total_combles} champ(s) comblé(s) au total"
        )
    if errors:
        warnings.append(f"{len(errors)} source(s) en échec sur {len(urls_propres)}")

    return race, chevaux, warnings, url_primaire


def _cote_saine(c) -> bool:
    return c is not None and 1.01 <= float(c) < 500.0


def _fusionner_champs_manquants(primaire: List[Cheval], supplementaire: List[Cheval]) -> int:
    """Comble les champs None de `primaire` avec les valeurs correspondantes
    de `supplementaire` (apparié par numéro), sans jamais écraser une
    valeur déjà présente (sauf cote absurde). Retourne le nombre de champs comblés."""
    by_numero = {c.numero: c for c in supplementaire}
    combles = 0
    champs = [
        "valeur_pmu", "poids_actuel_kg", "poids_precedent_kg", "age", "sexe",
        "gains_totaux_eur", "gains_moyenne_carriere_eur", "nb_courses",
        "record_chrono_sec", "ferrure_type", "ferrure_changes",
        "deferre", "recul_m", "numero_autostart", "cotes_timeline", "cotes_bookmakers",
        "musique", "fiche_url", "delai_j", "victoires_carriere", "places_carriere",
        "driver_jockey", "entraineur", "proprietaire",
        "driver_fiche_url", "entraineur_fiche_url",
        "historique_terrain", "historique_distance", "historique_hippodrome",
        "historique_recent", "driver_stats", "trainer_stats",
        "tandem_driver_cheval", "commentaire_derniere_course",
        "rk_derniere_sec", "record_parcours_sec",
    ]
    for c in primaire:
        autre = by_numero.get(c.numero)
        if not autre:
            continue
        for champ in champs:
            if getattr(c, champ, None) in (None, "", []) and getattr(autre, champ, None) not in (None, "", []):
                setattr(c, champ, getattr(autre, champ))
                combles += 1
        # Cotes : combler si absentes OU absurdes côté primaire
        for ck in ("cote_matin", "cote_avant_course"):
            cv, av = getattr(c, ck, None), getattr(autre, ck, None)
            if _cote_saine(av) and not _cote_saine(cv):
                setattr(c, ck, av)
                combles += 1
    return combles
