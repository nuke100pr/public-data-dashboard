"""Resolve normalised source names to canonical entity ids (rule R11).

Hierarchical and set-based: states -> districts (within state) -> markets (within district),
commodities -> varieties (within commodity), grades. Unknown names create a *provisional*
entity plus an 'auto' alias; admins can later merge it into the right canonical entity
(aliases are re-pointed, so future loads map correctly).
"""
from __future__ import annotations

from typing import Any

import pandas as pd
import psycopg
from pdd_core.normalise import display_name


def _resolve_flat(conn: psycopg.Connection, names: list[str], *, table: str, id_col: str, alias_table: str,
                  new: list[str]) -> dict[str, int]:
    if not names:
        return {}
    displays = [display_name(n) for n in names]
    created = conn.execute(
        f"""INSERT INTO {table} (name)
            SELECT DISTINCT t.d FROM unnest(%s::text[], %s::text[]) AS t(n, d)
            WHERE NOT EXISTS (SELECT 1 FROM {alias_table} a WHERE a.normalised_name = t.n)
            ON CONFLICT (name) DO NOTHING RETURNING name""", (names, displays)).fetchall()
    new.extend(r["name"] for r in created)
    conn.execute(
        f"""INSERT INTO {alias_table} (normalised_name, {id_col})
            SELECT t.n, e.{id_col} FROM unnest(%s::text[], %s::text[]) AS t(n, d)
            JOIN {table} e ON e.name = t.d
            ON CONFLICT DO NOTHING""", (names, displays))
    rows = conn.execute(f"SELECT normalised_name, {id_col} FROM {alias_table} WHERE normalised_name = ANY(%s)",
                        (names,)).fetchall()
    return {r["normalised_name"]: r[id_col] for r in rows}


def _resolve_scoped(conn: psycopg.Connection, pairs: list[tuple[int, str]], *, table: str, id_col: str,
                    parent_col: str, alias_table: str, new: list[str], has_alias: bool = True) -> dict[tuple[int, str], int]:
    if not pairs:
        return {}
    parents = [p for p, _ in pairs]
    names = [n for _, n in pairs]
    displays = [display_name(n) for n in names]
    if has_alias:
        created = conn.execute(
            f"""INSERT INTO {table} ({parent_col}, name)
                SELECT DISTINCT t.p, t.d FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS t(p, n, d)
                WHERE NOT EXISTS (SELECT 1 FROM {alias_table} a
                                  WHERE a.{parent_col} = t.p AND a.normalised_name = t.n)
                ON CONFLICT ({parent_col}, name) DO NOTHING RETURNING name""",
            (parents, names, displays)).fetchall()
        conn.execute(
            f"""INSERT INTO {alias_table} ({parent_col}, normalised_name, {id_col})
                SELECT t.p, t.n, e.{id_col} FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS t(p, n, d)
                JOIN {table} e ON e.{parent_col} = t.p AND e.name = t.d
                ON CONFLICT DO NOTHING""", (parents, names, displays))
        rows = conn.execute(
            f"""SELECT a.{parent_col} AS p, a.normalised_name AS n, a.{id_col} AS id FROM {alias_table} a
                JOIN unnest(%s::bigint[], %s::text[]) AS t(p, n) ON a.{parent_col} = t.p AND a.normalised_name = t.n""",
            (parents, names)).fetchall()
    else:  # varieties: matched by (commodity_id, display name) directly
        created = conn.execute(
            f"""INSERT INTO {table} ({parent_col}, name)
                SELECT DISTINCT t.p, t.d FROM unnest(%s::bigint[], %s::text[]) AS t(p, d)
                ON CONFLICT ({parent_col}, name) DO NOTHING RETURNING name""", (parents, displays)).fetchall()
        rows = conn.execute(
            f"""SELECT e.{parent_col} AS p, t.n, e.{id_col} AS id
                FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS t(p, n, d)
                JOIN {table} e ON e.{parent_col} = t.p AND e.name = t.d""", (parents, names, displays)).fetchall()
    new.extend(r["name"] for r in created)
    return {(r["p"], r["n"]): r["id"] for r in rows}


