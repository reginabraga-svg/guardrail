#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Carrega as CSVs de-identificadas (deid_out/) num SQLite local (data.db).
É a base do baseline text-to-SQL (condição D do harness): o LLM gera SQL sobre
estas tabelas e executamos aqui. Tudo local — os dados reais não saem da máquina.

Uso: python build_sqlite.py   ->  data.db
"""
import os, csv, sqlite3, sys, glob

DEID = "deid_out"; DB = "data.db"
# tabelas relevantes para as CQs (mantém o schema enxuto, como um analista veria)
TABLES = ["person", "colaboradores", "project", "opportunity", "allocation", "previas"]

def load():
    if not os.path.isdir(DEID): sys.exit("[ERRO] deid_out/ ausente — rode deid_source.py antes")
    if os.path.exists(DB): os.remove(DB)
    con = sqlite3.connect(DB); cur = con.cursor()
    present = []
    for t in TABLES:
        p = os.path.join(DEID, t + ".csv")
        if not os.path.exists(p): print(f"  (pulado: {t}.csv ausente)"); continue
        with open(p, encoding="utf-8") as f:
            rd = csv.reader(f); hdr = next(rd)
            cols = [re_col(c) for c in hdr]
            coldefs = ", ".join('"' + c + '" TEXT' for c in cols)
            cur.execute(f'CREATE TABLE "{t}" ({coldefs})')
            ins = f'INSERT INTO "{t}" VALUES ({", ".join("?" for _ in cols)})'
            n = 0
            for row in rd:
                row = (row + [None] * len(cols))[:len(cols)]
                cur.execute(ins, row); n += 1
            print(f"  {t}: {n} linhas, {len(cols)} colunas")
            present.append(t)
    con.commit(); con.close()
    return present

def re_col(c):
    import re
    return re.sub(r'[^0-9A-Za-z_]+', '_', c).strip('_') or "col"

def schema_text():
    """CREATE TABLE enxuto para dar ao LLM como contexto do schema."""
    con = sqlite3.connect(DB); cur = con.cursor()
    names = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    out = []
    for t in names:
        cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
        out.append(f"{t}({', '.join(cols)})")
    con.close(); return "\n".join(out)

if __name__ == "__main__":
    present = load()
    print("\n=== schema ===")
    print(schema_text())
    print(f"\nOK -> {DB}")
