"""ticket.py -- Bloc 10 (journalisation GAMMA), Bloc 11 (P1->R2), Bloc 12 (sortie finale)."""
from __future__ import annotations
from typing import List, Dict
from datetime import datetime, timezone

from app.models import HorseScore, RaceContext, TicketSlot, RaceResult
from app.version import VERSION_RULESET
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple


def gamma_log(horses: List[HorseScore], selection: List[int]) -> List[Dict]:
    log = []
    for i in selection:
        h = horses[i]
        gamma_signals = [s for s in h.breakdown.signaux_actifs if s.get("is_gamma")]
        log.append({
            "numero": h.cheval.numero, "nom": h.cheval.nom,
            "gamma_detectes": [s["id"] for s in gamma_signals],
            "total_pch": round(h.breakdown.gamma_pch, 2),
            "cap_ok": abs(h.breakdown.gamma_pch) <= 8.01,
        })
    return log


def categorize(h: HorseScore) -> str:
    """Conservé uniquement à titre informatif dans le JSON (lisibilité
    humaine) -- n'intervient plus dans la construction du ticket depuis
    le 02/09/2026, cf. build_ticket ci-dessous."""
    cote = h.cheval.cote_matin
    ordre = h.synthesis.ordre_final
    if (cote is not None and cote <= 8) or ordre >= 0.40:
        return "Favori"
    if (cote is not None and cote <= 25) or ordre >= 0.30:
        return "Outsider"
    return "Tocard"


def build_ticket(horses: List[HorseScore], selection: List[int],
                 roles_map: Dict = None) -> List[TicketSlot]:
    """Étape 11.c (Partie 17.10a, paradigme « Objectif Désordre ») --
    HABILLAGE P1->R2, présentation uniquement : « les 8 retenus sont
    étiquetés P1 à R2 par ORDRE_SCORE décroissant ; aucune règle ne peut
    modifier la sélection sur la base de cette étiquette. »

    Corrigé le 02/09/2026 -- la version précédente re-triait les 8 par
    catégorie Favori/Outsider/Tocard avec des préférences de slot
    alternées (convention PILIER/RÉGULIER antérieure, jamais mise à jour
    après le patch). C'était un vrai bug au sens du protocole actuel :
    la sélection des 8 est déjà entièrement décidée par GMO-V (Étape
    11.b, couverture jointe gloutonne) ; cette fonction ne doit plus que
    les ordonner et les étiqueter, jamais les re-choisir ou les
    repositionner selon une catégorie."""
    sel_horses = [horses[i] for i in selection]
    sel_horses.sort(key=lambda h: h.synthesis.ordre_final, reverse=True)

    labels = ["P1", "P2", "P3", "P4", "P5", "P6", "R1", "R2"]
    slots: List[TicketSlot] = []
    for label, h in zip(labels, sel_horses):
        cat = categorize(h)
        justifs: List[str] = []
        if h.cheval.favori_unanime:
            justifs.append("FAVORI_UNANIME")
        if h.synthesis.tranche and h.synthesis.tranche.value in ("T4a", "T4b"):
            justifs.append(f"RAH-266 ({h.synthesis.tranche.value})")
        if not justifs:
            justifs.append("habillage ORDRE_SCORE (17.10a)")
        role = None  # roles retired
        slots.append(TicketSlot(position=label, numero=h.cheval.numero, nom=h.cheval.nom,
                                 ordre_final=round(h.synthesis.ordre_final, 4),
                                 cote=h.cheval.cote_matin, categorie=cat,
                                 justification_rah=justifs, role=role))
    return slots


def build_json_output(result: RaceResult) -> Dict:
    """Partie 8 -- structure JSON de sortie (champs principaux ; voir
    protocol_assets/partie8_json_template.txt pour le gabarit complet
    d'origine que la Couche LLM peut enrichir si besoin)."""
    return {
        "protocol_version": f"PROTOCOL_VANTAGE_{VERSION_RULESET}",
        "race_id": result.race_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "course": {
            "hippodrome": result.context.hippodrome,
            "discipline": result.context.discipline.value,
            "distance_m": result.context.distance_m,
            "type_course": result.context.type_course.value,
            "partants": result.context.partants_confirmes,
            "signature": result.context.signature.value if result.context.signature else None,
        },
        "chevaux": [
            {
                "numero": h.cheval.numero, "nom": h.cheval.nom,
                "cote": h.cheval.cote_matin,
                "pch_final": round(h.breakdown.pch_final, 2),
                "pch_norm": round(h.breakdown.pch_norm, 4),
                "composite": round(h.synthesis.composite, 4),
                "ordre_final": round(h.synthesis.ordre_final, 4),
                "tocard_score": round(h.breakdown.tocard_score, 3),
                "tranche": h.synthesis.tranche.value if h.synthesis.tranche else None,
                "ift": round(h.synthesis.ift, 1), "ift_label": h.synthesis.ift_label,
                "flags": list(dict.fromkeys(h.breakdown.flags + h.synthesis.flags)),
            }
            for h in result.horses
        ],
        "ticket": [t.model_dump() for t in result.ticket],
        "p_top5_in_ticket": result.p_top5_in_ticket,
        "masse_residuelle": result.masse_residuelle,
        "masse_residuelle_certifiee": (result.masse_residuelle is not None and result.masse_residuelle <= 0.15),
        "contraintes_dures": result.constraints_report,
        "validation_status": result.validation_status,
        "mention_obligatoire": (
            "Ce ticket est construit exclusivement sur des données pré-course collectées "
            "par recherche web. Aucun résultat officiel n'a été utilisé pour son élaboration."
        ),
    }


