#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Segundo dataset (generalização): Northwind (ERP público) espelhando a CorpOnto.
Constrói a TBox programaticamente (classes, props, classe de limiar paramétrica na
MEDIANA do valor do pedido) e popula a partir de northwind.db. Gera northwind_real.owl.

Espelhamento com a the company:
  Employee/Title  ~ NWEmployee/hasTitle      (lookup de 'cargo')
  Opportunity/Project ~ NWOrder              (entidade central)
  Allocation (reificada) ~ NWOrderLine       (item de pedido reificado)
  margem realizada (soma) ~ orderTotal        (soma dos itens)
  classe de limiar na mediana ~ OrderAboveMedianValue

Uso: python northwind_build.py            -> northwind_real.owl
     python northwind_build.py --max-lines 120000   (cap de order-lines p/ ABox leve)
"""
import sqlite3, sys, time, re, argparse, statistics as st
import owlready2 as o2

DB = "northwind.db"
slug = lambda s: re.sub(r'[^0-9A-Za-z_]+', '_', str(s)).strip('_') or "x"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-lines", type=int, default=120000)  # paridade ~ c/ the company
    a = ap.parse_args()
    con = sqlite3.connect(DB); cur = con.cursor()
    # total por pedido e mediana (limiar paramétrico)
    tot = {oid: v for oid, v in cur.execute(
        'SELECT OrderID, ROUND(SUM(UnitPrice*Quantity*(1-Discount)),2) FROM "Order Details" GROUP BY OrderID')}
    MED = round(st.median(sorted(tot.values())), 2)

    onto = o2.get_ontology("http://example.org/northwind#")
    with onto:
        class NWEmployee(o2.Thing): pass
        class NWCustomer(o2.Thing): pass
        class NWOrder(o2.Thing): pass
        class NWProduct(o2.Thing): pass
        class NWOrderLine(o2.Thing): pass
        class handledBy(o2.ObjectProperty): pass          # NWOrder -> NWEmployee
        class placedBy(o2.ObjectProperty): pass           # NWOrder -> NWCustomer
        class lineOf(o2.ObjectProperty): pass             # NWOrderLine -> NWOrder
        class ofProduct(o2.ObjectProperty): pass          # NWOrderLine -> NWProduct
        class hasTitle(o2.DataProperty, o2.FunctionalProperty): range = [str]
        class hasNameNW(o2.DataProperty, o2.FunctionalProperty): range = [str]
        class orderTotal(o2.DataProperty, o2.FunctionalProperty): range = [float]
        class lineAmount(o2.DataProperty, o2.FunctionalProperty): range = [float]
        # CLASSE DE LIMIAR PARAMÉTRICA (dispara raciocínio de datatype, como na CorpOnto)
        class OrderAboveMedianValue(o2.Thing):
            equivalent_to = [NWOrder & orderTotal.some(o2.ConstrainedDatatype(float, min_exclusive=MED))]
        class OrderBelowMedianValue(o2.Thing):
            equivalent_to = [NWOrder & orderTotal.some(o2.ConstrainedDatatype(float, max_inclusive=MED))]

    t0 = time.perf_counter()
    emp = {}
    for r in cur.execute("SELECT EmployeeID, FirstName, LastName, Title FROM Employees"):
        e = onto.NWEmployee("Employee_%s" % r[0]); emp[r[0]] = e
        e.hasNameNW = f"{r[1]} {r[2]}"
        if r[3]: e.hasTitle = r[3]
    cust = {}
    for r in cur.execute("SELECT CustomerID, CompanyName FROM Customers"):
        c = onto.NWCustomer("Customer_%s" % slug(r[0])); cust[r[0]] = c; c.hasNameNW = r[1] or ""
    prod = {}
    for r in cur.execute("SELECT ProductID, ProductName FROM Products"):
        p = onto.NWProduct("Product_%s" % r[0]); prod[r[0]] = p; p.hasNameNW = r[1] or ""
    order = {}
    for r in cur.execute("SELECT OrderID, CustomerID, EmployeeID FROM Orders"):
        oid = r[0]
        o = onto.NWOrder("Order_%s" % oid); order[oid] = o
        if r[1] in cust: o.placedBy = [cust[r[1]]]
        if r[2] in emp: o.handledBy = [emp[r[2]]]
        if oid in tot: o.orderTotal = float(tot[oid])
    n = 0
    for r in cur.execute('SELECT rowid, OrderID, ProductID, UnitPrice, Quantity, Discount FROM "Order Details"'):
        if n >= a.max_lines: break
        ln = onto.NWOrderLine("OrderLine_%s" % r[0])
        if r[1] in order: ln.lineOf = [order[r[1]]]
        if r[2] in prod: ln.ofProduct = [prod[r[2]]]
        ln.lineAmount = float(round(r[3]*r[4]*(1-r[5]), 2)); n += 1
    con.close()
    print(f"ETL Northwind OK em {time.perf_counter()-t0:.1f}s | indivíduos: {len(list(onto.individuals()))}")
    print(f"  Employees={len(emp)} Customers={len(cust)} Products={len(prod)} Orders={len(order)} OrderLines={n}")
    print(f"  limiar mediana = {MED}")
    onto.save(file="northwind_real.owl", format="rdfxml")
    print("[nw] salvo northwind_real.owl")
    # CQs via SPARQL
    import rdflib
    g = rdflib.Graph(); g.parse("northwind_real.owl"); NS = "http://example.org/northwind#"
    P = f"PREFIX : <{NS}>\n"
    for q, lab in [
      (P+"SELECT (COUNT(DISTINCT ?o) AS ?n) WHERE {?o a :NWOrder; :placedBy ?c}", "Pedidos com cliente"),
      (P+"SELECT (COUNT(DISTINCT ?o) AS ?n) WHERE {?o a :NWOrder; :handledBy ?e. ?e :hasTitle ?t}", "Pedidos tratados por alguém com título"),
      (P+"SELECT (COUNT(DISTINCT ?l) AS ?n) WHERE {?l a :NWOrderLine; :lineOf ?o}", "OrderLines ligadas a pedido"),
      (P+f"SELECT (COUNT(DISTINCT ?o) AS ?n) WHERE {{?o a :NWOrder; :orderTotal ?v. FILTER(?v>{MED})}}", f"OrderAboveMedianValue(>{MED}) via SPARQL"),
      (P+f"SELECT (COUNT(DISTINCT ?o) AS ?n) WHERE {{?o a :NWOrder; :orderTotal ?v. FILTER(?v<={MED})}}", "OrderBelowMedianValue via SPARQL")]:
        for row in g.query(q): print(f"  {lab}: {int(row[0])}")

if __name__ == "__main__":
    main()
