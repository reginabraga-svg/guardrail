import owlready2 as o2, os, csv, time, re, sys
OWX=sys.argv[1] if len(sys.argv)>1 else "CorpOnto.owx"
if not os.path.exists(OWX): sys.exit(f"[ERRO] ontologia nao encontrada: {OWX}\nUse: python etl_corponto_real.py [CorpOnto.owx]")
if not os.path.isdir("deid_out"): sys.exit("[ERRO] pasta deid_out/ ausente — rode deid_source.py antes")
onto=o2.get_ontology("file://"+os.path.abspath(OWX)).load(); NS=onto.base_iri
print(f"[etl] ontologia {OWX}")
C=lambda n: getattr(onto,n)
slug=lambda s: re.sub(r'[^0-9A-Za-z_]+','_',str(s)).strip('_') or "x"
def setp(ind,prop,val):
    p=getattr(onto,prop)
    if o2.FunctionalProperty in p.is_a: setattr(ind,prop,val)
    else:
        try: getattr(ind,prop).append(val)
        except: setattr(ind,prop,[val])
def rows(fn):
    with open(f"deid_out/{fn}",encoding="utf-8") as f:
        for r in csv.DictReader(f): yield r
def num(v):
    try: return float(str(v).replace(",","."))
    except: return None
t0=time.perf_counter()
with onto:
    for _i in list(onto.individuals()): o2.destroy_entity(_i)  # TBox puro: remove ABox sintético
    # extensão de TBox: reificação da alocação (Employee × Project × horas × período)
    class Allocation(o2.Thing): pass
    class allocationInvolvesEmployee(o2.ObjectProperty): pass
    class allocationOnProject(o2.ObjectProperty): pass
    class allocationPeriod(o2.DataProperty): pass
    prof={}
    for r in rows("colaboradores.csv"):
        cg=(r.get("Cargo") or "").strip()
        if cg and cg not in prof:
            p=C("Profile")("Profile_"+str(len(prof)+1).zfill(2)); setp(p,"hasName",cg); prof[cg]=p
    # ponte nome(token)->cargo a partir de colaboradores (tabela que tem o Cargo)
    name2cargo={}
    for r in rows("colaboradores.csv"):
        nm=(r.get("Nome") or "").strip(); cg=(r.get("Cargo") or "").strip()
        if nm and cg: name2cargo[nm]=cg
    # Employee a partir de PERSON: é a tabela que a allocation referencia (login) e
    # que carrega custo/hora. Cargo vem de colaboradores pela ponte de nome.
    emp={}; with_cargo=0
    for r in rows("person.csv"):
        pid=(r.get("id") or "").strip()
        if not pid: continue
        e=C("Employee")("Employee_"+slug(pid))
        nm=(r.get("name") or "").strip()
        if nm: setp(e,"hasName",nm)
        cg=name2cargo.get(nm)
        if cg in prof: setp(e,"hasProfile",prof[cg]); with_cargo+=1
        hv=num(r.get("hourly_value"))        # unidade a validar (ver README)
        if hv is not None: setp(e,"hourlyCost",hv)
        tc=num(r.get("total_cost"))
        if tc is not None: setp(e,"hasCost",tc)
        emp[pid]=e
    # margem REALIZADA (R$) agregada por oportunidade, de previas.margem_vendida
    # (opportunity.margem_servico vem 100% nula; margem esperada/percentual pendente
    #  de validação com a empresa — ver README)
    margem_real={}
    for r in rows("previas.csv"):
        code=(r.get("numero_oportunidade_fk") or "").strip()
        mg=num(r.get("margem_vendida"))
        if code and mg is not None: margem_real[code]=margem_real.get(code,0.0)+mg
    opp={}
    for r in rows("opportunity.csv"):
        nr=(r.get("nr_oportunidade") or "").strip()
        if not nr: continue
        ind=C("Opportunity")("Opportunity_"+slug(nr))
        em=num(r.get("margem_servico"))          # fica vazio neste dataset
        if em is not None: setp(ind,"expectedMargin",em)
        if nr in margem_real: setp(ind,"hasRealMargin",round(margem_real[nr],2))  # R$, realizada
        tv=num(r.get("valor_total_oportunidade"))
        if tv is not None: setp(ind,"totalValue",tv)
        opp[nr]=ind
    proj={}
    for r in rows("project.csv"):
        sk=(r.get("sk_project_id") or "").strip()   # PK real (id tem só 136 p/ 572)
        if not sk: continue
        pr=C("Project")("Project_"+slug(sk))
        nro=(r.get("nr_oportunity") or "").strip()
        if nro in opp: setp(pr,"projectRelatedToOpportunity",opp[nro])
        proj[sk]=pr
    for r in rows("client.csv"):
        tok=(r.get("nome") or "").strip()  # já pseudonimizado Client_NNNN
        if tok: setp(C("Customer")("Customer_"+slug(tok)),"hasName",tok)
    # reificação: cada linha de allocation vira um indivíduo Allocation ligado a
    # Employee e Project, com horas e competência — preserva o vínculo com o projeto
    n=0; a_proj=0; a_emp=0
    for r in rows("allocation.csv"):
        aid=(r.get("id") or "").strip() or str(n)
        a=C("Allocation")("Allocation_"+slug(aid))
        e=emp.get((r.get("person_fk") or "").strip())
        if e is not None: setp(a,"allocationInvolvesEmployee",e); a_emp+=1
        pr=proj.get((r.get("sk_project_fk") or "").strip())
        if pr is not None: setp(a,"allocationOnProject",pr); a_proj+=1
        hrs=num(r.get("time_spent_hours"))
        if hrs is not None: setp(a,"allocatedHours",hrs)
        comp=(r.get("competencia") or "").strip()
        if comp: setp(a,"allocationPeriod",comp)
        n+=1
