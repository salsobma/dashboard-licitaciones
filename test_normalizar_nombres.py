import json
import sqlite3
import unittest

from normalizar_nombres import catalogo, municipio, nif, candidato, elegir, normalizar_catalogo


class Nomenclatura(unittest.TestCase):
    def prueba_municipio(self):
        def resolver(valor, prov):
            return municipio({"municipio":valor,"provincia":prov,"codigo_nuts":None}, catalogo())
        self.assertEqual(resolver("ELCHE","Alicante"), ("Elx/Elche","ine"))
        self.assertEqual(resolver("Catarroja (Valencia)","Valencia"),("Catarroja","ine"))
        self.assertEqual(resolver("No disponible","Valencia"),(None,"marcador"))
        self.assertEqual(resolver("Valencia","Alicante"),("Valencia","provincia_no_coincide"))
        self.assertEqual(resolver("Alzira y Carlet","Valencia"),("Alzira y Carlet","sin_equivalencia"))

    def prueba_nif(self):
        self.assertEqual(nif("ES A-46015129"),"A46015129")
        self.assertIsNone(nif("A46015128"))
        self.assertIsNone(candidato({"tipo_identificador":"UTE","identificador":"A46015129","nombre":"UTE A y B"})[0])
        self.assertIsNone(candidato({"tipo_identificador":"NIF","identificador":"A46015129","nombre":"U.T.E. A y B"})[0])

    def prueba_conflicto(self):
        self.assertIsNone(elegir({"Dos nombres distantes":[4,"2026"],"Una identificación ajena":[4,"2025"]}))

    def test_normaliza_pero_no_une_sin_nif_y_es_idempotente(self):
        self.prueba_municipio()
        self.prueba_nif()
        self.prueba_conflicto()
        db=sqlite3.connect(":memory:")
        db.execute("""CREATE TABLE licitaciones(id text, municipio text, provincia text, codigo_nuts text,
           adjudicatario text, adjudicatarios_detalle text, fecha_actualizacion text)""")
        detalle=lambda nom,id,t:json.dumps([{"nombre":nom,"identificador":id,"tipo_identificador":t,"lote":"1"}])
        d1=detalle("PAVASAL EMPRESA CONSTRUCTORA, S.A.U.","A46015129","NIF")
        d2=detalle("Pavasal Empresa Constructora SA - Delegación Valencia","A46015129","NIF")
        d3=detalle("Pavasal Empresa Constructora SA - Delegación Valencia","","OTROS")
        for i,nom,raw in ((1,"PAVASAL EMPRESA CONSTRUCTORA, S.A.U.",d1),
                          (2,"Pavasal Empresa Constructora SA - Delegación Valencia",d2),
                          (3,"Pavasal Empresa Constructora SA - Delegación Valencia",d3)):
            db.execute("INSERT INTO licitaciones VALUES(?,?,?,?,?,?,?)",(str(i),"ELCHE","Alicante","ES521",nom,raw,"2026-12-20"))
        self.assertEqual(normalizar_catalogo(db)["fichas_adjudicatario_normalizadas"],1)
        self.assertEqual(list(db.execute("SELECT municipio,adjudicatario,adjudicatarios_detalle FROM licitaciones WHERE id='2'")),
                         [("Elx/Elche","PAVASAL EMPRESA CONSTRUCTORA, S.A.U.",d2)])
        self.assertEqual(db.execute("SELECT adjudicatarios_detalle FROM licitaciones WHERE id='3'").fetchone()[0],d3)
        self.assertNotIn("fichas_adjudicatario_normalizadas",normalizar_catalogo(db))