# ======================= v1.29.58 : tickets « champ réduit » 3 BASES + 5 COMPLÉMENTS, classés =======================
# Règle de paiement visée (pays de Golden, champ réduit « 3 bases + 5 compléments » = ticket de 8 chevaux) :
#   DÉSORDRE : les 3 bases font partie des 5 premiers de l'arrivée officielle ET les 2 autres places sont occupées par
#              2 compléments (donc 5 premiers = 3 bases + 2 compléments) ;
#   BONUS    : les 3 bases occupent les 3 premières places (dans n'importe quel ordre) ET au moins 1 complément
#              est 4e ou 5e ;
#   ORDRE    : base 1 = 1er, base 2 = 2e, base 3 = 3e, complément 1 = 4e, complément 2 = 5e.
# La sélection des 8 (tickets A, B, C) n'est PAS modifiée : on la réorganise (bases / compléments / classement).
# Les probabilités sont EXACTES (Plackett-Luce, poids = mélange marché/PCH), jamais simulées.
REGLE_BASES_COMPLEMENTS = ("3 bases classées + 5 compléments classés ; désordre = 3 bases + 2 compléments dans les 5 premiers ; "
                           "bonus = 3 bases aux places 1-3 + 1 complément 4e/5e ; ordre = B1,B2,B3,C1,C2 exacts")


def _seq_prob(w: List[float], total: float, seq: List[int]) -> float:
    """P(arrivée commence exactement par seq) sous Plackett-Luce."""
    p, rest = 1.0, total
    for i in seq:
        if rest <= 1e-15:
            return 0.0
        p *= w[i] / rest
        rest -= w[i]
    return p


def _probas_structure(w: List[float], total: float, bases: List[int], comps: List[int], sel: List[int],
                      dp5: Dict[int, float], dp3: Dict[int, float]) -> Dict[str, float]:
    """Probabilités exactes de désordre / bonus / ordre pour une structure (indices dans `horses`)."""
    n = len(w)
    tm = sum(1 << i for i in sel)
    sm = sum(1 << i for i in bases)
    p_des = sum(p for q, p in dp5.items() if (q & ~tm) == 0 and (q & sm) == sm)
    # bonus : P(top3 = bases) × P(4e ou 5e ∈ compléments | bases retirées)
    p3 = dp3.get(sm, 0.0)
    rest_w = total - sum(w[i] for i in bases)
    dehors = [i for i in range(n) if i not in sel]
    p_hors = 0.0
    if rest_w > 1e-15:
        for a in dehors:
            ra = rest_w - w[a]
            if ra <= 1e-15:
                continue
            for b in dehors:
                if b != a:
                    p_hors += (w[a] / rest_w) * (w[b] / ra)
    p_bonus = p3 * max(0.0, 1.0 - p_hors)
    seq = list(bases) + list(comps[:2])
    return {"desordre": p_des, "bonus": p_bonus, "ordre": _seq_prob(w, total, seq)}


def structurer_bases_complements(horses: List[HorseScore], selection: List[int], weights: List[float],
                                 nb_bases: int = 3, tol: float | None = None, bases_forcees: List[int] | None = None) -> Dict | None:
    """Réorganise un ticket de 8 en 3 BASES (classées 1-2-3) + 5 COMPLÉMENTS (classés ; C1 et C2 = 4e et 5e prévus).

    Choix des bases = triplet du ticket qui MAXIMISE P(désordre) (c'est le gain minimal visé) ; si plusieurs triplets sont à
    moins de `tol` (VANTAGE_BASES_TOL, défaut 0,002) du meilleur, on prend celui qui maximise P(bonus) puis P(ordre).
    Classement = ordre décroissant des poids Plackett-Luce (c'est le classement le plus probable sous le modèle)."""
    import os
    from itertools import combinations
    from app.engine.pl_inclusion import top_k_distribution
    sel = list(dict.fromkeys(selection))
    n = len(horses)
    if len(sel) < nb_bases + 2 or len(weights) != n or n < 6:
        return None
    tot = sum(weights)
    if tot <= 0:
        return None
    w = [max(1e-12, x / tot) for x in weights]
    total = sum(w)
    if tol is None:
        try:
            tol = float(os.environ.get("VANTAGE_BASES_TOL", "0.002"))
        except ValueError:
            tol = 0.002
    dp5 = top_k_distribution(w, 5)
    dp3 = top_k_distribution(w, nb_bases)
    tm = sum(1 << i for i in sel)
    p_top5_in = sum(p for q, p in dp5.items() if (q & ~tm) == 0)

    def _classer(idx: List[int]) -> List[int]:
        return sorted(idx, key=lambda i: (-w[i], i))

    bases_source = "plackett_luce"
    if bases_forcees and len(bases_forcees) == nb_bases and len(set(bases_forcees)) == nb_bases and set(bases_forcees) <= set(sel):
        # v1.29.69.1 : bases imposées (score propre, hors trot) — classées dans l'ordre fourni (B1 = plus petite cote)
        bases = list(bases_forcees)
        comps = _classer([i for i in sel if i not in bases])
        pr = _probas_structure(w, total, bases, comps, sel, dp5, dp3)
        bases_source = "score_propre"
    else:
        cands = []
        for trip in combinations(sel, nb_bases):
            bases = _classer(list(trip))
            comps = _classer([i for i in sel if i not in trip])
            pr = _probas_structure(w, total, bases, comps, sel, dp5, dp3)
            cands.append((bases, comps, pr))
        best_des = max(c[2]["desordre"] for c in cands)
        proches = [c for c in cands if c[2]["desordre"] >= best_des - tol]
        bases, comps, pr = max(proches, key=lambda c: (round(c[2]["bonus"], 6), c[2]["ordre"], c[2]["desordre"]))
    # référence « naïve » : les 3 plus fortes probabilités du ticket comme bases
    naive = _classer(sel)[:nb_bases]
    pr_naive = _probas_structure(w, total, naive, _classer([i for i in sel if i not in naive]), sel, dp5, dp3)

    def _fiche(i: int, rang: int, role: str) -> Dict:
        h = horses[i]
        ch = h.cheval
        return {"numero": getattr(ch, "numero", i + 1), "nom": getattr(ch, "nom", ""),
                "cote": getattr(ch, "cote_avant_course", None) or getattr(ch, "cote_matin", None),
                "tranche": (h.synthesis.tranche.value if h.synthesis.tranche else None),
                "rang_prevu": rang, "role": role, "poids_pl": round(w[i], 5)}

    fiches_b = [_fiche(i, r, f"B{r}") for r, i in enumerate(bases, 1)]
    fiches_c = [_fiche(i, nb_bases + r, f"C{r}") for r, i in enumerate(comps, 1)]
    return {
        "regle": REGLE_BASES_COMPLEMENTS,
        "bases": fiches_b,
        "complements": fiches_c,
        "ordre_prevu": [f["numero"] for f in fiches_b] + [f["numero"] for f in fiches_c[:2]],
        "probabilites_modele": {
            "desordre": round(pr["desordre"], 4), "bonus": round(pr["bonus"], 5), "ordre": round(pr["ordre"], 6),
            "top5_dans_ticket": round(p_top5_in, 4),
        },
        "reference_bases_par_probabilite": {k: round(v, 5) for k, v in pr_naive.items()},
        "gain_desordre_vs_reference": round(pr["desordre"] - pr_naive["desordre"], 5),
        "poids_source": "melange_marche_pch",
        "bases_source": bases_source,
    }