print(f"ETL OK em {time.perf_counter()-t0:.1f}s | indivíduos: {len(list(onto.individuals()))} | alocações reificadas: {n}")
print(f"  Profiles={len(prof)} Employees={len(emp)} (com cargo={with_cargo}) Opportunities={len(opp)} Projects={len(proj)}")
print(f"  Allocation ligada a Employee={a_emp} a Project={a_proj}")
onto.save(file="CorpOnto_real.owl",format="rdfxml")
print("[etl] salvo CorpOnto_real.owl")
import rdflib
g=rdflib.Graph(); g.parse("CorpOnto_real.owl")
for q,lab in [
 (f"PREFIX : <{NS}> SELECT (COUNT(DISTINCT ?p) AS ?n) WHERE {{?p a :Project. ?p :projectRelatedToOpportunity ?o}}","CQ3 projetos ligados a oportunidade"),
 (f"PREFIX : <{NS}> SELECT (COUNT(?o) AS ?n) WHERE {{?o a :Opportunity. ?o :hasRealMargin ?m}}","Oport. c/ margem realizada (R$)"),
 (f"PREFIX : <{NS}> SELECT (COUNT(DISTINCT ?p) AS ?n) WHERE {{?p a :Project. ?p :projectRelatedToOpportunity ?o. ?o :hasRealMargin ?m}}","Projetos com margem realizada (via oportunidade)"),
 (f"PREFIX : <{NS}> SELECT (COUNT(DISTINCT ?e) AS ?n) WHERE {{?e a :Employee. ?e :hasProfile ?p}}","Employees com Profile"),
 (f"PREFIX : <{NS}> SELECT (COUNT(DISTINCT ?e) AS ?n) WHERE {{?e a :Employee. ?e :hourlyCost ?c}}","Employees com custo-hora"),
 (f"PREFIX : <{NS}> SELECT (COUNT(DISTINCT ?e) AS ?n) WHERE {{?a a :Allocation. ?a :allocationInvolvesEmployee ?e}}","Employees com alguma alocação (via Allocation)"),
 (f"PREFIX : <{NS}> SELECT (COUNT(DISTINCT ?p) AS ?n) WHERE {{?a a :Allocation. ?a :allocationOnProject ?p}}","Projetos com alguma alocação (multi-hop)"),
 (f"PREFIX : <{NS}> SELECT (COUNT(DISTINCT ?p) AS ?n) WHERE {{?a a :Allocation. ?a :allocationInvolvesEmployee ?e. ?a :allocationOnProject ?p. ?e :hasProfile ?prof}}","Projetos com alocação de alguém com cargo (B-multi-hop)")]:
    for row in g.query(q): print(f"  {lab}: {int(row.n)}")
