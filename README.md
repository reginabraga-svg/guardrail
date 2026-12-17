# Ontology-Grounded Guardrail for Enterprise Question Answering — Artifacts

Anonymized artifact repository for the manuscript *An Ontology-Grounded Guardrail
for Reliable Question Answering over an Enterprise Semantic Data Lakehouse*,
submitted for peer review. Author and organization identifiers have been removed
for anonymous review.

## What this repository contains

This repository releases the **method and the aggregate results**. The operational
data of the case company are confidential and are **not** included: all quantities
reported in the paper were computed locally, on the company premises, and only the
scripts, the synthetic ontology instance, the public second dataset, and the
aggregate numbers are released.

```
scripts/      de-identification, ETL, SPARQL grounding, evaluation harness, scalability
northwind/    the public second-dataset (Northwind) build and reasoning scripts
ontology/     CorpOnto schema (TBox) with a small synthetic instance
figures/      the three figures of the paper
```

## Reproducibility

- **Public generalization leg (fully reproducible).** The `northwind/` scripts build
  a parallel ontology from the public Northwind database and reproduce the two
  mechanism results of the paper (reasoner-cost growth and SPARQL/description-logic
  equivalence) end to end, with no private data.
- **Case-company leg (scripts only).** The `scripts/` directory contains the complete
  pipeline used on the company data: de-identification (`deid_source.py`,
  `verify_deid.py`), loading (`build_sqlite.py`), ontology population
  (`etl_corponto_real.py`), SPARQL grounding and threshold materialization
  (`grounding_sparql.py`, `cq_ground_truth.py`), reasoning-scalability measurement
  (`scalability_reasoner.py`), and the five-condition evaluation harness
  (`guardrail_harness.py`). The company dump is withheld, so this leg is provided for
  inspection rather than re-execution.

## Key aggregate results

- **Reliability (762 probes, two model tiers).** Ontology grounding: 97–100% accuracy,
  0 hallucinations. Schema-aware text-to-SQL: 68–79% accuracy, 11% hallucination.
  Pooled Fisher exact tests: accuracy p = 1.3×10⁻⁵, hallucination p = 1.1×10⁻⁵.
- **Reasoning feasibility.** HermiT classification over threshold-bearing individuals
  grows super-linearly and becomes infeasible beyond ≈1,000 individuals; a SPARQL
  materialization reproduces the reasoner classification exactly (98/102 at n=200).
- **Generalization.** Both mechanism results reproduce on Northwind.

## Requirements

Python 3.10+. Install with `pip install -r requirements.txt`. The evaluation harness
additionally requires an API key for the language-model provider, supplied through the
environment; it is not needed to inspect the pipeline or to run the Northwind leg.

## Data availability

The case-company operational data are confidential and remain on the company premises.
This repository releases the scripts, the synthetic ontology instance, the public
Northwind materials, and the aggregate results.
