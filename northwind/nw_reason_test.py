#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Northwind (2o dataset): (1) equivalência SPARQL==HermiT na classe de limiar, e
(2) curva de escalabilidade do HermiT. Mesmo protocolo da the company, outro domínio."""
import owlready2 as o2, time, os, sys, tempfile, rdflib
MED = 27013.56
def mk_tbox():
    onto = o2.get_ontology("http://example.org/northwind#")
    with onto:
        class NWOrder(o2.Thing): pass
        class orderTotal(o2.DataProperty, o2.FunctionalProperty): range=[float]
        class OrderAboveMedianValue(o2.Thing):
            equivalent_to=[NWOrder & orderTotal.some(o2.ConstrainedDatatype(float, min_exclusive=MED))]
        class OrderBelowMedianValue(o2.Thing):
            equivalent_to=[NWOrder & orderTotal.some(o2.ConstrainedDatatype(float, max_inclusive=MED))]
    return onto

def populate(onto, n):
    with onto:
        for i in range(n):
            o = onto.NWOrder("O_%d" % i)
            # valores cruzando a mediana: metade acima, metade abaixo
            o.orderTotal = float(MED - 5000 + (i % 100) * 100)

def equivalence(n=200):
    onto = mk_tbox(); populate(onto, n)
    with onto: o2.sync_reasoner_hermit(onto)
    dl = {c: set(x.iri for x in getattr(onto, c).instances())
          for c in ["OrderAboveMedianValue", "OrderBelowMedianValue"]}
    tmp = tempfile.mktemp(suffix=".owl"); onto.save(file=tmp, format="rdfxml")
    g = rdflib.Graph(); g.parse(tmp); os.remove(tmp)
    NS = "http://example.org/northwind#"; P = f"PREFIX : <{NS}>\n"
    sp = {}
    for c, op in [("OrderAboveMedianValue", ">"), ("OrderBelowMedianValue", "<=")]:
        q = P + f"SELECT ?o WHERE {{ ?o a :NWOrder; :orderTotal ?v. FILTER(?v {op} {MED}) }}"
        sp[c] = set(str(r[0]) for r in g.query(q))
    print(f"Equivalência Northwind (n={n}):")
    ok = True
    for c in dl:
        m = dl[c] == sp[c]; ok &= m
        print(f"  {c}: DL={len(dl[c])} SPARQL={len(sp[c])} {'IGUAIS OK' if m else 'DIFEREM'}")
    print("RESULTADO:", "SPARQL == HermiT OK" if ok else "DIVERGE")

def scalability(sizes, timeout):
    import subprocess
    print(f"\nCurva de escalabilidade Northwind (timeout {timeout}s/ponto): {sizes}")
    for n in sizes:
        try:
            p = subprocess.run([sys.executable, os.path.abspath(__file__), "--worker", str(n)],
                               capture_output=True, text=True, timeout=timeout)
            line = next((l for l in p.stdout.splitlines() if l.startswith("__R__")), None)
            print(f"  n={n}: {line.split(chr(9))[2] if line else 'sem resultado'}s")
        except subprocess.TimeoutExpired:
            print(f"  n={n}: TIMEOUT>{timeout}s (ponto de quebra)"); break

def worker(n):
    onto = mk_tbox(); populate(onto, n)
    t = time.perf_counter()
    with onto: o2.sync_reasoner_hermit(onto)
    print(f"__R__\t{n}\t{time.perf_counter()-t:.1f}")

if __name__ == "__main__":
    if "--worker" in sys.argv:
        worker(int(sys.argv[sys.argv.index("--worker")+1]))
    elif "--scal" in sys.argv:
        scalability([50,200,500,1000,1500,2000], 200)
    else:
        equivalence(200)
