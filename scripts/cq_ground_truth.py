#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ground-truth das Competency Questions via SPARQL sobre a ontologia curada e
populada (CorpOnto_real.owl). É a "verdade" contra a qual o harness do guardrail
compara as respostas do LLM nas 3 condições (LLM só / RAG ingênuo / grounding).

Cada CQ tem: id, pergunta (PT/EN), nível (L1 lookup / L2 agregação / L3 multi-hop),
SPARQL, e a resposta materializada (lista ou contagem). Gera cq_ground_truth.json.

Uso: python cq_ground_truth.py [CorpOnto_real.owl]
"""
import sys, os, json

def build_cqs(NS):
    P = f"PREFIX : <{NS}>\n"
    # as consultas devolvem tuplas; 'kind' diz como resumir a resposta
    return [
        dict(id="CQ-A1", nivel="L1",
             pt="Qual é o cargo (Profile) de cada colaborador que tem cargo?",
             en="What is the role (Profile) of each employee that has one?",
             kind="pairs",
             sparql=P+"SELECT ?e ?cargo WHERE { ?e a :Employee ; :hasProfile ?p . ?p :hasName ?cargo }"),
        dict(id="CQ-A4", nivel="L3",
             pt="Quais colaboradores têm cargo mas nunca aparecem em nenhuma alocação?",
             en="Which employees have a role but never appear in any allocation?",
             kind="list",
             sparql=P+"""SELECT DISTINCT ?e WHERE {
                 ?e a :Employee ; :hasProfile ?p .
                 FILTER NOT EXISTS { ?a a :Allocation ; :allocationInvolvesEmployee ?e } }"""),
        dict(id="CQ-B1", nivel="L1",
             pt="Qual oportunidade originou cada projeto (quando há vínculo)?",
             en="Which opportunity originated each project (when linked)?",
             kind="pairs",
             sparql=P+"SELECT ?proj ?opp WHERE { ?proj a :Project ; :projectRelatedToOpportunity ?opp }"),
        dict(id="CQ-B3", nivel="L2",
             pt="Quantas alocações (Employee×Project) existem por projeto?",
             en="How many allocations (Employee×Project) exist per project?",
             kind="count_by",
             sparql=P+"""SELECT ?proj (COUNT(?a) AS ?n) WHERE {
                 ?a a :Allocation ; :allocationOnProject ?proj } GROUP BY ?proj"""),
        dict(id="CQ-B-mh", nivel="L3",
             pt="Quais projetos têm alocação de alguém com cargo definido? (multi-hop)",
             en="Which projects have an allocation of someone with a defined role? (multi-hop)",
             kind="list",
             sparql=P+"""SELECT DISTINCT ?proj WHERE {
                 ?a a :Allocation ; :allocationInvolvesEmployee ?e ; :allocationOnProject ?proj .
                 ?e :hasProfile ?p }"""),
        dict(id="CQ-C1", nivel="L1",
             pt="Qual a margem realizada (R$) de cada oportunidade que tem margem?",
             en="What is the realized margin (BRL) of each opportunity that has one?",
             kind="pairs",
             sparql=P+"SELECT ?opp ?m WHERE { ?opp a :Opportunity ; :hasRealMargin ?m }"),
        dict(id="CQ-C3", nivel="L3",
             pt="Quais projetos têm margem realizada via a oportunidade ligada? (multi-hop)",
             en="Which projects have a realized margin through their linked opportunity? (multi-hop)",
             kind="list",
             sparql=P+"""SELECT DISTINCT ?proj WHERE {
                 ?proj a :Project ; :projectRelatedToOpportunity ?opp . ?opp :hasRealMargin ?m }"""),
    ]

FACT_CAP = 20000  # fatos completos materializados (compactos) para a condição C do harness

def answer(g, cq):
    import rdflib
    rows = list(g.query(cq["sparql"]))
    short = lambda u: str(u).rsplit("#",1)[-1]
    k = cq["kind"]
    if k == "list":
        vals = sorted(short(r[0]) for r in rows)
        return {"count": len(vals), "sample": vals[:10],
                "facts": [[v] for v in vals[:FACT_CAP]]}
    if k == "pairs":
        vals = [[short(r[0]), (short(r[1]) if hasattr(r[1],"n3") else str(r[1]))] for r in rows]
        return {"count": len(vals), "sample": vals[:10], "facts": vals[:FACT_CAP]}
    if k == "count_by":
        vals = sorted(((short(r[0]), int(r[1])) for r in rows), key=lambda x:-x[1])
        return {"groups": len(vals), "sample": [list(v) for v in vals[:10]],
                "facts": [list(v) for v in vals[:FACT_CAP]]}
    return {"rows": len(rows), "facts": []}

def main():
    owl = next((a for a in sys.argv[1:] if a.endswith((".owl",".owx"))), "CorpOnto_real.owl")
    if not os.path.exists(owl): sys.exit(f"[ERRO] {owl} ausente — rode o ETL antes")
    import rdflib
    g = rdflib.Graph(); g.parse(owl)
    # base_iri
    from collections import Counter
    ns = Counter(str(s).rsplit("#",1)[0]+"#" for s in set(g.subjects()) if "#" in str(s)).most_common(1)[0][0]
    cqs = build_cqs(ns)
    out = []
    print(f"Ground-truth das CQs sobre {owl} (ns={ns}):")
    for cq in cqs:
        a = answer(g, cq)
        cq2 = {k: cq[k] for k in ("id","nivel","pt","en","sparql")}
        cq2["ground_truth"] = a
        out.append(cq2)
        resumo = a.get("count", a.get("groups", a.get("rows")))
        print(f"  [{cq['id']} {cq['nivel']}] {cq['pt']}  -> {resumo}")
    with open("cq_ground_truth.json","w",encoding="utf-8") as f:
        json.dump({"ontology": owl, "namespace": ns, "cqs": out}, f, ensure_ascii=False, indent=2)
    print("\nSalvo cq_ground_truth.json (alimenta o harness do guardrail).")

if __name__ == "__main__":
    main()
