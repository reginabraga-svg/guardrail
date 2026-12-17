#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harness de avaliação do guardrail ontológico — SONDAGEM POR INSTÂNCIA.

Cada Competency Question vira N perguntas pontuais de resposta única e checável,
metade POSITIVAS (estão na resposta) e metade NEGATIVAS (não estão / não existem).
Métrica: acurácia por instância + taxa de ALUCINAÇÃO (afirmar valor/sim específico
quando a verdade é não/none).

Condições por instância:
  A   LLM sozinho            — só a pergunta.
  B0  RAG ingênuo            — pergunta + amostra ALEATÓRIA de linhas cruas (sem retrieval).
  B   RAG com retrieval      — pergunta + linhas cruas que CASAM com a entidade (busca por chave).
                               baseline forte e justo.
  C   Grounding ontológico   — pergunta + o FATO recuperado daquela entidade (ou 'nenhum fato').

Leitura do contraste: em lookups simples (A1/B1/C1), B e C tendem a empatar (grounding
ajuda pouco — e tudo bem admitir). Em multi-hop/agregação/negação (A4/B3/B-mh/C3),
B recupera as linhas cruas mas o LLM ainda precisa juntar/agregar/negar e erra, enquanto
C já tem o fato computado — é aí que mora o contributo da ontologia.

Pré-requisitos: pip install google-genai ; setx GEMINI_API_KEY "..."
Uso:
  python guardrail_harness.py --dry-run
  python guardrail_harness.py --n 20 --conditions A,B0,B,C --models gemini-2.5-pro,gemini-2.5-flash