def resolve_entities(conn: psycopg.Connection, df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Adds state_id, district_id, market_id, commodity_id, variety_id, grade_id, price_unit_id columns."""
    new: dict[str, list[str]] = {k: [] for k in ("states", "districts", "markets", "commodities",
                                                  "varieties", "grades")}
    if df.empty:
        return df, {"new_provisional_entities": new}
    out = df.copy()
    states = _resolve_flat(conn, sorted(out["state_n"].unique()), table="states", id_col="state_id",
                           alias_table="state_aliases", new=new["states"])
    out["state_id"] = out["state_n"].map(states)

    d_pairs = sorted({(int(s), d) for s, d in zip(out["state_id"], out["district_n"], strict=True)})
    districts = _resolve_scoped(conn, d_pairs, table="districts", id_col="district_id", parent_col="state_id",
                                alias_table="district_aliases", new=new["districts"])
    out["district_id"] = [districts[(int(s), d)] for s, d in zip(out["state_id"], out["district_n"], strict=True)]

    m_pairs = sorted({(int(d), m) for d, m in zip(out["district_id"], out["market_n"], strict=True)})
    markets = _resolve_scoped(conn, m_pairs, table="markets", id_col="market_id", parent_col="district_id",
                              alias_table="market_aliases", new=new["markets"])
    out["market_id"] = [markets[(int(d), m)] for d, m in zip(out["district_id"], out["market_n"], strict=True)]

    commodities = _resolve_flat(conn, sorted(out["commodity_n"].unique()), table="commodities",
                                id_col="commodity_id", alias_table="commodity_aliases", new=new["commodities"])
    out["commodity_id"] = out["commodity_n"].map(commodities)

    v_pairs = sorted({(int(c), v) for c, v in zip(out["commodity_id"], out["variety_n"], strict=True)})
    varieties = _resolve_scoped(conn, v_pairs, table="varieties", id_col="variety_id", parent_col="commodity_id",
                                alias_table="", new=new["varieties"], has_alias=False)
    out["variety_id"] = [varieties[(int(c), v)] for c, v in zip(out["commodity_id"], out["variety_n"], strict=True)]

    grade_names = sorted(out["grade_n"].unique())
    created = conn.execute("""INSERT INTO grades (name) SELECT DISTINCT unnest(%s::text[])
                              ON CONFLICT (name) DO NOTHING RETURNING name""",
                           ([display_name(g) if g != "UNSPECIFIED" else "Unspecified" for g in grade_names],)
                           ).fetchall()
    new["grades"].extend(r["name"] for r in created)
    grade_rows = conn.execute("SELECT grade_id, upper(name) AS n FROM grades").fetchall()
    grades = {r["n"]: r["grade_id"] for r in grade_rows}
    out["grade_id"] = out["grade_n"].map(lambda g: grades[g.upper()])

    units = {r["code"]: r["price_unit_id"] for r in conn.execute("SELECT code, price_unit_id FROM price_units")}
    out["price_unit_id"] = out["price_unit"].map(units)

    # Rows whose new entity names were created get the R11 flag.
    new_set = {k: set(v) for k, v in new.items()}
    if any(new_set.values()):
        def add_flag(row: pd.Series) -> list[str]:
            hit = (display_name(row["state_n"]) in new_set["states"]
                   or display_name(row["district_n"]) in new_set["districts"]
                   or display_name(row["market_n"]) in new_set["markets"]
                   or display_name(row["commodity_n"]) in new_set["commodities"])
            return [*row["quality_flags"], "new_entity"] if hit else row["quality_flags"]
        out["quality_flags"] = out.apply(add_flag, axis=1)
    return out, {"new_provisional_entities": new}
