"""Avoirs clients : retours et remises après vente, déduits ou remboursés."""

from decimal import Decimal

import pytest

from compta_ohada import (AvoirClient, EcritureInvalide, LigneMontant, Reglement,
                          Vente)
from conftest import D, J


def lignes(ecr):
    return [(l["compte"], l["debit"], l["credit"]) for l in ecr["lignes"]]


def soldes(compta, fin="2026-12-31"):
    return {l["compte"]: l["solde_debit"] - l["solde_credit"]
            for l in compta.balance("2026-01-01", fin)["lignes"]}


def _vente_credit(compta, sid="V1", total="1000", tiers="C1"):
    compta.comptabiliser_vente(Vente(sid, J(2026, 3, 1), [LigneMontant(total)],
                                     tiers_ref=tiers, tiers_nom="Awa"))


def test_retour_deduit_de_la_dette_inverse_la_vente_et_la_tva(compta):
    _vente_credit(compta)
    r = compta.comptabiliser_avoir_client(AvoirClient(
        "AV1", J(2026, 3, 5), [LigneMontant("200")], vente_source_id="V1",
        tiers_ref="C1", reference="AV-1"))
    assert lignes(r["avoir"]) == [("4111", D(0), D(200)), ("7011", D("169.49"), D(0)),
                                  ("4431", D("30.51"), D(0))]
    assert r["avoir"]["journal"] == "VT" and r["lettrage"] is None
    s = soldes(compta)
    assert s["4111"] == D(800)
    # Le règlement du reste lettre vente + avoir + règlement ensemble.
    reg = compta.comptabiliser_reglement_client("R1", "2026-03-10", "800",
                                                vente_source_id="V1", tiers_ref="C1")
    assert reg["lettrage"] is not None
    assert compta.lignes_non_lettrees("4111", tiers_ref="C1") == []


def test_retour_rembourse_sur_ticket_paye(compta):
    compta.comptabiliser_vente(Vente("V2", J(2026, 3, 1), [LigneMontant("1000")],
                                     tiers_ref="C2", reglements=[Reglement("1000")]))
    r = compta.comptabiliser_avoir_client(AvoirClient(
        "AV2", J(2026, 3, 2), [LigneMontant("300")], vente_source_id="V2",
        tiers_ref="C2", remboursements=[Reglement("300", compte="552")]))
    [remb] = r["remboursements"]
    assert sorted(lignes(remb)) == [("4111", D(300), D(0)), ("552", D(0), D(300))]
    assert r["lettrage"] is not None
    s = soldes(compta)
    assert s.get("4111", D(0)) == 0 and s["552"] == D(-300)
    assert s["7011"] == D("-593.22")       # 847,46 − 254,24
    assert compta.lignes_non_lettrees("4111", tiers_ref="C2") == []


def test_remise_apres_vente_au_7019(compta):
    _vente_credit(compta, "V3", "1180", "C3")
    r = compta.comptabiliser_avoir_client(AvoirClient(
        "AV3", J(2026, 3, 3), [LigneMontant("118")], nature="remise",
        vente_source_id="V3", tiers_ref="C3"))
    assert ("7019", D(100), D(0)) in lignes(r["avoir"])
    assert ("4431", D(18), D(0)) in lignes(r["avoir"])


def test_tva_de_l_avoir_reduit_la_declaration(compta):
    _vente_credit(compta, "V4", "1180", "C4")
    compta.comptabiliser_avoir_client(AvoirClient(
        "AV4", J(2026, 3, 4), [LigneMontant("118")], vente_source_id="V4",
        tiers_ref="C4"))
    d = compta.declaration_tva("2026-03-01", "2026-03-31")
    assert d["tva_collectee"] == D(162)            # 180 − 18
    [det] = d["detail"]
    assert det["base"] == D(900) and det["tva"] == D(162)


def test_avoir_idempotent_et_contrepassable(compta):
    _vente_credit(compta, "V5", "1000", "C5")
    a = AvoirClient("AV5", J(2026, 3, 5), [LigneMontant("100")],
                    vente_source_id="V5", tiers_ref="C5",
                    remboursements=[Reglement("100")])
    r1 = compta.comptabiliser_avoir_client(a)
    r2 = compta.comptabiliser_avoir_client(a)
    assert r1["avoir"]["id"] == r2["avoir"]["id"]
    assert r1["remboursements"][0]["id"] == r2["remboursements"][0]["id"]
    inverses = compta.annuler_source("avoir", "AV5", date_ecriture="2026-03-06")
    inverses += compta.annuler_source("avoir.reglement", "AV5#R1",
                                      date_ecriture="2026-03-06")
    assert len(inverses) == 2
    assert soldes(compta)["4111"] == D(1000)


@pytest.mark.parametrize("avoir, motif", [
    (AvoirClient("X", J(2026, 3, 5), [LigneMontant("100")], nature="geste"), "Nature"),
    (AvoirClient("X", J(2026, 3, 5), [LigneMontant("100")],
                 remboursements=[Reglement("150")]), "supérieurs"),
    (AvoirClient("X", J(2026, 3, 5), []), "sans ligne"),
])
def test_avoirs_invalides(compta, avoir, motif):
    with pytest.raises(EcritureInvalide, match=motif):
        compta.comptabiliser_avoir_client(avoir)
