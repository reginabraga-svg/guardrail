import re,csv,os,sys
# caminho do dump: 1º argumento, ou procura nos locais usuais
_cand=[sys.argv[1]] if len(sys.argv)>1 else []
_cand+=["source_dump.sql","newdata/source_dump.sql"]
F=next((p for p in _cand if os.path.exists(p)),_cand[-1])
OUT="deid_out"; os.makedirs(OUT,exist_ok=True)
if not os.path.exists(F):
    sys.exit(f"[ERRO] dump nao encontrado: {F}\nUse: python deid_source.py <caminho_do_dump.sql>")
print(f"[deid] lendo {F}")
PN="PN";PID="PID";CO="CO";PA="PA";PR="PR";CPF="CPF";YR="YR";DROP="DROP";KEEP="KEEP";EM="EM";MT="MT"
CFG={
 "opportunity":{"proprietario":DROP,"email_proprietario_da_oportunidade":EM,"responsavel_proposta_comercial":PN,"responsavel_operacao":PN,"Cliente":CO,"summary":DROP,"observacoes":DROP,"valor_total_prup_bruto":KEEP},
 "opportunity_opp":{"proprietario":DROP,"email_proprietario_da_oportunidade":EM,"Cliente":CO,"summary":DROP,"observacoes":DROP},
 "bbs_ahgora_colaborador":{"matricula":MT,"email":EM,"nome":PN},
 "bbs_ahgora_apuracao_diaria":{"matricula":MT},
 "bbs_worklog_avaliacao_diaria":{"email_colaborador":EM},
 "user_source":{"email":EM,"nome":PN},
 "contrato":{"nome_cliente":CO},
 "folha":{"nome_funcionario":PN,"nome_empresa":CO,"person_fk":PN},
 "project":{"name":PR},
 "allocation":{"person_fk":PID,"comment":DROP},
 "person":{"id":PID,"name":PN,"cpf":CPF,"email":DROP,"account_id":DROP},
 "colaboradores":{"Id":PID,"Nome":PN,"Email":DROP,"Nome_Login":PN,"Salário":DROP,"Data_de_Nascimento":YR,"CPF":CPF,"CodigoSAP":PID,"Supervisor":PN,"Telefone":DROP,"Celular":DROP,"Nacionalidade":DROP,"Educação":DROP,"Conta_Bancária":DROP,"Contato_de_Emergência":DROP,"Forma_de_Pagamento":DROP},
 "cargo":{"nome":KEEP,"missao":DROP},"carreira":{"nome":KEEP},
 "client":{"nome":CO,"razao_social":CO,"cnpj":CPF,"responsavel_cliente":PN,"telefone":DROP,"endereco_cobranca":DROP,"descricao":DROP,"inscricao_estadual":DROP,"inscricao_municipal":DROP,"website":DROP},
 "nota_fiscal":{"relator":PN,"cliente":CO,"descricao":DROP},
 "custo_mes":{"Nome":PN,"CPF":CPF,"Nome_Login":PN,"Salário_Bruto":DROP,"Salário_Líquido":DROP},
 "custo_func":{"Nome":PN,"CPF":CPF,"Nome_Login":PN,"Salário_Bruto":DROP,"Salário_Líquido":DROP},
 "month_allocation":{"person":PID,"salario_bruto":DROP,"salario_liquido":DROP},
 "orcado_custos_despesas":{"nome_do_item":DROP,"observacao":DROP,"projeto":PR},
 "previas":{"colaborador_fk":PN,"assignee_fk":PN,"vendedor_fk":PN,"resp_medicao_pessoa_fk":PN,"projeto_fk":PR,"cliente_fornecedor_fk":PA,"numero_venda_conta_azul":DROP,"descricao":DROP,"resolucao":DROP,"valor_liquido":KEEP},
 "transacao":{"nome_parceiro":PA,"descricao":DROP,"nome_cta_contab":KEEP,"nome_cta_contra":KEEP},
 "fluxo_caixa":{"Cliente_Fornecedor":PA,"Descrição":DROP,"Observação":DROP},
}
SENS=re.compile(r"nome|name|cpf|cnpj|email|e_?mail|matricula|sal[aá]rio|salary|remunera|telefone|celular|phone|nascimento|birth|endereco|address|razao|responsavel|proprietario|relator|card_name|parceiro|login|supervisor|liquid|bruto|observ|descri|coment|contato|emergenc|parente|conjuge|dependente|nacional|educac|conta_banc|forma_de_pag|banco|agencia|pix|sap\b|codigosap",re.I)
pd={};idd={};cd={};prd={};emd={};mtd={}
def tok(d,v,p):
    v=(v or "").strip()
    if v in("","\\N"):return ""
    if v not in d:d[v]=f"{p}_{len(d)+1:04d}"
    return d[v]
def yr(v):
    m=re.search(r"(19|20)\d{2}",v or "");return m.group(0) if m else ""
def blocks():
    hdr=re.compile(r'^\s*COPY\s+(?:public\.)?"?(\w+)"?\s*\(([^)]*)\)\s*FROM stdin',re.I)
    with open(F,encoding="utf-8",errors="replace") as fh:
        cur=None;cols=None;rows=[]
        for line in fh:
            if cur is None:
                m=hdr.match(line)
                if m:cur=m.group(1);cols=[c.strip().strip('"') for c in m.group(2).split(",")];rows=[]
                continue
            if line.startswith("\\."):yield cur,cols,rows;cur=None;continue
            rows.append(line.rstrip("\n").split("\t"))
rep=[]
for t,cols,rows in blocks():
    if t not in CFG:continue
    cfg=CFG[t];act={}
    for i,c in enumerate(cols):
        a=cfg.get(c)
        if a is None and re.search(r"person_fk|_login$|^login$|proprietario|colaborador_fk",c,re.I):a=PN
        if a is None and SENS.search(c):a=DROP
        act[i]=a
    keep=[i for i in range(len(cols)) if act[i]!=DROP]
    with open(f"{OUT}/{t}.csv","w",newline="",encoding="utf-8") as fo:
        w=csv.writer(fo);w.writerow([cols[i] for i in keep])
        for r in rows:
            o=[]
            for i in keep:
                v=r[i] if i<len(r) else "\\N";a=act[i]
                if a==PN:v=tok(pd,v,"Person")
                elif a==PID:v=tok(idd,v,"Pid")
                elif a==CO:v=tok(cd,v,"Client")
                elif a==PA:v=tok(cd,v,"Party")
                elif a==PR:v=tok(prd,v,"Project")
                elif a==EM:v=tok(emd,v,"Emp")
                elif a==MT:v=tok(mtd,v,"Mat")
                elif a==CPF:v="***" if v not in("","\\N") else ""
                elif a==YR:v=yr(v)
                o.append("" if v=="\\N" else v)
            w.writerow(o)
    rep.append((t,len(rows),len(keep),[cols[i] for i in range(len(cols)) if act[i]==DROP]))
print("=== DE-ID FINAL (uso local) ===")
for t,nr,nc,dr in rep:
    print(f"[{t}] {nr} linhas, {nc} cols | removidas: {', '.join(dr) if dr else '—'}")
print(f"\npseudônimos: pessoas={len(pd)} ids={len(idd)} empresas/partes={len(cd)} projetos={len(prd)} emails={len(emd)} matriculas={len(mtd)}")
