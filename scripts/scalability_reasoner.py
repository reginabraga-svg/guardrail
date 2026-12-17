#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Curva de escalabilidade do reasoner sobre a CorpOnto.

ACHADO que motiva o desenho: a TBox sozinha classifica em ~1s. O custo explode no
raciocínio de DATATYPE das classes definidas por faixa de margem
(OpportunityAboveMargin, OpportunityBelowMargin, ProjectAboveNegotiatedMargin, ...)
contra indivíduos que carregam valores numéricos. Portanto o gatilho de escala é o
NÚMERO DE INDIVÍDUOS COM MARGEM/VALOR, não o nº de alocações.

Este script varia o número de Opportunity (cada uma com hasRealMargin e totalValue),
roda a classificação do HermiT em subprocesso isolado com timeout por ponto, e gera
curva (CSV + PNG). Cada ponto que estoura o timeout é, ele mesmo, resultado.

Curva de referência medida (JVM -Xmx2000M):
  50→1.7s  200→4.2s  500→19.8s  1000→109s  2000→(>160s)  3828→(>160s)
=> crescimento ~quadrático; inviável além de ~1000–1500 indivíduos com margem.
A ABox real (3828 oportunidades + 572 projetos + 118k alocações) está muito além.

Uso:
  python scalability_reasoner.py                      # curva padrão, 300s/ponto
  python scalability_reasoner.py --timeout 600
  python scalability_reasoner.py --sizes 50,200,500,1000,1500,2000,3828
Requer: owlready2, matplotlib e Java no PATH.
"""
import sys, os, csv, time, argparse

OWX = "CorpOnto.owx"
DEFAULT_SIZES = [50, 200, 500, 1000, 1500, 2000, 3000, 3828]

def worker(nopp):
    import owlready2 as o2
    onto = o2.get_ontology("file://" + os.path.abspath(OWX)).load()
    for i in list(onto.individuals()): o2.destroy_entity(i)   # TBox puro
    with onto:
        for k in range(nopp):
            op = onto.Opportunity("Op_%d" % k)
            op.hasRealMargin = [float(k % 500)]      # valores que acionam as classes de faixa
            op.totalValue = [float(1000 + k)]
    n_ind = len(list(onto.individuals()))
    status = "ok"; t_reason = None
    try:
        t = time.perf_counter()
        with onto: o2.sync_reasoner_hermit(onto)
        t_reason = time.perf_counter() - t
    except o2.OwlReadyInconsistentOntologyError:
        status = "inconsistente"
    except Exception as e:
        status = "erro:" + type(e).__name__
    print(f"__RESULT__\t{nopp}\t{n_ind}\t{'' if t_reason is None else f'{t_reason:.2f}'}\t{status}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", type=int)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--sizes", default=None)
    a = ap.parse_args()
    if a.worker is not None:
        worker(a.worker); return
    import subprocess
    if not os.path.exists(OWX): sys.exit(f"[ERRO] {OWX} ausente")
    sizes = DEFAULT_SIZES if not a.sizes else [int(s) for s in a.sizes.split(",")]
    print(f"Curva de escalabilidade (HermiT) — timeout {a.timeout}s/ponto. Pontos: {sizes}")
    results = []
    for sz in sizes:
        print(f"\n[{sz} oportunidades] rodando (timeout {a.timeout}s)...", flush=True)
        try:
            p = subprocess.run([sys.executable, os.path.abspath(__file__), "--worker", str(sz)],
                               capture_output=True, text=True, timeout=a.timeout)
            line = next((l for l in p.stdout.splitlines() if l.startswith("__RESULT__")), None)
            if line:
                _, s, n_ind, tr, status = line.split("\t")
                results.append((int(s), int(n_ind), (float(tr) if tr else None), status))
                print(f"   indivíduos={n_ind}  reasoner={tr or '-'}s  status={status}")
            else:
                results.append((sz, None, None, "sem_resultado"))
                print("   sem resultado:", (p.stderr or "")[-300:])
        except subprocess.TimeoutExpired:
            results.append((sz, None, None, f"timeout>{a.timeout}s"))
            print(f"   TIMEOUT (> {a.timeout}s) — ponto de quebra.")
            break
    with open("scal_reasoner.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["n_opportunities", "n_individuos", "reasoner_s", "status"])
        for row in results: w.writerow(row)
    print("\nSalvo scal_reasoner.csv")
    try:
        import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
        pts = [(s, t) for s, _, t, st in results if t is not None]
        plt.figure(figsize=(7, 4.5))
        if pts:
            xs, ys = zip(*pts)
            plt.plot(xs, ys, "o-", color="#1f6feb", label="classificação HermiT")
        to = [s for s, _, t, st in results if t is None and "timeout" in str(st)]
        if to: plt.axvline(min(to), color="#d1242f", ls="--", label=f"quebra ≥ {min(to)}")
        plt.xlabel("Oportunidades com margem (indivíduos que acionam as classes de faixa)")
        plt.ylabel("Tempo de classificação HermiT (s)")
        plt.title("Escalabilidade do reasoner — CorpOnto")
        plt.grid(True, alpha=.3); plt.legend(); plt.tight_layout(); plt.savefig("scal_reasoner.png", dpi=150)
        print("Salvo scal_reasoner.png")
    except Exception as e:
        print("gráfico não gerado:", e)

if __name__ == "__main__":
    main()
