#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Camada de grounding por SPARQL — materializa as classes definidas por faixa de
margem SEM depender do fechamento OWL-DL (que é inviável na ABox real; ver
scalability_reasoner.py). É a alternativa escalável ao reasoner e, ao mesmo tempo,
o mecanismo de retrieval do guardrail.

Faz duas coisas:
  (1) materialize(owl_file): roda as 4 consultas sobre uma ontologia populada e
      devolve, para cada classe derivada, o conjunto de indivíduos.
  (2) --validate: prova a EQUIVALÊNCIA SPARQL == HermiT num ABox controlado com
      margens em razão cruzando 0.25 (onde o HermiT ainda termina). Se os conjuntos
      batem, a materialização é um substituto fiel do fechamento DL.

Axiomas replicados (threshold = 0.25, razão):
  OpportunityAboveMargin  ≡ Opportunity ⊓ ∃hasNegotiationMargin (>0.25)
  OpportunityBelowMargin  ≡ Opportunity ⊓ ∃hasNegotiationMargin (≤0.25)
  ProjectAboveNegotiatedMargin ≡ Project ⊓ ∃relatedTo.Opportunity ⊓ ∃hasRealMargin (≥0.25)
  ProjectBelowNegotiatedMargin ≡ Project ⊓ ∃relatedTo.Opportunity ⊓ ∃hasRealMargin (<0.25)

NB: no dado real hasRealMargin está em R$ (absoluto) e hasNegotiationMargin não foi
populado — então sobre o dado real estas classes ficam degeneradas até a empresa
confirmar a razão de margem (pendência registrada). A validação abaixo é independente
disso: testa o MECANISMO.
"""
import sys, os

TH = 0.25

def _queries(NS):
    P = f"PREFIX : <{NS}>\nPREFIX xsd: <http://www.w3.org/2001/XMLSchema#>\n"
    return {
        "OpportunityAboveMargin":
            P + f"SELECT DISTINCT ?x WHERE {{ ?x a :Opportunity ; :hasNegotiationMargin ?m . FILTER(?m > {TH}) }}",
        "OpportunityBelowMargin":
            P + f"SELECT DISTINCT ?x WHERE {{ ?x a :Opportunity ; :hasNegotiationMargin ?m . FILTER(?m <= {TH}) }}",
        "ProjectAboveNegotiatedMargin":
            P + f"""SELECT DISTINCT ?x WHERE {{ ?x a :Project ; (:relatedTo|:projectRelatedToOpportunity) ?o ; :hasRealMargin ?m .
                     ?o a :Opportunity . FILTER(?m >= {TH}) }}""",
        "ProjectBelowNegotiatedMargin":
            P + f"""SELECT DISTINCT ?x WHERE {{ ?x a :Project ; (:relatedTo|:projectRelatedToOpportunity) ?o ; :hasRealMargin ?m .
                     ?o a :Opportunity . FILTER(?m < {TH}) }}""",
    }

def materialize(owl_file, ns=None):
    import rdflib
    g = rdflib.Graph(); g.parse(owl_file)
    if ns is None:  # descobre o base_iri
        ns = str(next((o for o in g.objects(predicate=rdflib.OWL.imports)), None) or "")
        if not ns:
            # heurística: namespace mais comum dos sujeitos
            from collections import Counter
            c = Counter(str(s).rsplit("#",1)[0]+"#" for s in set(g.subjects()) if "#" in str(s))
            ns = c.most_common(1)[0][0]
    out = {}
    for name, q in _queries(ns).items():
        out[name] = set(str(r[0]) for r in g.query(q))
    return out, ns

def validate(n=400):
    """ABox controlado: metade com margem>0.25, metade <=0.25 — HermiT vs SPARQL."""
    import owlready2 as o2, rdflib, tempfile
    onto = o2.get_ontology("file://" + os.path.abspath("CorpOnto.owx")).load()
    for i in list(onto.individuals()): o2.destroy_entity(i)
    NS = onto.base_iri
    with onto:
        for k in range(n):
            r = (k % 100) / 200.0           # razões de 0.000 a 0.495, cruzando 0.25
            op = onto.Opportunity("VO_%d" % k); op.hasNegotiationMargin = [r]
            pr = onto.Project("VP_%d" % k); pr.projectRelatedToOpportunity = [op]
            pr.hasRealMargin = [r]
    # --- DL (HermiT) ---
    with onto: o2.sync_reasoner_hermit(onto)
    dl = {c: set(ind.iri for ind in getattr(onto, c).instances())
          for c in ["OpportunityAboveMargin","OpportunityBelowMargin",
                    "ProjectAboveNegotiatedMargin","ProjectBelowNegotiatedMargin"]}
    # --- SPARQL sobre o MESMO ABox (exportado antes de inferências não-relevantes) ---
    tmp = tempfile.mktemp(suffix=".owl"); onto.save(file=tmp, format="rdfxml")
    sp, _ = materialize(tmp, NS); os.remove(tmp)
    print(f"Validação de equivalência (n={n} oportunidades+projetos, razões cruzando {TH}):")
    ok = True
    for c in dl:
        d, s = dl[c], sp[c]
        match = (d == s)
        ok &= match
        print(f"  {c}: DL={len(d)}  SPARQL={len(s)}  {'IGUAIS ✓' if match else f'DIFEREM ✗ (só DL={len(d-s)}, só SPARQL={len(s-d)})'}")
    print("\nRESULTADO:", "SPARQL == HermiT em todas as classes ✓" if ok else "DIVERGÊNCIA — revisar ✗")
    return ok

def main():
    if "--validate" in sys.argv:
        validate(int(sys.argv[sys.argv.index("--validate")+1]) if len(sys.argv) > sys.argv.index("--validate")+1 and sys.argv[-1].isdigit() else 400)
        return
    owl = next((a for a in sys.argv[1:] if a.endswith((".owl",".owx"))), "CorpOnto_real.owl")
    if not os.path.exists(owl): sys.exit(f"[ERRO] {owl} ausente — rode o ETL antes, ou use --validate")
    res, ns = materialize(owl)
    print(f"Materialização SPARQL sobre {owl} (ns={ns}):")
    for name, s in res.items(): print(f"  {name}: {len(s)} indivíduos")
    print("\nNB: sobre o dado real, hasNegotiationMargin não populado e hasRealMargin em R$ "
          "(absoluto) => contagens degeneradas até definir a razão de margem (pendência da empresa).")

if __name__ == "__main__":
    main()
