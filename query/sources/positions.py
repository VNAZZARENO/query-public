"""Sources positions et cash : PortfolioService (:5002), pièce dépositaire du jour."""
from __future__ import annotations

import pandas as pd

from ..catalog import Column, Param, Source, register
from ..provenance import Provenance, SourceError, now_iso, resolve_date
from . import common

_POS_MAP = {
    "Date": "date", "ISIN": "isin", "Bloomberg Code Clean": "ticker", "Instr_long_name": "nom",
    "Asset_Type": "asset_type", "Currency": "devise", "Geo_sect_code": "pays", "Eco_sect_code": "secteur_code",
    "Quantity": "quantite", "Price": "prix", "Market_Value_Incl_Accrued_EUR": "valeur_eur",
    "Weight_Net_Assets_%": "poids", "Notation_Retenue": "notation",
}
_CASH_MAP = {"Date": "date", "Account_Name": "compte", "Account_Type": "type_compte", "Currency": "devise",
             "Market_Value": "valeur", "NAV_Percentage": "poids"}
_NUM = {"quantite", "prix", "valeur_eur", "poids", "valeur"}


def _frame(rows: list[dict], mapping: dict[str, str], fonds: str) -> pd.DataFrame:
    df = pd.DataFrame([{out: r.get(src) for src, out in mapping.items()} for r in rows],
                      columns=list(mapping.values()))
    df.insert(0, "fonds", fonds)
    for c in df.columns:
        if c in _NUM:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        else:
            df[c] = df[c].astype("string")
    return df


def _served_date(fonds: str, as_of: str | None) -> tuple[str, str | None]:
    served, warn = resolve_date(as_of, common.fund_dates(fonds))
    if served is None:
        raise SourceError(common.SERVICE_LABELS["portfolios"], f"{common.base_url('portfolios')}/api/funds", 404,
                          warn or "aucune date disponible")
    return served, warn


def _fetch(source: str, path_suffix: str, rows_key: str, mapping: dict[str, str], params: dict, as_of: str | None):
    fonds = str(params["fonds"]).upper()
    requested = common.as_of_or_none(as_of)
    served, warn = _served_date(fonds, requested)
    path = f"/api/fund/{fonds}/{path_suffix}"
    data = common.get_json("portfolios", path, {"date": served})
    df = _frame(data.get(rows_key) or [], mapping, fonds)
    prov = Provenance(source, common.SERVICE_LABELS["portfolios"], f"{common.base_url('portfolios')}{path}?date={served}",
                      requested, served, now_iso(), len(df), warnings=[warn] if warn else [])
    return df, prov


def fetch_positions(params: dict, as_of: str | None):
    return _fetch("positions", "holdings", "holdings", _POS_MAP, params, as_of)


def fetch_cash(params: dict, as_of: str | None):
    return _fetch("cash", "cash", "cash_holdings", _CASH_MAP, params, as_of)


_FONDS = Param("fonds", "str", True, "code du fonds Acme AM (FUND_A, FUND_B, FUND_C, FUND_D, FUND_E, FUND_I, FUND_F, FUND_G, FUND_H)", values="fonds",
               dimension="fonds", all_values=common.fund_codes)

register(Source(
    id="positions", label="Positions", service="PortfolioService",
    desc="Lignes d'un ou plusieurs fonds à la date d'arrêté (pièce dépositaire) : poids, valeur, quantité, identifiants.",
    params=(_FONDS,),
    columns=(
        Column("fonds", "str", "code du fonds"), Column("date", "date", "date de la pièce dépositaire servie"),
        Column("isin", "str", "ISIN"), Column("ticker", "str", "code Bloomberg"), Column("nom", "str", "libellé"),
        Column("asset_type", "str", "Equity, Bond, Fund…"), Column("devise", "str", "devise de cotation"),
        Column("pays", "str", "code pays dépositaire"), Column("secteur_code", "str", "code secteur FTSE ICB brut"),
        Column("quantite", "float", "quantité"), Column("prix", "float", "prix en devise"),
        Column("valeur_eur", "float", "valeur de marché EUR, coupons courus inclus"),
        Column("poids", "float", "poids en % de l'actif net"), Column("notation", "str", "notation retenue (obligations)"),
    ),
    fetch=fetch_positions, snapshot=True,
))

register(Source(
    id="cash", label="Trésorerie", service="PortfolioService",
    desc="Comptes de trésorerie d'un ou plusieurs fonds à la date d'arrêté : valeur et poids par compte et devise.",
    params=(_FONDS,),
    columns=(
        Column("fonds", "str", "code du fonds"), Column("date", "date", "date servie"),
        Column("compte", "str", "nom du compte"), Column("type_compte", "str", "Bank Account, Management Fee…"),
        Column("devise", "str", "devise"), Column("valeur", "float", "solde"), Column("poids", "float", "% de l'actif net"),
    ),
    fetch=fetch_cash, snapshot=True,
))
