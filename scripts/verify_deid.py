#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verificação de de-identificação: varre os CSVs de deid_out/ e confirma PII = 0.
Uso: python verify_deid.py   (rode após deid_source.py)
Falha (exit 1) se achar e-mail real, CPF/CNPJ formatado, ou coluna identificadora
sem pseudônimo. Pensado para rodar localmente na the local machine."""
import re, csv, glob, os, sys, collections

PAT = {
    "email_real": re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'),
    "cpf_formatado": re.compile(r'\b\d{3}\.\d{3}\.\d{3}-\d{2}\b'),
    "cnpj_formatado": re.compile(r'\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b'),
}
# colunas identificadoras que só podem conter pseudônimo/máscara
PSEUDO_OK = re.compile(r'^(Person|Pid|Client|Party|Project|Emp|Mat)_\d{4}$|^\*\*\*$|^\d{4}$|^$')
# colunas que carregam identidade de PESSOA (FK de projeto/oportunidade não é PII)
ID_COLS = re.compile(r'email|e_mail|\bcpf\b|matricula|colaborador_fk|assignee_fk|'
                     r'vendedor_fk|person_fk|resp_medicao', re.I)

def main(outdir="deid_out"):
    hits = collections.Counter(); where = collections.defaultdict(list)
    idcol_leaks = []
    files = sorted(glob.glob(os.path.join(outdir, "*.csv")))
    if not files:
        print(f"[ERRO] nenhum CSV em {outdir}/ — rode deid_source.py antes."); return 2
    for fp in files:
        t = os.path.basename(fp)[:-4]
        with open(fp, encoding="utf-8") as f:
            r = csv.reader(f); hdr = next(r, [])
            id_idx = [i for i, c in enumerate(hdr) if ID_COLS.search(c)]
            for row in r:
                for cell in row:
                    for k, p in PAT.items():
                        if p.search(cell):
                            hits[k] += 1
                            if len(where[k]) < 3: where[k].append((t, cell[:40]))
                for i in id_idx:
                    if i < len(row) and row[i] and not PSEUDO_OK.match(row[i]):
                        if len(idcol_leaks) < 20:
                            idcol_leaks.append((t, hdr[i], row[i][:40]))
    print("=== VERIFICAÇÃO DE-ID (CSVs de saída) ===")
    ok = True
    for k in PAT:
        if hits[k]:
            ok = False; print(f"  [FALHA] {k}: {hits[k]}  ex:{where[k]}")
        else:
            print(f"  [OK] {k}: 0")
    # colunas identificadoras: só reporta vazamento de email/cpf/matricula (nomes de
    # dimensão como cargo.nome são esperados em texto claro)
    if idcol_leaks:
        ok = False
        print(f"  [FALHA] colunas de pessoa sem pseudônimo: {idcol_leaks}")
    else:
        print("  [OK] colunas de pessoa (email/cpf/matrícula/FK-pessoa) só com pseudônimo ou máscara")
    print("\nRESULTADO:", "✓ LIMPO" if ok else "✗ REVISAR")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "deid_out"))
