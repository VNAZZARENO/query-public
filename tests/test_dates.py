import datetime as dt

import pytest

from query import dates

REF = dt.date(2026, 11, 10)


@pytest.mark.parametrize("expr, attendu", [
    ("debut_annee", "2026-01-01"), ("fin_annee_precedente", "2025-12-31"),
    ("debut_trimestre", "2026-10-01"), ("fin_trimestre_precedent", "2026-09-30"),
    ("debut_mois", "2026-11-01"), ("fin_mois_precedent", "2026-10-31"),
    ("-30j", "2026-10-11"), ("-3m", "2026-08-10"), ("-1a", "2025-11-10"),
    ("2026-06-30", "2026-06-30"),
])
def test_resolution(expr, attendu):
    assert dates.resolve(expr, REF) == attendu


def test_decalage_en_mois_borne_a_la_fin_de_mois():
    assert dates.resolve("-1m", dt.date(2026, 3, 31)) == "2026-02-28"
    assert dates.resolve("-1a", dt.date(2024, 2, 29)) == "2023-02-28"
    assert dates.resolve("fin_trimestre_precedent", dt.date(2026, 2, 15)) == "2025-12-31"


def test_expression_inconnue_refusee():
    with pytest.raises(ValueError, match="date invalide « hier »"):
        dates.resolve("hier", REF)
    assert not dates.is_date_expr("31/10/2026") and not dates.is_date_expr("2026-13-40")
    assert dates.is_date_expr("-12m") and dates.is_date_expr("2026-10-31") and dates.is_relative("debut_mois")


def test_reference_arrete_fixe_ou_aujourdhui():
    assert dates.reference("latest", REF) == REF
    assert dates.reference("2026-06-30", REF) == dt.date(2026, 6, 30)
    assert dates.reference("fin_mois_precedent", REF) == dt.date(2026, 10, 31)
    assert dates.resolve_as_of("latest", REF) == "latest" and dates.resolve_as_of("fin_mois_precedent", REF) == "2026-10-31"


def test_libelles():
    assert dates.label("fin_mois_precedent") == "fin du mois précédent"
    assert dates.label("-30j") == "il y a 30 jours" and dates.label("-3m") == "il y a 3 mois" and dates.label("-1a") == "il y a 1 an"


def test_serie_mensuelle_fins_de_mois_puis_la_fin():
    assert dates.series(dt.date(2026, 8, 15), dt.date(2026, 11, 10), "mois") == ["2026-08-31", "2026-09-30", "2026-10-31", "2026-11-10"]
    assert dates.series(dt.date(2025, 12, 31), dt.date(2026, 2, 28), "mois") == ["2025-12-31", "2026-01-31", "2026-02-28"]


def test_serie_trimestrielle_et_hebdomadaire():
    assert dates.series(dt.date(2025, 12, 1), dt.date(2026, 7, 4), "trimestre") == ["2025-12-31", "2026-03-31", "2026-06-30", "2026-07-04"]
    # vendredis : le 6 nov. 2026 est un vendredi
    assert dates.series(dt.date(2026, 10, 26), dt.date(2026, 11, 10), "semaine") == ["2026-10-30", "2026-11-06", "2026-11-10"]


def test_serie_sans_fin_de_periode_garde_la_date_de_fin():
    assert dates.series(dt.date(2026, 11, 2), dt.date(2026, 11, 10), "mois") == ["2026-11-10"]


def test_serie_vide_refusee():
    with pytest.raises(ValueError, match="série d'arrêtés vide"):
        dates.series(dt.date(2026, 11, 10), dt.date(2026, 1, 1), "mois")