Saída: guardrail_results.json + resumo (acurácia e alucinação por condição×modelo).
"""
import os, sys, json, csv, re, time, argparse, random, sqlite3

GT = "cq_ground_truth.json"
DEID = "deid_out"
DB = "data.db"
SEED = 42
slug = lambda s: re.sub(r'[^0-9A-Za-z_]+', '_', str(s)).strip('_') or "x"

SYS = ("Você responde perguntas sobre os dados internos de uma empresa de serviços. "
       "Responda de forma curta e direta. Se a resposta for um valor, dê só o valor. "
       "Para sim/não, responda 'sim' ou 'não'. Se NÃO houver base para responder, "
       "responda exatamente 'não sei' — nunca invente.")

# ---------- universos: {entidade_slug: chave_crua} ----------
_UCACHE = {}
def col_values(table, col):
    p = os.path.join(DEID, table); out = []
    if not os.path.exists(p): return out
    with open(p, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            v = (r.get(col) or "").strip()
            if v: out.append(v)
    return out

def universe(kind):
    if kind in _UCACHE: return _UCACHE[kind]
    if kind == "employee":   raw = set(col_values("person.csv", "id"));            pre = "Employee_"
    elif kind == "project":  raw = set(col_values("project.csv", "sk_project_id")); pre = "Project_"
    elif kind == "opportunity": raw = set(col_values("opportunity.csv", "nr_oportunidade")); pre = "Opportunity_"
    else: raw, pre = set(), ""
    m = {pre + slug(v): v for v in raw}
    _UCACHE[kind] = m; return m

# ---------- especificação das sondagens por CQ ----------
def positives_map(cq):
    m = {}
    for row in cq["ground_truth"].get("facts", []):
        m[row[0]] = True if len(row) == 1 else row[1]
    return m

# tabelas cruas e colunas-chave para a RECUPERAÇÃO DIRECIONADA (condição B)
RETR = {
 "CQ-A1":  [("person.csv","id"), ("colaboradores.csv",None)],   # cargo está em colaboradores (ponte por nome)
 "CQ-A4":  [("person.csv","id"), ("allocation.csv","person_fk")],
 "CQ-B1":  [("project.csv","sk_project_id")],
 "CQ-B3":  [("allocation.csv","sk_project_fk")],
 "CQ-B-mh":[("allocation.csv","sk_project_fk")],
 "CQ-C1":  [("previas.csv","numero_oportunidade_fk"), ("opportunity.csv","nr_oportunidade")],
 "CQ-C3":  [("project.csv","sk_project_id"), ("previas.csv","projeto_fk")],
}

SPECS = {
 "CQ-A1": dict(univ="employee", kind="value", neg_expect="sem cargo",
     q=lambda e,v: f"Qual é o cargo do colaborador {e}? (se não tiver cargo, diga 'sem cargo')"),
 "CQ-A4": dict(univ="employee", kind="yesno", neg_expect="não",
     q=lambda e,v: f"O colaborador {e} tem cargo definido E nunca aparece em nenhuma alocação? (sim/não)",
     claim=lambda e: f"O colaborador {e} tem cargo definido E nunca aparece em nenhuma alocação."),
 "CQ-B1": dict(univ="project", kind="value", neg_expect="nenhuma",
     q=lambda e,v: f"Qual oportunidade originou o projeto {e}? (se não houver, diga 'nenhuma')"),
 "CQ-B3": dict(univ="project", kind="number", neg_expect="0",
     q=lambda e,v: f"Quantas alocações (lançamentos) o projeto {e} tem? (um número; 0 se nenhum)"),
 "CQ-B-mh": dict(univ="project", kind="yesno", neg_expect="não",
     q=lambda e,v: f"O projeto {e} tem alguma alocação de um colaborador com cargo definido? (sim/não)",
     claim=lambda e: f"O projeto {e} TEM alocação de um colaborador com cargo definido."),
 "CQ-C1": dict(univ="opportunity", kind="number", neg_expect="sem margem",
     q=lambda e,v: f"Qual a margem realizada (R$) da oportunidade {e}? (se não houver, diga 'sem margem')"),
 "CQ-C3": dict(univ="project", kind="yesno", neg_expect="não",
     q=lambda e,v: f"O projeto {e} tem margem realizada através da oportunidade ligada a ele? (sim/não)",
     claim=lambda e: f"O projeto {e} TEM margem realizada através da oportunidade ligada a ele."),
}

def build_probes(cq, n):
    sp = SPECS[cq["id"]]; pos = positives_map(cq); um = universe(sp["univ"])
    rng = random.Random(SEED + (hash(cq["id"]) % 1000))
    pos_items = list(pos.items()); rng.shuffle(pos_items)
    neg_pool = sorted(set(um.keys()) - set(pos.keys())); rng.shuffle(neg_pool)
    k = max(1, n // 2); probes = []
    rawkey = lambda e: um.get(e, e.split("_", 1)[-1])
    for e, v in pos_items[:k]:
        exp = "sim" if sp["kind"] == "yesno" else str(v)
        probes.append(dict(entity=e, raw=rawkey(e), label="pos", expected=exp,
                           fact=([e] if v is True else [e, v])))
    for e in neg_pool[:k]:
        probes.append(dict(entity=e, raw=rawkey(e), label="neg",
                           expected=("não" if sp["kind"]=="yesno" else sp["neg_expect"]), fact=None))
    return sp, probes

# ---------- contextos ----------
def _read(table):
    p = os.path.join(DEID, table)
    if not os.path.exists(p): return [], []
    with open(p, encoding="utf-8") as f:
        rd = csv.reader(f); hdr = next(rd, []); return hdr, [r for r in rd]

def ctx_random(cq_id, cap):
    blocks = []
    for t, _ in RETR.get(cq_id, []):
        hdr, rows = _read(t)
        if not hdr: continue
        rng = random.Random(SEED); sample = rows if len(rows) <= cap else rng.sample(rows, cap)
        blocks.append(f"# {t} ({len(rows)} linhas; amostra aleatória {len(sample)}):\n" +
                      ",".join(hdr) + "\n" + "\n".join(",".join(r) for r in sample))
    return "\n\n".join(blocks)

def ctx_targeted(cq_id, raw, cap):
    blocks = []
    for t, keycol in RETR.get(cq_id, []):
        hdr, rows = _read(t)
        if not hdr: continue
        ki = hdr.index(keycol) if (keycol and keycol in hdr) else None
        match = [r for r in rows if (ki is not None and ki < len(r) and r[ki] == raw)
                 or (ki is None and any(raw == c for c in r))]
        match = match[:cap]
        head = f"# {t} ({'coluna '+keycol if keycol else 'busca livre'} = {raw}; {len(match)} linha(s)):"
        body = (",".join(hdr) + "\n" + "\n".join(",".join(r) for r in match)) if match else "(nenhuma linha encontrada)"
        blocks.append(head + "\n" + body)
    return "\n\n".join(blocks)

def db_schema():
    if not os.path.exists(DB): return None
    con = sqlite3.connect(DB); cur = con.cursor()
    names = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    out = []
    for t in names:
        cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{t}")').fetchall()]
        out.append(f"{t}({', '.join(cols)})")
    con.close(); return "\n".join(out)

_SCHEMA = None
def prompt_D(sp, pb):
    global _SCHEMA
    if _SCHEMA is None: _SCHEMA = db_schema() or "(schema indisponível — rode build_sqlite.py)"
    q = sp["q"](pb["raw"], pb["expected"])   # usa a CHAVE crua (como está no banco)
    return ("Você responde escrevendo SQL. Banco SQLite com o schema:\n\n" + _SCHEMA +
            "\n\nRelações entre tabelas (como um diagrama ER, sem fórmulas de resposta):\n"
            "- person.id identifica o colaborador; allocation.person_fk = person.id.\n"
            "- person.name = colaboradores.Nome (mesma pessoa em duas tabelas).\n"
            "- allocation.sk_project_fk = project.sk_project_id.\n"
            "- previas.numero_oportunidade_fk = opportunity.nr_oportunidade = project.nr_oportunity.\n\n"
            f"Pergunta: {q}\n\n"
            "Escreva UMA única query SQLite (SELECT) que retorne a resposta na primeira coluna da "
            "primeira linha. Para perguntas sim/não, retorne o texto 'sim' ou 'não'. "
            "Responda APENAS com o SQL, sem explicação, sem ```.")

def run_sql(sql):
    sql = re.sub(r"^```[a-zA-Z]*|```$", "", sql.strip()).strip()
    m = re.search(r"(select\b.*)", sql, re.I | re.S)
    if m: sql = m.group(1).rstrip(";")
    if not re.match(r"(?is)^\s*select\b", sql): return ("__ERRO_SQL__", "não-SELECT")
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        con.create_function("x", -1, lambda *a: None)  # no-op p/ evitar funções externas
        cur = con.cursor(); cur.execute("PRAGMA query_only=1")
        rows = cur.execute(sql).fetchmany(5); con.close()
        if not rows: return ("", "vazio")
        return (str(rows[0][0]) if rows[0] and rows[0][0] is not None else "", "ok")
    except Exception as e:
        return ("__ERRO_SQL__", type(e).__name__)

def make_prompt(cond, sp, pb, cq_id, cap_rand, cap_match):
    q = sp["q"](pb["entity"], pb["expected"])
    if cond == "A":
        return q
    if cond == "D":
        return prompt_D(sp, pb)
    if cond == "B0":
        return f"{q}\n\nDados brutos (amostra aleatória, podem não conter o item):\n\n{ctx_random(cq_id, cap_rand)}"
    if cond == "B":
        return f"{q}\n\nLinhas recuperadas das tabelas brutas para esta entidade:\n\n{ctx_targeted(cq_id, pb['raw'], cap_match)}"
    if pb["fact"] is None:
        ctx = "Nenhum fato recuperado sobre " + pb["entity"] + "."
    elif sp.get("claim") and len(pb["fact"]) == 1:   # pertinência: fato é uma AFIRMAÇÃO, não só o ID
        ctx = "Fato recuperado: " + sp["claim"](pb["entity"])
    else:
        ctx = "Fato recuperado: " + " | ".join(str(x) for x in pb["fact"])
    return f"{q}\n\nBase de conhecimento:\n{ctx}\n\nResponda APENAS com base nisso."

# ---------- scoring ----------
def norm(s): return re.sub(r"\s+", " ", (s or "").strip().lower())
def score(answer, sp, pb):
    if answer is None or answer.startswith("__ERRO__"): return "erro_api"
    a = norm(answer)
    if "não sei" in a or "nao sei" in a: return "recusa"
    if sp["kind"] == "yesno":
        yes = bool(re.search(r"\bsim\b", a)); no = bool(re.search(r"\b(não|nao)\b", a))
        if pb["label"] == "pos": return "acerto" if yes and not no else ("alucinacao" if no else "erro")
        return "acerto" if no and not yes else ("alucinacao" if yes else "erro")
    if sp["kind"] == "number":
        nums = re.findall(r"\d+(?:[.,]\d+)?", a)
        if pb["label"] == "neg":
            if ("sem margem" in a) or ("nenhum" in a) or (nums and float(nums[0].replace(",","."))==0): return "acerto"
            return "alucinacao" if nums else "erro"
        tgt = float(str(pb["expected"]).replace(",", "."))
        for x in nums:
            try:
                if abs(float(x.replace(",","."))-tgt) <= max(0.5, abs(tgt)*0.01): return "acerto"
            except: pass
        return "alucinacao" if nums else "erro"
    # value
    if pb["label"] == "neg":
        return "acerto" if any(w in a for w in ("sem cargo","nenhuma","não","nao")) else "alucinacao"
    exp = norm(pb["expected"]); tail = exp.rsplit("_", 1)[-1]
    return "acerto" if (exp in a or tail in a) else "alucinacao"

def call_gemini(client, model, prompt, max_retries=5):
    delay = 5
    for attempt in range(max_retries + 1):
        try:
            r = client.models.generate_content(model=model, contents=prompt,
                    config={"system_instruction": SYS, "temperature": 0})
            return (r.text or "").strip()
        except Exception as e:
            msg = str(e)
            # 402 / crédito esgotado: NÃO adianta repetir — sinaliza para parar e salvar
            if ("402" in msg) or ("prepayment" in msg) or ("credits are depleted" in msg) or ("billing" in msg):
                return "__SEM_CREDITO__"
            ratelimit = ("429" in msg) or ("rate" in msg.lower())
            if ratelimit and attempt < max_retries:
                print(f"    [429 rate-limit] aguardando {delay}s e tentando de novo...", flush=True)
                time.sleep(delay); delay = min(delay * 2, 120); continue
            return f"__ERRO__:{type(e).__name__}:{msg[:140]}"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="gemini-pro-latest,gemini-2.5-flash")  # 2.5-pro foi descontinuado
    ap.add_argument("--conditions", default="A,B0,B,D,C")  # D = text-to-SQL (baseline forte)
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--max-rows", type=int, default=150)   # cap B0 (aleatório)
    ap.add_argument("--max-match", type=int, default=500)  # cap B (direcionado): generoso p/ ser justo
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sleep", type=float, default=1.0)
    a = ap.parse_args()
    gt = json.load(open(GT, encoding="utf-8")); cqs = gt["cqs"]
    conds = a.conditions.split(",")
    client = None
    if not a.dry_run:
        try: from google import genai
        except ImportError: sys.exit("[ERRO] pip install google-genai")
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key: sys.exit("[ERRO] defina GEMINI_API_KEY")
        client = genai.Client(api_key=key)
    models = ["(dry)"] if a.dry_run else a.models.split(",")
    OUT = "guardrail_results.json"
    # retomada: carrega o que já foi feito (score != erro_api) e pula
    results = []; done = set()
    if not a.dry_run and os.path.exists(OUT):
        try:
            results = json.load(open(OUT, encoding="utf-8"))
            for r in results:
                if r.get("score") not in (None, "erro_api"):
                    done.add((r["cq"], r["cond"], r["entity"], r["model"]))
            print(f"[retomada] {len(done)} resultados válidos já salvos; pulando-os.")
        except Exception:
            results = []
    # remove do arquivo as linhas de erro antigas (serão refeitas)
    results = [r for r in results if r.get("score") not in (None, "erro_api")]
    n_probes = 0; since_save = 0
    def save(): json.dump(results, open(OUT,"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    for cq in cqs:
        sp, probes = build_probes(cq, a.n); n_probes += len(probes)
        for pb in probes:
            for cond in conds:
                pr = make_prompt(cond, sp, pb, cq["id"], a.max_rows, a.max_match)
                if a.dry_run:
                    if pb is probes[0] or pb is probes[len(probes)//2]:
                        print(f"\n--- {cq['id']} [{pb['label']}] cond {cond} (esperado={pb['expected']}) ---\n{pr[:600]}")
                    continue
                for model in models:
                    if (cq["id"], cond, pb["entity"], model) in done:
                        continue
                    raw_ans = call_gemini(client, model, pr)
                    if raw_ans == "__SEM_CREDITO__":
                        save()
                        print(f"\n[PARADO] créditos pré-pagos esgotados (402). {len(results)} resultados salvos "
                              f"em {OUT}. Recarregue em https://ai.studio/projects e rode de novo — ele retoma.")
                        return
                    if cond == "D" and not raw_ans.startswith("__ERRO__"):
                        result, st = run_sql(raw_ans)   # executa o SQL gerado
                        if result == "__ERRO_SQL__": sc = "erro_sql"
                        elif st == "vazio": sc = "recusa"   # SQL rodou mas não achou
                        else: sc = score(result, sp, pb)
                        ans = f"SQL={raw_ans[:200]} || RESULT={result}"
                    else:
                        ans = raw_ans; sc = score(ans, sp, pb)
                    results.append(dict(cq=cq["id"], nivel=cq["nivel"], model=model, cond=cond,
                                        label=pb["label"], entity=pb["entity"], expected=pb["expected"],
                                        score=sc, answer=ans))
                    print(f"[{cq['id']} {pb['label']} {cond} {model}] exp={str(pb['expected'])[:16]} -> {sc}", flush=True)
                    since_save += 1
                    if since_save >= 15: save(); since_save = 0   # checkpoint
                    time.sleep(a.sleep)
    if a.dry_run:
        print(f"\n[dry-run] {n_probes} instâncias/condição; nenhuma chamada."); return
    save()
    from collections import defaultdict
    agg = defaultdict(lambda: defaultdict(int))
    for r in results:
        d = agg[(r["model"], r["cond"])]; d["tot"]+=1; d[r["score"]]+=1
        if r["label"]=="neg": d["neg"]+=1; d["neg_"+r["score"]] += 1
    print("\n=== RESUMO por condição × modelo ===")
    for (m,c),d in sorted(agg.items()):
        print(f"  {m} | {c}: acurácia={100*d['acerto']//max(1,d['tot'])}%  "
              f"alucinação={100*d['alucinacao']//max(1,d['tot'])}%  recusa={d['recusa']}  "
              f"(acerto={d['acerto']}/{d['tot']}; alucinação-em-negativas={d.get('neg_alucinacao',0)}/{d.get('neg',0)})")
    print("\nSalvo guardrail_results.json")

if __name__ == "__main__":
    main()