def evaluer_structure(structure: Dict | None, top5_numeros: List[int]) -> Dict | None:
    """Applique la règle de paiement à l'arrivée officielle (liste des numéros dans l'ordre d'arrivée)."""
    if not structure:
        return None
    bases = [b["numero"] for b in structure["bases"]]
    comps = [c["numero"] for c in structure["complements"]]
    sb, sc = set(bases), set(comps)
    top5 = [int(x) for x in list(top5_numeros)[:5]]
    if len(top5) < 5:
        return {"arrivee_incomplete": True, "desordre": False, "bonus": False, "ordre": False, "niveau_gain": None}
    s5 = set(top5)
    desordre = sb <= s5 and (s5 - sb) <= sc
    bonus = set(top5[:3]) == sb and any(x in sc for x in top5[3:5])
    ordre = top5 == bases + comps[:2]
    niveau = "ORDRE" if ordre else "BONUS" if bonus else "DESORDRE" if desordre else None
    return {
        "desordre": desordre, "bonus": bonus, "ordre": ordre, "niveau_gain": niveau,
        "nb_bases_dans_top5": len(sb & s5), "nb_bases_dans_top3": len(sb & set(top5[:3])),
        "nb_complements_dans_top5": len(sc & s5),
        "bases_manquees": sorted(sb - s5), "arrivee_hors_ticket": sorted(s5 - sb - sc),
        "ordre_prevu": structure.get("ordre_prevu"), "arrivee_top5": top5,
    }




