import re

import pandas as pd
import pytest

from query.expr import ExprError, evaluate, referenced_columns


@pytest.fixture
def df():
    return pd.DataFrame({"a": [1.0, 2.0, 4.0], "b": [2.0, 2.0, 0.0], "t": ["x", "y", "z"]})


def test_arithmetique(df):
    assert evaluate("a + b * 2", df).tolist() == [5.0, 6.0, 4.0]
    assert evaluate("(a + b) * 2", df).tolist() == [6.0, 8.0, 8.0]
    assert evaluate("-a", df).tolist() == [-1.0, -2.0, -4.0]


def test_division_par_zero_donne_nan(df):
    r = evaluate("a / b", df)
    assert r.tolist()[:2] == [0.5, 1.0] and pd.isna(r.iloc[2])


def test_fonctions(df):
    assert evaluate("abs(a - 3)", df).tolist() == [2.0, 1.0, 1.0]
    assert evaluate("max(a, b)", df).tolist() == [2.0, 2.0, 4.0]
    assert evaluate("min(a, 1.5)", df).tolist() == [1.0, 1.5, 1.5]
    assert evaluate("round(a / 3, 2)", df).tolist() == [0.33, 0.67, 1.33]


def test_colonnes_referencees():
    assert referenced_columns("abs(poids - 2) * vl") == ["poids", "vl"]


@pytest.mark.parametrize("bad", ["a +", "a ** 2", "__import__('os')", "a.b", "t + 1", "nope + 1",
                                 "a and b", "a > 1", "'x'", "a[0]", "f(a)"])
def test_expressions_refusees(df, bad):
    with pytest.raises(ExprError):
        evaluate(bad, df)


def test_nz_compte_le_vide_pour_zero():
    import pandas as pd
    from query.expr import evaluate
    df = pd.DataFrame({"a": [1.0, None], "b": [None, 2.0]})
    assert evaluate("nz(a) - nz(b)", df).tolist() == [1.0, -2.0]
    assert evaluate("a - b", df).isna().all()


@pytest.mark.parametrize("expr,msg", [
    ("a * 0,5", "décimales avec un point"),
    ("a % b", "« % » non accepté"),
    ("a ^ 2", "« ^ » non accepté"),
    ("a > 1", "« > » non accepté"),
    ("a = b", "« = » non accepté"),
    ("racine(a)", "fonction inconnue « racine » : abs, min, max, round, nz"),
    ("'x'", "caractère inattendu à la position 0 : \"'\""),
])
def test_messages_d_erreur_guident(df, expr, msg):
    with pytest.raises(ExprError, match=re.escape(msg)):
        evaluate(expr, df)


def test_min_max_ignorent_le_vide():
    df = pd.DataFrame({"a": [None, 1.0], "b": [3.0, None]})
    assert evaluate("min(a, b)", df).tolist() == [3.0, 1.0]
    assert evaluate("max(a, b)", df).tolist() == [3.0, 1.0]
