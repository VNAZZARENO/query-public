"""Une fonction pure pandas par type de bloc. Aucune entrée/sortie réseau ici."""
from __future__ import annotations

import pandas as pd

from .expr import ExprError, evaluate
from .schema import ComputeStep, FilterStep, GroupStep, JoinStep, LimitStep, SelectStep, SortStep, TotalStep, WindowStep


class StepError(ValueError):
    pass


def _need(df: pd.DataFrame, *cols: str) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise StepError("colonne absente : " + ", ".join(f"« {c} »" for c in missing))


def _coerce(series: pd.Series, value):
    """Aligne la valeur d'une clause sur le type de la colonne (« 1 » → 1.0 sur un float)."""
    if pd.api.types.is_numeric_dtype(series):
        try:
            return [float(v) for v in value] if isinstance(value, (list, tuple)) else float(value)
        except (TypeError, ValueError) as e:
            raise StepError(f"valeur non numérique pour « {series.name} » : {value!r}") from e
    return value


def apply_filter(df: pd.DataFrame, step: FilterStep) -> pd.DataFrame:
    mask = pd.Series(True, index=df.index)
    for cl in step.where:
        _need(df, cl.col)
        s = df[cl.col]
        if cl.op == "is_null":
            m = s.isna()
        elif cl.op == "not_null":
            m = s.notna()
        elif cl.op == "contains":
            m = s.astype("string").str.contains(str(cl.value), case=False, regex=False).fillna(False)
        elif cl.op in ("in", "not_in"):
            vals = cl.value if isinstance(cl.value, (list, tuple)) else [cl.value]
            m = s.isin(_coerce(s, list(vals)))
            if cl.op == "not_in":
                m = ~m
        else:
            v = _coerce(s, cl.value)
            m = {"==": s == v, "!=": s != v, ">": s > v, ">=": s >= v, "<": s < v, "<=": s <= v}[cl.op]
        mask &= m.fillna(False).astype(bool)
    return df[mask]


def apply_select(df: pd.DataFrame, step: SelectStep) -> pd.DataFrame:
    if step.cols:
        _need(df, *step.cols)
        df = df[list(step.cols)]
    return df.rename(columns=step.rename) if step.rename else df


def apply_compute(df: pd.DataFrame, step: ComputeStep) -> pd.DataFrame:
    try:
        series = evaluate(step.expr, df)
    except ExprError as e:
        raise StepError(f"expression « {step.expr} » : {e}") from e
    return df.assign(**{step.as_: series})


def apply_sort(df: pd.DataFrame, step: SortStep) -> pd.DataFrame:
    _need(df, *(k.col for k in step.by))
    return df.sort_values([k.col for k in step.by], ascending=[not k.desc for k in step.by],
                          na_position="last", kind="mergesort")


def apply_limit(df: pd.DataFrame, step: LimitStep) -> pd.DataFrame:
    return df.head(step.n)


def apply_group(df: pd.DataFrame, step: GroupStep) -> pd.DataFrame:
    _need(df, *step.by, *(a.col for a in step.aggs))
    if step.by:
        g = df.groupby(step.by, dropna=False, sort=True)
        out = pd.DataFrame({a.out: g[a.col].agg(a.fn) for a in step.aggs}).reset_index()
    else:
        out = pd.DataFrame({a.out: [df[a.col].agg(a.fn)] for a in step.aggs})
    for a in step.aggs:
        if a.fn in ("count", "nunique"):
            out[a.out] = out[a.out].astype("int64")
    return out


def apply_window(df: pd.DataFrame, step: WindowStep) -> pd.DataFrame:
    """« part » : valeur / total du groupe, en % (total nul = vide). « rang » : 1, 2, 3… dans le groupe, sans
    ex æquo (à égalité, l'ordre des lignes départage), pour qu'un filtre « rang ≤ 10 » rende exactement dix lignes."""
    _need(df, step.col, *step.by)
    s = df[step.col]
    if not pd.api.types.is_numeric_dtype(s):
        raise StepError(f"« {step.col} » n'est pas numérique")
    g = s.groupby([df[c] for c in step.by], dropna=False) if step.by else None
    if step.fn == "part":
        total = g.transform("sum") if g is not None else pd.Series(s.sum(), index=df.index)
        out = (s / total.where(total != 0) * 100).astype("float64")
    else:
        rank = (g if g is not None else s).rank(method="first", ascending=not step.desc)
        out = rank.astype("Int64")
    return df.assign(**{step.as_: out})


def apply_total(df: pd.DataFrame, step: TotalStep) -> pd.DataFrame:
    _need(df, *step.cols, *step.labels)
    if df.empty:
        return df
    corps, ligne = df.copy(), {}
    for c in corps.columns:
        v = pd.to_numeric(corps[c], errors="coerce").sum(min_count=1) if c in step.cols else step.labels.get(c)
        v = None if v is None or pd.isna(v) else v
        if v is None and corps[c].dtype.kind in "iub" and not pd.api.types.is_extension_array_dtype(corps[c].dtype):
            corps[c] = corps[c].astype("boolean" if corps[c].dtype.kind == "b" else "Int64")     # vide admis
        ligne[c] = pd.Series([v], dtype=corps[c].dtype)
    return pd.concat([corps, pd.DataFrame(ligne)], ignore_index=True)


def apply_join(left: pd.DataFrame, right: pd.DataFrame, step: JoinStep) -> pd.DataFrame:
    _need(left, *(k.left for k in step.on))
    _need(right, *(k.right for k in step.on))
    right_keys = [k.right for k in step.on]
    collisions = {c: f"{c}_droite" for c in right.columns if c in left.columns and c not in right_keys}
    right = right.rename(columns=collisions)
    out = left.merge(right, how=step.how, left_on=[k.left for k in step.on], right_on=right_keys, suffixes=("", "_droite"))
    if step.how == "outer":        # lignes présentes à droite seulement : la clé de gauche reprend celle de droite
        for k in step.on:
            if k.left != k.right and k.right in out.columns:
                out[k.left] = out[k.left].combine_first(out[k.right])
    return out.drop(columns=[k for k in right_keys if k not in left.columns], errors="ignore")


def apply_step(df: pd.DataFrame, step, right: pd.DataFrame | None = None) -> pd.DataFrame:
    if step.type == "join":
        if right is None:
            raise StepError("jointure sans partie droite")
        return apply_join(df, right, step)
    fn = {"filter": apply_filter, "select": apply_select, "compute": apply_compute,
          "sort": apply_sort, "limit": apply_limit, "group": apply_group, "window": apply_window, "total": apply_total}[step.type]
    return fn(df, step)