# ======================================================================================================================
# Ticket D « pur P(top5) » (v1.29.74.3) -- challenger de mesure, sans tranche, quota, borne ni plafond d'outsiders.
# E[captures] = somme des π_i est linéaire : le meilleur ticket de `size` chevaux est les `size` plus grands π_i
# (voir pl_inclusion.py). D sert de référence pour chiffrer ce que coûtent les contraintes d'A, B et C.
# ======================================================================================================================
def build_ticket_pur_top5(pi: Sequence[float], size: int = 8,
                          tie_break: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """Les `size` indices de plus grande probabilité π_i = P(cheval ∈ Top 5). Départage : `tie_break` décroissant
    (ex. ordre_final), puis l'indice. Déterministe ; ne dépend d'aucune contrainte de tranche."""
    n = len(pi)
    k = max(0, min(int(size), n))
    tb = list(tie_break) if tie_break is not None and len(tie_break) == n else [0.0] * n
    ordre = sorted(range(n), key=lambda i: (-float(pi[i]), -float(tb[i] or 0.0), i))
    sel = ordre[:k]
    return {
        "selection": sel,
        "captures_attendues_modele": round(sum(float(pi[i]) for i in sel), 3),
        "regle": "8 chevaux de plus grande P(Top 5) (mélange 50 % marché + 50 % PCH, Plackett-Luce) ; "
                 "aucune tranche, aucun quota, aucune borne, aucun plafond d'outsiders",
    }

# ==============================================================================================================
# Fusionné depuis app/engine/ticket_selection_calibrated.py (v1.29.74.2 : budget de 100 fichiers)
# ticket_selection_calibrated.py
# ================================
# v1.29.74 — Sélection intra-tranche calibrée par philosophie de ticket.
#
# Philosophies
# ------------
# A  Couverture qualité   : maximiser P(top5), filet marché, solidité
# B  Value contrôlée      : chercher l'écart modèle/marché (T2/T3 prioritaires)
# C  Ancre marché         : coller au top 8 cotes, modèle = filet anti-catastrophe
#
# Règles transverses
# ------------------
# - min1 par famille T1 / T2 / T3 / T4 (T4 = T4a∪T4b) conservé sur A, B et C
# - Plafonds outsiders (rang marché ≥ 9) : A max 1 · B max 2 · C aucun (v1.29.74.4 : le plafond de rang 8 est levé ; un outsider ou
#   longshot de tout rang entre dans C s'il améliore la couverture du top 5, voir « couverture top 5 » dans build_selection_for_ticket)
# - Coefficients calibrés sur diagnostic 160 courses (11/11/2026) :
#     * T1  → forme + score propre
#     * T2  → marché fort sur A (corrige M-E3) ; écart value sur B
#     * T3/T4 → score propre / signaux spécifiques selon ticket
# - Trot : version prudente (moins de poids sur score propre potentiellement contaminé)
#
# Usage
# -----
#     from app.engine.ticket_selection_calibrated import (
#         score_intra_tranche, select_best_in_tranche, build_selection_abc
#     )
# ==============================================================================================================
GROUPES = ("T1", "T2", "T3", "T4")          # T4 = T4a ∪ T4b
TRANCHES_DETAIL = ("T1", "T2", "T3", "T4a", "T4b")

# Plafonds outsiders (rang marché ≥ 9)
OUTSIDER_CAP = {
    "A": int(os.environ.get("VANTAGE_OUTSIDER_CAP_A", "1")),
    "B": int(os.environ.get("VANTAGE_OUTSIDER_CAP_B", "2")),
    "C": int(os.environ.get("VANTAGE_OUTSIDER_CAP_C", "99")),  # v1.29.74.4 : plus de plafond pour C (l'entrée est conditionnée à la couverture top 5)
}

# Seuil de qualité minimale pour accepter un T4 forcé (percentile dans la tranche)
T4_MIN_PERCENTILE = float(os.environ.get("VANTAGE_T4_MIN_PERCENTILE", "0.30"))

# ---------------------------------------------------------------------------
# Coefficients calibrés (diagnostic 160 courses — non-trot prioritaire)
# Format : (S_propre, Forme, Marché, Ecart, Solidité/BonusB, GRU/pépite)
# ---------------------------------------------------------------------------

WEIGHTS_A = {
    #          S_pr   Forme  Marché Ecart  Solid  GRU
    "T1":     (0.30,  0.40,  0.15,  0.05,  0.10,  0.00),
    "T2":     (0.22,  0.23,  0.35,  0.05,  0.15,  0.00),  # v1.29.74 marché renforcé
    "T3":     (0.40,  0.25,  0.10,  0.05,  0.15,  0.05),
    "T4":     (0.38,  0.27,  0.05,  0.00,  0.20,  0.10),
}

WEIGHTS_B = {
    "T1":     (0.32,  0.25,  0.15,  0.18,  0.10,  0.00),
    "T2":     (0.22,  0.18,  0.10,  0.35,  0.10,  0.05),  # v1.29.74 value
    "T3":     (0.22,  0.15,  0.05,  0.28,  0.10,  0.20),
    "T4":     (0.18,  0.15,  0.05,  0.22,  0.10,  0.30),
}

WEIGHTS_C = {
    "T1":     (0.20,  0.20,  0.50,  0.00,  0.10,  0.00),
    "T2":     (0.25,  0.20,  0.45,  0.00,  0.10,  0.00),
    "T3":     (0.25,  0.20,  0.40,  0.05,  0.10,  0.00),
    "T4":     (0.25,  0.25,  0.35,  0.05,  0.10,  0.00),
}

WEIGHTS = {"A": WEIGHTS_A, "B": WEIGHTS_B, "C": WEIGHTS_C}

# Version prudente TROT (réduit le poids du score propre potentiellement fuité)
WEIGHTS_TROT_A = {
    "T1": (0.20, 0.35, 0.30, 0.00, 0.15, 0.00),
    "T2": (0.15, 0.25, 0.40, 0.00, 0.20, 0.00),
    "T3": (0.25, 0.30, 0.20, 0.00, 0.20, 0.05),
    "T4": (0.25, 0.30, 0.15, 0.00, 0.25, 0.05),
}

# ---------------------------------------------------------------------------
# Helpers d'extraction de signaux
# ---------------------------------------------------------------------------

def _get_tranche(h: Any) -> Optional[str]:
    t = getattr(getattr(h, "synthesis", None), "tranche", None)
    if t is None:
        return None
    v = t.value if hasattr(t, "value") else str(t)
    v = {"T4A": "T4a", "T4B": "T4b", "T4": "T4a"}.get(v.upper() if isinstance(v, str) else v, v)
    if v in ("T4a", "T4b"):
        return "T4"
    return v if v in GROUPES else None


def _get_tranche_detail(h: Any) -> Optional[str]:
    t = getattr(getattr(h, "synthesis", None), "tranche", None)
    if t is None:
        return None
    v = t.value if hasattr(t, "value") else str(t)
    return {"T4A": "T4a", "T4B": "T4b"}.get(str(v).upper(), str(v))


def _safe_float(x: Any, default: float = 0.0) -> float:
    try:
        if x is None:
            return default
        return float(x)
    except (TypeError, ValueError):
        return default


def _norm_rank(rank: Optional[float], n: int) -> float:
    """Rang 1..n → score 1 (meilleur) à 0 (pire)."""
    if rank is None or n <= 1:
        return 0.5
    r = max(1.0, min(float(rank), float(n)))
    return 1.0 - (r - 1.0) / (n - 1.0)


def extract_signals(h: Any, n_partants: int, rank_modele_map: Dict[int, int]) -> Dict[str, float]:
    """Extrait et normalise les 6 composantes du score intra-tranche."""
    syn = getattr(h, "synthesis", None)
    brk = getattr(h, "breakdown", None)
    ch = getattr(h, "cheval", None)
    num = getattr(ch, "numero", None)

    # 1. Score propre (ordre_final prioritaire)
    s_propre = _safe_float(getattr(syn, "ordre_final", None))
    if s_propre == 0.0:
        s_propre = _safe_float(getattr(syn, "composite", None))

    # 2. Forme
    forme = _safe_float(getattr(brk, "forme_lineaire_pch", None))
    if forme == 0.0:
        forme = _safe_float(getattr(brk, "forme_pch", None))
    # normalise approximativement si échelle large
    if forme > 1.5:
        forme = min(1.0, forme / 25.0)

    # 3. Marché (rang cote)
    cote = _safe_float(getattr(ch, "cote_avant_course", None) or getattr(ch, "cote_matin", None), 99.0)
    # rang marché approximé si non fourni
    rang_m = getattr(syn, "rang_marche", None) or getattr(ch, "rang_cote", None)
    if rang_m is None:
        marche = max(0.0, min(1.0, 1.0 / max(cote, 1.0)))  # proxy grossier
    else:
        marche = _norm_rank(rang_m, n_partants)

    # 4. Ecart modèle / marché (positif = value)
    r_mod = rank_modele_map.get(num) if num is not None else None
    r_mar = _safe_float(rang_m, n_partants / 2)
    if r_mod is not None:
        # plus le modèle range mieux (plus petit) que le marché → écart positif
        ecart_raw = (r_mar - r_mod) / max(n_partants, 1)
        ecart = max(-0.5, min(1.0, ecart_raw * 2.0))  # normalisé approx [-0.5, 1]
    else:
        ecart = 0.0

    # 5. Solidité / Bonus B
    solid = _safe_float(getattr(brk, "bonus_b_sum_module", None) or getattr(brk, "bonus_b_sum_brut", None))
    if solid > 1.5:
        solid = min(1.0, max(0.0, (solid + 5) / 40.0))
    stab = _safe_float(getattr(brk, "stab_pch", None) or getattr(brk, "stabilite", None))
    if abs(stab) > 1.5:
        stab = max(0.0, min(1.0, (stab + 5) / 15.0))
    solidite = max(solid, stab * 0.8)

    # 6. GRU / pépite
    gru = _safe_float(
        getattr(brk, "gru_pepite_piege_pch", None)
        or getattr(brk, "gru_pepite", None)
        or getattr(syn, "gru_score", None)
    )
    if abs(gru) > 1.5:
        gru = max(0.0, min(1.0, (gru + 3) / 12.0))

    # Veto soft (malus fort) + v1.29.74 favori sans forme
    malus = _safe_float(getattr(brk, "malus_m_sum_module", None) or getattr(brk, "malus_m_sum_brut", None))
    veto = 0.0
    if malus < -8:
        veto = 0.25
    elif malus < -4:
        veto = 0.10
    try:
        rm = rang_m if rang_m is not None else None
        if rm is not None and float(rm) <= 3 and forme < 0.20:
            veto = max(veto, 0.18)
    except (TypeError, ValueError):
        pass

    return {
        "s_propre": max(0.0, min(1.0, s_propre)),
        "forme": max(0.0, min(1.0, forme)),
        "marche": max(0.0, min(1.0, marche)),
        "ecart": ecart,
        "solidite": max(0.0, min(1.0, solidite)),
        "gru": max(0.0, min(1.0, gru)),
        "veto": veto,
        "cote": cote,
        "rang_marche": r_mar,
    }


def score_intra_tranche(
    h: Any,
    ticket: str,
    tranche: str,
    n_partants: int,
    rank_modele_map: Dict[int, int],
    is_trot: bool = False,
) -> float:
    """Score de sélection intra-tranche pour un ticket donné.
    Plus haut = mieux.
    """
    ticket = ticket.upper()
    tranche = "T4" if tranche in ("T4a", "T4b", "T4") else tranche
    if ticket not in WEIGHTS or tranche not in WEIGHTS[ticket]:
        return 0.0

    sig = extract_signals(h, n_partants, rank_modele_map)
    w = WEIGHTS_TROT_A[tranche] if (is_trot and ticket == "A") else WEIGHTS[ticket][tranche]

    # Ecart plafonné sur A (on ne récompense pas les écarts extrêmes)
    ecart = sig["ecart"]
    if ticket == "A":
        ecart = max(-0.1, min(0.25, ecart))
    elif ticket == "C":
        ecart = max(0.0, min(0.15, ecart))

    # v1.29.74.8 : B -- l'écart modèle/marché est RÉDUIT quand l'historique est court (peu de départs = modèle peu fiable) : fiabilité = min(1, départs/5)
    if ticket == "B":
        ecart *= _fiabilite_ecart(h)

    raw = (
        w[0] * sig["s_propre"]
        + w[1] * sig["forme"]
        + w[2] * sig["marche"]
        + w[3] * max(0.0, ecart)          # on ne récompense que la value positive
        + w[4] * sig["solidite"]
        + w[5] * sig["gru"]
        - sig["veto"]
    )
    # v1.29.74.8 : A -- risque de non-classement au trot (excès par rapport à la moyenne du trot ; bonus si historique propre)
    if ticket == "A":
        raw -= _dq_coef_a() * _excès_dq(h)
    return raw


def _excès_dq(h) -> float:
    try:
        from app.engine.ticket_quotas import risque_non_classement, dq_strength
        if dq_strength() <= 0:
            return 0.0
        e = risque_non_classement(h)
        return 0.0 if e is None else float(e)
    except Exception:  # noqa: BLE001
        return 0.0


def _dq_coef_a() -> float:
    try:
        return max(0.0, float(os.environ.get("VANTAGE_DQ_A_COEF", "0.5")))
    except ValueError:
        return 0.5


def _fiabilite_ecart(h) -> float:
    """min(1, nombre de départs dans la musique / 5) ; 1.0 si la musique est indisponible (pas de pénalisation sans information)."""
    try:
        from app.scraping.musique import parse_musique
        musique = getattr(getattr(h, "cheval", None), "musique", None)
        if not musique:
            return 1.0
        n = len(parse_musique(musique))
        return min(1.0, n / 5.0)
    except Exception:  # noqa: BLE001
        return 1.0


C_REGLE_TEXTE = (
    "8 chevaux ; ancre marché (8 plus petites cotes) + au moins un cheval par tranche T1/T2/T3/T4 quand elle existe (échange si absente) ; "
    "bornes T1+T2 / T3+T4 [3,5] non appliquées ; aucun plafond de rang marché : un outsider ou longshot de tout rang remplace un membre "
    "seulement si sa P(Top 5) (mélange 50 % marché + 50 % PCH) est supérieure, donc si la couverture du top 5 s'améliore"
)


def b_regle_texte() -> str:
    """Règle réelle du ticket B (v1.29.73+ : min1 par tranche puis score intra-tranche calibré ; bornes [3,5] non appliquées)."""
    return ("8 chevaux ; au moins 1 cheval par tranche T1/T2/T3/T4 quand elle existe, puis complément par le score intra-tranche calibré de B ; "
            f"bornes T1+T2 / T3+T4 [3,5] non appliquées ; au plus {OUTSIDER_CAP.get('B', 2)} chevaux de rang marché ≥ 9")


def _c_gain_min() -> float:
    """Gain minimal de P(Top 5) pour qu'un échange de couverture ait lieu dans C (défaut 0,02 ; évite les remplacements dus au bruit)."""
    try:
        return max(1e-9, float(os.environ.get("VANTAGE_C_GAIN_MIN", "0.02")))
    except ValueError:
        return 0.02


def _c_couverture_top5_active() -> bool:
    """Ticket C : entrée conditionnelle d'outsiders/longshots (couverture top 5). Défaut actif ; VANTAGE_C_COUVERTURE_TOP5=0 le coupe."""
    if os.environ.get("VANTAGE_C_COUVERTURE_TOP5", "1").strip().lower() in ("0", "off", "none", "false", "non"):
        return False
    try:
        from app.version import FUSION_FLAGS
        return bool(FUSION_FLAGS.get("c_couverture_top5_outsiders", True))
    except Exception:  # noqa: BLE001
        return True


def select_best_in_tranche(
    candidates: Sequence[Any],
    ticket: str,
    tranche: str,
    n_partants: int,
    rank_modele_map: Dict[int, int],
    k: int = 1,
    is_trot: bool = False,
    already_selected: Optional[set] = None,
) -> List[Any]:
    """Retourne les k meilleurs chevaux de la tranche selon la philo du ticket."""
    already_selected = already_selected or set()
    scored = []
    for h in candidates:
        num = getattr(getattr(h, "cheval", None), "numero", None)
        if num in already_selected:
            continue
        tr = _get_tranche(h)
        if tr != tranche and not (tranche == "T4" and tr == "T4"):
            continue
        s = score_intra_tranche(h, ticket, tranche, n_partants, rank_modele_map, is_trot)
        scored.append((s, h))
    scored.sort(key=lambda x: -x[0])
    return [h for _, h in scored[:k]]


# ---------------------------------------------------------------------------
# Construction des 8 chevaux par ticket
# ---------------------------------------------------------------------------

def _market_rank_map(horses: Sequence[Any]) -> Dict[int, int]:
    """Rang marché 1..n à partir des cotes."""
    items = []
    for h in horses:
        ch = getattr(h, "cheval", None)
        num = getattr(ch, "numero", None)
        cote = _safe_float(getattr(ch, "cote_avant_course", None) or getattr(ch, "cote_matin", None), 99.0)
        if num is not None:
            items.append((cote, num))
    items.sort()
    return {num: i + 1 for i, (_, num) in enumerate(items)}


def _modele_rank_map(horses: Sequence[Any]) -> Dict[int, int]:
    """Rang modèle 1..n à partir de ordre_final décroissant."""
    items = []
    for h in horses:
        ch = getattr(h, "cheval", None)
        num = getattr(ch, "numero", None)
        of = _safe_float(getattr(getattr(h, "synthesis", None), "ordre_final", None))
        if num is not None:
            items.append((-of, num))
    items.sort()
    return {num: i + 1 for i, (_, num) in enumerate(items)}


def _is_outsider(h: Any, market_ranks: Dict[int, int], threshold: int = 9) -> bool:
    num = getattr(getattr(h, "cheval", None), "numero", None)
    r = market_ranks.get(num)
    return r is not None and r >= threshold


def build_selection_for_ticket(
    horses: Sequence[Any],
    ticket: str,
    size: int = 8,
    discipline: Any = None,
    is_trot: Optional[bool] = None,
) -> Dict[str, Any]:
    """Construit la sélection de `size` chevaux pour un ticket (A/B/C).

    Algorithme :
      1. min1 par famille T1/T2/T3/T4 (si la tranche existe)
      2. Compléter jusqu'à `size` par meilleur score intra-tranche global
         respectant le plafond outsiders du ticket
      3. Pour C : ancrage top-8 marché avec swaps limités
    """
    ticket = ticket.upper()
    n = len(horses)
    if n == 0:
        return {"selection": [], "composition": {}, "flags": ["EMPTY"]}

    if is_trot is None:
        disc = str(discipline).upper() if discipline else ""
        is_trot = "TROT" in disc or "ATTEL" in disc

    market_ranks = _market_rank_map(horses)
    modele_ranks = _modele_rank_map(horses)
    cap = OUTSIDER_CAP.get(ticket, 1)

    # Index par tranche
    by_tr: Dict[str, List[Any]] = {g: [] for g in GROUPES}
    for h in horses:
        tr = _get_tranche(h)
        if tr:
            by_tr[tr].append(h)

    selected: List[Any] = []
    selected_nums: set = set()
    composition = {g: 0 for g in GROUPES}
    flags: List[str] = []
    n_outsiders = 0

    def _add(h: Any, force: bool = False) -> bool:
        nonlocal n_outsiders
        num = getattr(getattr(h, "cheval", None), "numero", None)
        if num is None or num in selected_nums:
            return False
        is_out = _is_outsider(h, market_ranks)
        if is_out and not force:
            if n_outsiders >= cap:
                return False
        selected.append(h)
        selected_nums.add(num)
        tr = _get_tranche(h)
        if tr:
            composition[tr] = composition.get(tr, 0) + 1
        if is_out:
            n_outsiders += 1
        return True

    # --- Cas spécial C : ancrage marché ---
    if ticket == "C":
        # Top 8 par cote
        ordered = sorted(
            horses,
            key=lambda h: _safe_float(
                getattr(getattr(h, "cheval", None), "cote_avant_course", None)
                or getattr(getattr(h, "cheval", None), "cote_matin", None),
                99.0,
            ),
        )
        top8 = ordered[:size]
        for h in top8:
            _add(h, force=True)

        # min1 : tant qu'une tranche présente dans le champ manque, échanger un cheval. v1.29.74.7 : on ne retire JAMAIS le seul cheval
        # d'une tranche (un échange pouvait supprimer le cheval injecté par l'échange précédent, ou l'unique représentant d'une autre
        # tranche) ; on retire le plus mal coté du marché parmi les tranches qui comptent au moins 2 chevaux.
        _tentees = set()
        for _ in range(len(GROUPES) * 2):
            manquantes = [tr for tr in GROUPES if composition.get(tr, 0) == 0 and by_tr.get(tr) and tr not in _tentees]
            if not manquantes:
                break
            tr = manquantes[0]
            _tentees.add(tr)
            bests = select_best_in_tranche(by_tr[tr], "C", tr, n, modele_ranks, k=1, is_trot=is_trot)
            removables = [h_ for h_ in selected if composition.get(_get_tranche(h_) or "", 0) > 1]
            if not bests or not removables:
                flags.append(f"C_MIN1_{tr}_IMPOSSIBLE")
                continue
            candidate = bests[0]
            worst = max(removables, key=lambda h_: market_ranks.get(getattr(getattr(h_, "cheval", None), "numero", None), 99))
            wnum = getattr(getattr(worst, "cheval", None), "numero", None)
            selected.remove(worst)
            selected_nums.discard(wnum)
            wtr = _get_tranche(worst)
            if wtr:
                composition[wtr] = max(0, composition.get(wtr, 1) - 1)
            flags.append(f"C_SWAP_MIN1_{tr}")
            _add(candidate, force=True)

        # v1.29.74.4 : plafond de rang marché 8 LEVÉ pour C. Un cheval de n'importe quel rang (outsider, longshot) entre dans le ticket
        # s'il AMÉLIORE la couverture du top 5, c.-à-d. si sa P(Top 5) est strictement supérieure à celle du membre qu'il remplace ;
        # le minimum par tranche (un cheval en T1, T2, T3, T4 quand elles existent) n'est jamais cassé. Coupe-circuit :
        # VANTAGE_C_COUVERTURE_TOP5=0 (ou flag c_couverture_top5_outsiders à False) → ancrage marché + min1 seulement.
        if _c_couverture_top5_active():
            try:
                from app.engine.ticket_quotas import blend_probabilities
                _pis = blend_probabilities(horses)
                _num = lambda h_: getattr(getattr(h_, "cheval", None), "numero", None)  # noqa: E731
                pi_num = {_num(h_): float(_pis[i_]) for i_, h_ in enumerate(horses) if _num(h_) is not None and i_ < len(_pis)}
                for _ in range(len(horses)):
                    pool = [h_ for h_ in horses if _num(h_) in pi_num and _num(h_) not in selected_nums]
                    removables = [h_ for h_ in selected if _num(h_) in pi_num
                                  and (_get_tranche(h_) is None or composition.get(_get_tranche(h_), 0) > 1)]
                    if not pool or not removables:
                        break
                    cand = max(pool, key=lambda h_: (pi_num[_num(h_)], -market_ranks.get(_num(h_), 99)))
                    worst = min(removables, key=lambda h_: (pi_num[_num(h_)], -market_ranks.get(_num(h_), 99)))
                    if pi_num[_num(cand)] <= pi_num[_num(worst)] + _c_gain_min():     # v1.29.74.8 : gain minimal (anti-bruit)
                        break
                    wtr, ctr = _get_tranche(worst), _get_tranche(cand)
                    selected[selected.index(worst)] = cand
                    selected_nums.discard(_num(worst))
                    selected_nums.add(_num(cand))
                    if wtr:
                        composition[wtr] = max(0, composition.get(wtr, 1) - 1)
                    if ctr:
                        composition[ctr] = composition.get(ctr, 0) + 1
                    if _is_outsider(worst, market_ranks):
                        n_outsiders = max(0, n_outsiders - 1)
                    if _is_outsider(cand, market_ranks):
                        n_outsiders += 1
                    flags.append(f"C_COUVERTURE_TOP5_{_num(cand)}")
            except Exception:  # noqa: BLE001 -- jamais bloquant : on garde l'ancrage marché + min1
                flags.append("C_COUVERTURE_TOP5_INDISPONIBLE")
        return {
            "selection": selected[:size],
            "composition": composition,
            "flags": flags,
            "n_outsiders": n_outsiders,
            "ticket": ticket,
            "method": "market_anchor_min1",
            "regle": C_REGLE_TEXTE,
        }

    # --- A et B : min1 puis complément par score ---
    # 1) min1
    for tr in GROUPES:
        if not by_tr.get(tr):
            continue
        bests = select_best_in_tranche(
            by_tr[tr], ticket, tr, n, modele_ranks, k=1, is_trot=is_trot,
            already_selected=selected_nums,
        )
        if bests:
            # v1.29.74.5 (Golden 26/11/2026) : le minimum d'1 cheval par tranche (T4 = T4a ∪ T4b) est GARANTI pour A, B et C. Il n'est plus
            # sauté pour T4 quand le plafond d'outsiders est atteint (ancien flag A_T4_SKIPPED_QUALITY_OR_CAP) : le plafond ne régit que le
            # complément ci-dessous.
            _hors_plafond = _is_outsider(bests[0], market_ranks) and n_outsiders >= cap
            ok = _add(bests[0], force=True)
            if ok and _hors_plafond:
                flags.append(f"{ticket}_MIN1_{tr}_HORS_PLAFOND_OUTSIDERS")
            elif not ok:
                flags.append(f"{ticket}_MIN1_{tr}_BLOCKED")

    # 2) Compléter jusqu'à size
    # On score tous les restants avec leur score intra-tranche propre
    remaining_scored: List[Tuple[float, Any]] = []
    for h in horses:
        num = getattr(getattr(h, "cheval", None), "numero", None)
        if num in selected_nums:
            continue
        tr = _get_tranche(h) or "T3"
        s = score_intra_tranche(h, ticket, tr, n, modele_ranks, is_trot)
        remaining_scored.append((s, h))
    remaining_scored.sort(key=lambda x: -x[0])

    # v1.29.74.8 : B -- plancher de probabilité absolue : un cheval dont P(Top 5) < 0,10 n'entre pas dans le complément « value »
    # (il reste éligible en dernier recours si le ticket ne peut pas être rempli autrement).
    if ticket == "B":
        try:
            from app.engine.ticket_quotas import blend_probabilities
            _pis = blend_probabilities(horses)
            _pi_by = {getattr(getattr(h_, "cheval", None), "numero", None): float(_pis[i_]) for i_, h_ in enumerate(horses) if i_ < len(_pis)}
            _plancher = float(os.environ.get("VANTAGE_B_PLANCHER_PI", "0.10"))
            _ok = [(s_, h_) for s_, h_ in remaining_scored if _pi_by.get(getattr(getattr(h_, "cheval", None), "numero", None), 1.0) >= _plancher]
            _ko = [(s_, h_) for s_, h_ in remaining_scored if (s_, h_) not in _ok]
            remaining_scored = _ok + _ko
        except Exception:  # noqa: BLE001
            pass

    for s, h in remaining_scored:
        if len(selected) >= size:
            break
        _add(h)

    # Sécurité : si toujours < size, relâcher le cap outsiders
    if len(selected) < size:
        flags.append(f"{ticket}_RELAX_OUTSIDER_CAP")
        for s, h in remaining_scored:
            if len(selected) >= size:
                break
            num = getattr(getattr(h, "cheval", None), "numero", None)
            if num not in selected_nums:
                _add(h, force=True)

    return {
        "selection": selected[:size],
        "composition": composition,
        "flags": flags,
        "n_outsiders": n_outsiders,
        "ticket": ticket,
        "method": "calibrated_intra_tranche",
        **({"regle": b_regle_texte()} if ticket == "B" else {}),
    }


def build_selection_abc(
    horses: Sequence[Any],
    size: int = 8,
    discipline: Any = None,
) -> Dict[str, Dict[str, Any]]:
    """Construit les trois tickets A, B, C en une passe."""
    return {
        "A": build_selection_for_ticket(horses, "A", size=size, discipline=discipline),
        "B": build_selection_for_ticket(horses, "B", size=size, discipline=discipline),
        "C": build_selection_for_ticket(horses, "C", size=size, discipline=discipline),
    }
