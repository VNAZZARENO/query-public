"""Expressions arithmétiques du bloc compute.

Grammaire :  expr := term (('+'|'-') term)* ; term := unary (('*'|'/') unary)* ;
             unary := '-' unary | atom ; atom := NUMBER | IDENT | FUNC '(' expr (',' expr)* ')' | '(' expr ')'
Fonctions : abs(x), min(a, b), max(a, b), round(x, n), nz(x) (valeur vide comptée 0). Aucun autre identifiant, aucun opérateur de plus :
tout ce qui n'est pas dans la grammaire est refusé. Pas d'eval.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd


class ExprError(ValueError):
    pass


FUNCS = ("abs", "min", "max", "round", "nz")
_REFUSED = "%^<>=!"   # opérateurs fréquents hors grammaire : message dédié qui renvoie au guide
_TOKEN = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][+-]?\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|([-+*/(),]))")


def _tokenize(expr: str) -> list[tuple[str, str]]:
    pos, out = 0, []
    expr = expr.strip()
    while pos < len(expr):
        m = _TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            while expr[pos].isspace():
                pos += 1
            if expr[pos] in _REFUSED:
                raise ExprError(f"« {expr[pos]} » non accepté : voir le guide des expressions")
            raise ExprError(f"caractère inattendu à la position {pos} : {expr[pos]!r}")
        num, ident, op = m.groups()
        out.append(("num", num) if num else ("ident", ident) if ident else ("op", op))
        pos = m.end()
    return out


def referenced_columns(expr: str) -> list[str]:
    """Colonnes citées ; un nom suivi de « ( » est un appel de fonction, pas une colonne."""
    seen, out = set(), []
    toks = _tokenize(expr)
    for k, (kind, val) in enumerate(toks):
        called = k + 1 < len(toks) and toks[k + 1] == ("op", "(")
        if kind == "ident" and val not in FUNCS and not called and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def check_syntax(expr: str) -> None:
    """Vérifie la grammaire sans données (validation de l'éditeur) : colonnes citées supposées numériques."""
    evaluate(expr, pd.DataFrame({n: pd.Series(dtype="float64") for n in referenced_columns(expr)}))


class _Parser:
    def __init__(self, tokens, df: pd.DataFrame):
        self.toks, self.i, self.df = tokens, 0, df

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self, kind=None, val=None):
        k, v = self.peek()
        if k is None or (kind and k != kind) or (val and v != val):
            raise ExprError(f"attendu {val or kind}, trouvé {v!r}")
        self.i += 1
        return v

    def parse(self):
        r = self.expr()
        if self.peek() == ("op", ","):
            raise ExprError("virgule inattendue : écrivez les décimales avec un point (0.5)")
        if self.peek()[0] is not None:
            raise ExprError(f"reste inattendu : {self.peek()[1]!r}")
        return r

    def expr(self):
        left = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take("op")
            right = self.term()
            left = left + right if op == "+" else left - right
        return left

    def term(self):
        left = self.unary()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take("op")
            right = self.unary()
            if op == "*":
                left = left * right
            else:
                with np.errstate(divide="ignore", invalid="ignore"):
                    left = (left / right).replace([np.inf, -np.inf], np.nan)
        return left

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take("op")
            return -self.unary()
        return self.atom()

    def atom(self):
        k, v = self.peek()
        if k == "num":
            self.take()
            return pd.Series(float(v), index=self.df.index)
        if k == "ident":
            self.take()
            if v in FUNCS:
                self.take("op", "(")
                args = [self.expr()]
                while self.peek() == ("op", ","):
                    self.take("op")
                    args.append(self.expr())
                self.take("op", ")")
                return self.call(v, args)
            if self.peek() == ("op", "(") and v not in self.df.columns:
                raise ExprError(f"fonction inconnue « {v} » : {', '.join(FUNCS)}")
            if v not in self.df.columns:
                raise ExprError(f"colonne inconnue « {v} »")
            s = self.df[v]
            if not pd.api.types.is_numeric_dtype(s):
                raise ExprError(f"« {v} » n'est pas numérique")
            return s.astype("float64")
        if k == "op" and v == "(":
            self.take()
            r = self.expr()
            self.take("op", ")")
            return r
        raise ExprError(f"symbole inattendu : {v!r}")

    def call(self, name, args):
        n = {"abs": 1, "min": 2, "max": 2, "round": 2, "nz": 1}[name]
        if len(args) != n:
            raise ExprError(f"{name} attend {n} argument(s)")
        if name == "abs":
            return args[0].abs()
        if name == "nz":
            return args[0].fillna(0.0)
        if name == "min":
            return pd.concat(args, axis=1).min(axis=1)
        if name == "max":
            return pd.concat(args, axis=1).max(axis=1)
        return args[0].round(int(args[1].iloc[0]) if len(args[1]) else 0)


def evaluate(expr: str, df: pd.DataFrame) -> pd.Series:
    """Évalue `expr` ligne à ligne sur `df` ; lève ExprError pour tout ce qui sort de la grammaire."""
    tokens = _tokenize(expr)
    if not tokens:
        raise ExprError("expression vide")
    return _Parser(tokens, df).parse()
