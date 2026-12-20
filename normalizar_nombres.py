#!/usr/bin/env python3
"""Normalización de nombres por código INE e identificador fiscal validado."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
import unicodedata
from openpyxl import load_workbook

ROOT = Path(__file__).parent
INE = ROOT/'municipios_ine_2026.xlsx'
PROV = {'alicante':'03','alacant':'03','castellon':'12','castello':'12','valencia':'46'}
NUTS = {'ES521':'03','ES522':'12','ES523':'46'}
SIN_MUNICIPIO = {'no disponible','no publicado','no consta','sin datos','municipio no publicado','sin municipio'}
CONTROLES_NIF = 'TRWAGMYFPDXBNJZSQVHLCKE'

def texto(valor):
    d=unicodedata.normalize('NFKD',str(valor or '')).casefold()
    return ' '.join(re.findall('[a-z0-9]+',''.join(a for a in d if not unicodedata.combining(a))))

def catalogo():
    w=load_workbook(INE,read_only=True)
    destinos=defaultdict(set)
    for prov in ('03','12','46'):
        for a,b,_,v in list(w[prov].values)[3:]:
            if not (a and b and v):continue
            for x in {v,*v.split('/'),'/'.join(reversed(v.split('/')))}:
                variantes={x}
                if ',' in x:
                    primer,art=(n.strip() for n in x.split(',',1))
                    variantes.add(art+' '+primer)
                for alias in variantes:
                    destinos[texto(alias)].add((prov+str(b).zfill(3),v))
    for alias,key in [('vilareal','vila real'),('villarreal','vila real'),('almazora','almassora')]:
        destinos[alias].update(destinos[key])
    return destinos

def municipio(fila,indice):
    old=fila['municipio']
    n=texto(old)
    if not n or n in SIN_MUNICIPIO:
        return None if n in SIN_MUNICIPIO else old, 'marcador' if n in SIN_MUNICIPIO else ''
    candidatos=set(indice.get(n,()))
    sufijo=re.fullmatch(r'(.+?)\s*\(([^()]+)\)\.?',str(old).strip())
    if not candidatos and sufijo and texto(sufijo[2]) in PROV:
        p=PROV[texto(sufijo[2])]
        candidatos={x for x in indice.get(texto(sufijo[1]),()) if x[0].startswith(p)}
    if not candidatos:
        return old,'sin_equivalencia'
    provincias={PROV[x] for x in (texto(a) for a in str(fila['provincia'] or '').split('/')) if x in PROV}
    nut=NUTS.get(str(fila['codigo_nuts'] or '').upper())
    if not provincias and nut:
        provincias={nut}
    if provincias:
        compatibles={x for x in candidatos if x[0][:2] in provincias}
        if not compatibles:
            return old,'provincia_no_coincide'
        candidatos=compatibles
    if len(candidatos)!=1:
        return old,'ambiguo'
    _,name=next(iter(candidatos))
    return name,'ine' if name!=old else ''

def nif(valor):
    id=re.sub(r'[\s.\-]','',str(valor or '').upper())
    if len(id)==11 and id.startswith('ES'):id=id[2:]
    if re.fullmatch(r'\d{8}[A-Z]',id):
        return id if CONTROLES_NIF[int(id[:8])%23]==id[8] else None
    if re.fullmatch(r'[XYZ]\d{7}[A-Z]',id):
        num=str('XYZ'.index(id[0]))+id[1:8]
        return id if CONTROLES_NIF[int(num)%23]==id[8] else None
    if not re.fullmatch(r'[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]',id):
        return None
    dig=list(map(int,id[1:8]))
    control=(10-(sum(dig[1::2])+sum(sum(map(int,str(2*d))) for d in dig[::2]))%10)%10
    alf='JABCDEFGHI'[control]
    if id[0] in 'ABEH': valido=(id[8]==str(control))
    elif id[0] in 'PQS': valido=(id[8]==alf)
    else: valido=id[8] in (str(control),alf)
    return id if valido else None

def es_ute(name):
    z=texto(name)
    return bool(re.match(r'^(?:ute|u t e|union temporal de empresas)\b',z))

def detalles(v):
    try:
        d=json.loads(v or '[]')
        return [x for x in d if isinstance(x,dict)] if isinstance(d,list) else []
    except (ValueError,TypeError):
        return []

def candidato(d):
    nom=' '.join(str(d.get('nombre') or '').split())
    id=nif(d.get('identificador')) if str(d.get('tipo_identificador') or '').upper().strip()=='NIF' else None
    return (id,nom) if id and nom and not es_ute(nom) and not id.startswith('U') else (None,nom)

DELEGACION=re.compile(r'\b(?:delegacion|sucursal|oficina|delegat|suc)\b')
SUFIJO=re.compile(r'\b(?:s\s*a\s*u?|s\s*l\s*u?|sociedad anonima|sociedad limitada|sociedad cooperativa|coop)\s*$')
def familia(nom):
    return SUFIJO.sub('',texto(nom)).strip()
def similitudes(n1,n2):
    a,b=set(familia(n1).split()),set(familia(n2).split())
    if not a or not b:return False
    return a<=b or b<=a or len(a&b)/max(len(a),len(b))>=0.60

def elegir(variantes):
    nombre,par=max(variantes.items(),key=lambda x:(not bool(DELEGACION.search(texto(x[0]))),x[1][0],bool(SUFIJO.search(texto(x[0]))),x[1][1],len(x[0]),x[0]))
    # Si hay grupos de nombres incompatibles y ninguno domina, no adivinar.
    if sum(v[0] for k,v in variantes.items() if not similitudes(k,nombre))*2 >= sum(v[0] for v in variantes.values()):
        return None
    return nombre

def normalizar_catalogo(conexion, origenes=None):
    """Actualiza solo los dos campos de presentación; no confirma la transacción."""
    lector = conexion.cursor()
    lector.row_factory = sqlite3.Row
    idx=catalogo()
    extra = ",origen" if origenes is not None else ""
    rows=[dict(row) for row in lector.execute(
        "select id,municipio,provincia,codigo_nuts,adjudicatario,adjudicatarios_detalle,fecha_actualizacion"
        + extra + " from licitaciones order by id"
    )]
    rep=Counter(); names=defaultdict(dict)
    for r in rows:
        vistos=set()
        for d in detalles(r['adjudicatarios_detalle']):
            id,nom=candidato(d)
            if not id:continue
            if (id,nom) in vistos:continue
            vistos.add((id,nom))
            score=names[id].setdefault(nom,[0,''])
            score[0]+=1
            score[1]=max(score[1],r['fecha_actualizacion'] or '')
    canon={id:n for id,v in names.items() if (n:=elegir(v))}
    rep['nif_validos_con_nombre']=len(names)
    rep['nif_con_variantes']=sum(len(v)>1 for v in names.values())
    rep['nif_sin_nombre_preferente']=len(names)-len(canon)
    nifs_por_alias = defaultdict(set)
    for id, variantes in names.items():
        for alias in variantes:
            nifs_por_alias[texto(alias)].add(id)
    ids_aplicados=set()
    for r in rows:
        if origenes is not None and r["origen"] not in origenes:
            continue
        lm,reason=municipio(r,idx)
        if lm!=r['municipio']:
            conexion.execute("update licitaciones set municipio=? where id=?",(lm,r['id']))
            rep['municipios_'+reason]+=1
        elif reason:
            rep['municipios_'+reason]+=1
        raw=r['adjudicatario']
        if not raw:continue
        por_nombre=defaultdict(set)
        nifs_fila=set()
        for d in detalles(r['adjudicatarios_detalle']):
            id,nom=candidato(d)
            if id:
                nifs_fila.add(id)
            if nom:
                # Un token coincidente con una UTE, entrada sin NIF o nombre atribuido
                # a dos identificadores no es seguro para reemplazar.
                por_nombre[texto(nom)].add(id)
        nuevos=[]
        for pieza in raw.split(' · '):
            clave = texto(pieza)
            ids = por_nombre.get(clave)
            if ids is None:
                # Si el campo ya fue normalizado por una versión anterior, conservar
                # el vínculo solo cuando este alias se atribuye a un único NIF
                # y ese NIF también figura en el detalle del mismo expediente.
                candidatos_globales = nifs_por_alias.get(clave, set())
                ids = candidatos_globales if len(candidatos_globales) == 1 and candidatos_globales <= nifs_fila else set()
            id=next(iter(ids)) if len(ids)==1 else None
            nom=canon.get(id,pieza)
            nuevos.append(nom)
            if nom!=pieza:
                ids_aplicados.add(id)
                rep['menciones_nif_normalizadas']+=1
        nuevo=' · '.join(nuevos)
        if nuevo!=raw:
            conexion.execute("update licitaciones set adjudicatario=? where id=?",(nuevo,r['id']))
            rep['fichas_adjudicatario_normalizadas']+=1
    rep['nif_con_cambios_aplicados']=len(ids_aplicados)
    return dict(rep)


def simular(origen, salida):
    ruta=Path(origen).resolve()
    estado=sha256(ruta.read_bytes()).hexdigest()
    salida=Path(salida).resolve()
    salida.touch(exist_ok=False)
    orig=sqlite3.connect(ruta.as_uri()+'?mode=ro', uri=True)
    out=sqlite3.connect(salida.as_uri()+'?mode=rw', uri=True)
    try:
        orig.backup(out)
        rep=normalizar_catalogo(out)
        out.commit()
        if out.execute('pragma integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('La copia no supera la comprobación SQLite')
        if sha256(ruta.read_bytes()).hexdigest() != estado:
            raise RuntimeError('La base de origen ha cambiado durante la prueba')
        out.execute('attach database ? as original',(ruta.as_uri()+'?mode=ro',))
        columnas=[x[1] for x in out.execute('pragma main.table_info(licitaciones)') if x[1] not in {'municipio','adjudicatario'}]
        comp=','.join('"'+x+'"' for x in columnas)
        for a,b in [('main','original'),('original','main')]:
            if out.execute(f'select {comp} from {a}.licitaciones except select {comp} from {b}.licitaciones limit 1').fetchone():
                raise RuntimeError('Hay diferencias fuera de municipio y adjudicatario')
        return rep
    finally:
        orig.close()
        out.close()


if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--origen',required=True)
    a.add_argument('--copia',required=True)
    args=a.parse_args()
    print(json.dumps(simular(args.origen,args.copia), ensure_ascii=False, indent=2))
