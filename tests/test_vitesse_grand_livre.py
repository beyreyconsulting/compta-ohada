"""Le travail d'un règlement ne grandit pas avec la base.

On ne chronomètre rien : sur SQLite on compte les INSTRUCTIONS exécutées par
le moteur, et on lit le plan de chaque requête. Un poste ne lance jamais
ANALYZE : sans statistiques, SQLite choisit parfois un index sur le seul
tenant ou le seul compte, et relit alors toute la clinique à chaque règlement.
"""

import uuid
from datetime import date

import pytest
from conftest import D
from sqlalchemy import create_engine, event, insert, select, text, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from compta_ohada import (AvoirClient, Comptabilite, Compte, Ecriture, Exercice,
                          Journal, Lettrage, LigneEcriture, LigneLettrage,
                          LigneMontant, Reglement, Vente, creer_schema)
from compta_ohada.socle import utc_now

J = date(2026, 7, 1)
TIERS = "PAT-1"


def _remplir(engine, tenant: str, n: int) -> None:
    """``n`` ventes réglées et lettrées, insérées en masse, chacune à son client."""
    with engine.begin() as cx:
        journaux = dict(cx.execute(select(Journal.code, Journal.id).where(
            Journal.tenant_id == tenant)).all())
        comptes = dict(cx.execute(select(Compte.numero, Compte.id).where(
            Compte.tenant_id == tenant)).all())
        exercice = cx.scalar(select(Exercice.id).where(Exercice.tenant_id == tenant))
        commun = {"tenant_id": tenant, "is_synced": True, "updated_at": utc_now()}
        lots = {Ecriture: [], LigneEcriture: [], Lettrage: [], LigneLettrage: []}

        def ajouter(modele, **valeurs) -> str:
            valeurs["id"] = str(uuid.uuid4())
            lots[modele].append(commun | valeurs)
            return valeurs["id"]

        for i in range(n):
            lettrage = ajouter(Lettrage, code=f"M-{i}", compte_numero="4111",
                               tiers_ref=f"MASSE-{i}")
            for journal, source, sid, lie, debit, credit in (
                    ("VT", "vente", f"MV{i}", None, "4111", "7011"),
                    ("CA", "vente.reglement", f"MR{i}", f"MV{i}", "5711", "4111")):
                ecriture = ajouter(
                    Ecriture, journal_id=journaux[journal], journal_code=journal,
                    exercice_id=exercice, date_ecriture=J, libelle="masse",
                    statut="VALIDEE", type_ecriture="NORMALE", source_type=source,
                    source_id=sid, document_lie=lie, total=D(50), poste="MASSE",
                    sequence=i + 1, numero=f"{journal}-{i}")
                for compte, d, c in ((debit, 50, 0), (credit, 0, 50)):
                    client = compte == "4111"
                    ligne = ajouter(
                        LigneEcriture, ecriture_id=ecriture, ordre=1,
                        compte_id=comptes[compte], compte_numero=compte,
                        libelle="masse", debit=D(d), credit=D(c),
                        tiers_ref=f"MASSE-{i}" if client else None)
                    if client:
                        ajouter(LigneLettrage, lettrage_id=lettrage, ligne_id=ligne)
        for modele, lignes in lots.items():
            cx.execute(insert(modele), lignes)


def _reordonner_index(engine, inverse: bool) -> None:
    """SQLAlchemy crée les index dans un ordre qui varie d'un lancement à
    l'autre, et SQLite s'en sert pour départager : on fixe cet ordre."""
    with engine.begin() as cx:
        index = cx.execute(text(
            "SELECT name, sql FROM sqlite_master WHERE type = 'index' "
            "AND sql IS NOT NULL ORDER BY name")).all()
        for nom, sql in (reversed(index) if inverse else index):
            cx.execute(text(f"DROP INDEX {nom}"))
            cx.execute(text(sql))


def _base(n: int, etat: str) -> Comptabilite:
    # En mémoire : les plans sont les mêmes, et rien ne s'écrit sur le disque.
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    creer_schema(engine)
    _reordonner_index(engine, inverse=etat == "index_inverses")
    c = Comptabilite(engine, "T", poste="P1")
    c.initialiser(exercice=2026)
    _remplir(engine, "T", n)
    if etat == "analysee":
        with engine.begin() as cx:
            cx.execute(text("ANALYZE"))
    return c


def _vente(sid: str, montant=100, **kw) -> Vente:
    return Vente(sid, J, [LigneMontant(montant)], tiers_ref=TIERS, **kw)


# Les gestes du quotidien : chacun reçoit un identifiant de document neuf.
def _regler(c, d):
    c.comptabiliser_reglement_client(f"{d}-r", J, 100, vente_source_id=d,
                                     tiers_ref=TIERS)


def _regler_partiel(c, d):
    c.comptabiliser_reglement_client(f"{d}-r", J, 40, vente_source_id=d,
                                     tiers_ref=TIERS)


def _avoir(c, d):
    c.comptabiliser_avoir_client(AvoirClient(
        f"{d}-a", J, [LigneMontant(100)], tiers_ref=TIERS, vente_source_id=d))


def _annuler(c, d):
    c.annuler_source("vente", d, date_ecriture=J)


def _regler_en_devise(c, d):
    c.comptabiliser_vente(_vente(f"{d}-eur", devise="EUR", reglements=[
        Reglement(60, "5211")]))
    c.comptabiliser_reglement_client(f"{d}-r", J, 40, vente_source_id=f"{d}-eur",
                                     tiers_ref=TIERS, compte="5211", devise="EUR")


GESTES = [_regler, _regler_partiel, _avoir, _annuler, _regler_en_devise]


def _instructions(c, geste) -> int:
    """Instructions SQLite exécutées par un geste (par paquets de 100)."""
    c.comptabiliser_vente(_vente("DOC"))
    compteur = [0]

    def _tic():
        compteur[0] += 1
        return 0

    @event.listens_for(c.engine, "before_cursor_execute")
    def _brancher(cx, *_):
        cx.connection.driver_connection.set_progress_handler(_tic, 100)

    geste(c, "DOC")
    event.remove(c.engine, "before_cursor_execute", _brancher)
    return compteur[0]


@pytest.mark.parametrize("etat", ["brute", "index_inverses", "analysee"])
@pytest.mark.parametrize("geste", GESTES, ids=lambda g: g.__name__.strip("_"))
def test_le_travail_ne_grandit_pas_avec_la_base(geste, etat):
    petite = _instructions(_base(50, etat), geste)
    grande = _instructions(_base(1000, etat), geste)
    # Base 20 fois plus grosse : on tolère un peu (profondeur des index).
    assert grande <= petite * 1.5 + 5, (petite, grande)


# ---------------------------------------------------------------------------
# Une cause, un test : le plan de la requête
# ---------------------------------------------------------------------------

def _plans(c, action) -> list[str]:
    """Étapes de lecture de toutes les requêtes SELECT lancées par ``action``."""
    requetes = []

    @event.listens_for(c.engine, "before_cursor_execute")
    def _noter(cx, cur, sql, params, *_):
        if sql.startswith("SELECT"):
            requetes.append((sql, params))

    action()
    event.remove(c.engine, "before_cursor_execute", _noter)
    with c.engine.connect() as cx:
        return [etape[3] for sql, params in requetes
                for etape in cx.exec_driver_sql("EXPLAIN QUERY PLAN " + sql, params)]


@pytest.fixture(params=["brute", "index_inverses", "analysee"])
def base(request):
    c = _base(50, request.param)
    c.comptabiliser_vente(_vente("DOC"))
    return c


def test_cause_1_les_lettrages_ne_sont_jamais_tous_relus(base):
    etapes = [e for e in _plans(base, lambda: _regler_partiel(base, "DOC"))
              if "compta_lignes_lettrage" in e or "anon" in e]
    assert etapes
    assert all("ix_compta_lignes_lettrage_ligne_id (ligne_id=?)" in e
               for e in etapes), etapes


def test_cause_2_on_part_du_document_jamais_du_compte(base):
    etapes = _plans(base, lambda: _regler_partiel(base, "DOC"))
    assert any("ix_compta_ecritures_source "
               "(tenant_id=? AND source_type=? AND source_id=?)" in e for e in etapes)
    assert not [e for e in etapes if "ix_compta_lignes_tenant_compte" in e], etapes


def test_cause_3_la_contrepassation_se_cherche_par_son_index(base):
    with base.engine.connect() as cx:
        eid = cx.scalar(select(Ecriture.id).where(Ecriture.source_id == "DOC"))

    def _chercher():
        with Session(base.engine) as s:
            assert base._est_contrepassee(s, eid) is False

    etapes = _plans(base, _chercher)
    assert etapes == ["SEARCH compta_ecritures USING COVERING INDEX "
                      "ix_compta_ecritures_contrepasse_id "
                      "(contrepasse_id>? AND contrepasse_id<?)"]


# ---------------------------------------------------------------------------
# Même réponse qu'avant (SQLite ET PostgreSQL)
# ---------------------------------------------------------------------------

def test_lignes_ouvertes_identiques_a_la_definition(compta):
    """Lettrée, délettrée, jamais lettrée : seules les lettrées vivantes sortent."""
    for d in ("SOLDEE", "DELETTREE"):
        compta.comptabiliser_vente(_vente(d))
        r = compta.comptabiliser_reglement_client(
            f"{d}-r", J, 100, vente_source_id=d, tiers_ref=TIERS)
        assert r["lettrage"]
    compta.delettrer(r["lettrage"])
    compta.comptabiliser_vente(_vente("OUVERTE", 70))
    with compta.engine.connect() as cx:
        vivants = set(cx.scalars(select(LigneLettrage.ligne_id).where(
            LigneLettrage.deleted_at.is_(None))))
        attendues = {i for i in cx.scalars(select(LigneEcriture.id).where(
            LigneEcriture.compte_numero == "4111")) if i not in vivants}
    ouvertes = compta.lignes_non_lettrees("4111", tiers_ref=TIERS)
    assert {lg["id"] for lg in ouvertes} == attendues
    assert len(ouvertes) == 3


def test_contrepassation_d_un_autre_tenant_ignoree(compta, engine):
    """La recherche par index ne filtre plus le tenant en SQL : il reste vérifié."""
    autre = Comptabilite(engine, "BOUTIQUE-2", poste="P1")
    autre.initialiser(exercice=2026)
    compta.comptabiliser_vente(_vente("V1"))
    intruse = autre.comptabiliser_vente(_vente("V1"))["facture"]
    with engine.begin() as cx:
        cible = cx.scalar(select(Ecriture.id).where(
            Ecriture.tenant_id == "BOUTIQUE-1", Ecriture.source_id == "V1"))
        cx.execute(update(Ecriture).where(Ecriture.id == intruse["id"])
                   .values(contrepasse_id=cible))
    with Session(engine) as s:
        assert compta._est_contrepassee(s, cible) is False
    with Session(engine) as s:
        assert autre._est_contrepassee(s, cible) is True
