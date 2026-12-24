import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import sincronizar_licitaciones as sync
from test_sincronizacion_auditoria import fila_base

ORD, MEN = "perfil_plataforma", "contrato_menor"
INITS = {ORD: "2026-08-20T08:00:00+00:00", MEN: "2026-08-20T09:00:00+00:00"}
NUEVA = "2026-08-21T11:00:00+00:00"


class Fuentes(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        self.db = Path(self.temporal.name) / "base.db"
        self.metadata = Path(self.temporal.name) / "estado.json"
        self.metadata.write_text(json.dumps({
            "feed_incremental_actualizado_hasta": INITS[ORD],
            "feed_incremental_sincronizado_en": "previa_ordinarias",
            "feed_menores_actualizado_hasta": INITS[MEN],
            "feed_menores_sincronizado_en": "previa_menores",
        }))
        with sqlite3.connect(self.db) as db:
            defs = [f"{c} TEXT" + (" PRIMARY KEY" if c == "id" else "") for c in sync.COLUMNAS_FUENTE]
            db.execute(f"CREATE TABLE licitaciones ({','.join(defs)})")
            for origen in (ORD, MEN):
                fila = self.fila("ya_"+origen, origen, INITS[origen])
                db.execute(
                    "INSERT INTO licitaciones VALUES ("+",".join("?" for _ in defs)+")",
                    [fila.get(k) for k in sync.COLUMNAS_FUENTE],
                )

    @staticmethod
    def fila(id, origen, fecha=NUEVA):
        return fila_base(id) | {
            "origen": origen,
            "codigo_nuts": "ES523",
            "provincia": "Valencia",
            "comunidad_autonoma": "Comunitat Valenciana",
            "fecha_publicacion": "2026-08-21",
            "fecha_adjudicacion": "2026-08-21",
            "fecha_actualizacion": fecha,
        }

    def run_sync(self, capturas, **kwargs):
        self.checkpoints = {}
        def descarga(checkpoint, feed_url=None, origen=ORD, **_):
            self.checkpoints[origen] = checkpoint.isoformat()
            lectura = capturas[origen]
            if isinstance(lectura, Exception):
                raise lectura
            return lectura
        with patch.object(sync, "descargar_incremento", side_effect=descarga):
            return sync.sincronizar(self.db, metadata_path=self.metadata, **kwargs)

    def estado(self):
        return json.loads(self.metadata.read_text())

    def filas(self, origen):
        with sqlite3.connect(self.db) as db:
            return db.execute("SELECT id,estado,fecha_actualizacion FROM licitaciones WHERE origen=? ORDER BY id", (origen,)).fetchall()

    def test_error_ordinarias_no_impide_publicar_menores(self):
        originales = self.filas(ORD)
        res = self.run_sync({ORD: RuntimeError("timeout"),
            MEN: ([self.fila("nuevo_menor", MEN)], [], [], NUEVA)})
        self.assertEqual(self.filas(ORD), originales)
        self.assertEqual(len(self.filas(MEN)), 2)
        m = self.estado()
        self.assertEqual(m["feed_incremental_actualizado_hasta"], INITS[ORD])
        self.assertEqual(m["feed_incremental_sincronizado_en"], "previa_ordinarias")
        self.assertEqual(m["feed_menores_actualizado_hasta"], NUEVA)
        self.assertEqual(m["estado_fuentes"][ORD]["estado"], "error")
        self.assertTrue(res["conciliacion"]["cuadra"])

    def test_error_menores_no_impide_publicar_ordinarias(self):
        originales = self.filas(MEN)
        res = self.run_sync({MEN: RuntimeError("timeout"),
            ORD: ([self.fila("nueva_ordinaria", ORD)], [], [], NUEVA)})
        self.assertEqual(self.filas(MEN), originales)
        self.assertEqual(len(self.filas(ORD)), 2)
        self.assertEqual(self.estado()["feed_menores_sincronizado_en"], "previa_menores")
        self.assertTrue(res["estado_fuentes"][ORD]["aplicable"])

    def test_fuente_validada_pero_atrasada(self):
        res = self.run_sync({
            ORD: ([], [], [], INITS[ORD]),
            MEN: ([self.fila("nuevo", MEN)], [], [], NUEVA),
        })
        self.assertEqual(res["estado_fuentes"][ORD]["estado"], "atrasada")
        self.assertEqual(self.estado()["feed_incremental_actualizado_hasta"], INITS[ORD])
        self.assertEqual(self.estado()["feed_menores_actualizado_hasta"], NUEVA)

    def test_retroceso_no_borra_marca_incluso_en_auditoria(self):
        viejo = "2026-08-18T00:00:00+00:00"
        res = self.run_sync({
            ORD: ([self.fila("retrocedida", ORD, viejo)], [], [], viejo),
            MEN: ([], [], [], NUEVA),
        }, desde_inicio=True)
        self.assertEqual(self.checkpoints[ORD], sync.INICIO_HISTORICO[ORD].isoformat())
        self.assertEqual(self.estado()["feed_incremental_actualizado_hasta"], INITS[ORD])
        self.assertEqual(res["estado_fuentes"][ORD]["fecha_fuente_recibida"], viejo)
        self.assertEqual(res["estado_fuentes"][ORD]["estado"], "retroceso")
        self.assertNotIn("retrocedida", {fila[0] for fila in self.filas(ORD)})

    def test_recupera_desde_punto_valido_sin_duplicar(self):
        self.run_sync({ORD: RuntimeError("primera página no disponible"), MEN:([], [], [], NUEVA)})
        novedad = ([self.fila("recuperada", ORD)], [], [], NUEVA)
        self.run_sync({ORD:novedad, MEN:([], [], [], NUEVA)})
        self.assertEqual(self.checkpoints[ORD], INITS[ORD])
        self.run_sync({ORD:novedad, MEN:([], [], [], NUEVA)})
        self.assertEqual(self.checkpoints[ORD], NUEVA)
        self.assertEqual([x[0] for x in self.filas(ORD)].count("recuperada"), 1)

    def test_corte_ausente_y_otra_fuente_caida_conservan_datos(self):
        originales = self.filas(ORD), self.filas(MEN)
        res = self.run_sync({ORD: ([], [], [], None), MEN: RuntimeError("timeout")})
        self.assertFalse(any(f["aplicable"] for f in res["estado_fuentes"].values()))
        self.assertEqual(originales, (self.filas(ORD), self.filas(MEN)))
        self.assertEqual(self.estado()["feed_incremental_actualizado_hasta"], INITS[ORD])
        self.assertEqual(self.estado()["feed_menores_actualizado_hasta"], INITS[MEN])

    def test_no_pisa_una_fuente_desde_otra(self):
        id = "ya_"+ORD
        previas = self.filas(ORD)
        fila_mismo_id = self.fila(id, MEN)
        baja_de_menores = {"id":id, "estado":"CERR", "fecha_actualizacion":NUEVA}
        res = self.run_sync({ORD:([], [], [], NUEVA), MEN:([fila_mismo_id],[baja_de_menores],[],NUEVA)})
        self.assertEqual(self.filas(ORD), previas)
        self.assertEqual(res["descartadas_por_motivo"]["identificador_de_otra_fuente"], 1)
        self.assertEqual(res["bajas"],0)

    def test_metadata_distingue_cabecera_y_ultima_entrada_real(self):
        res = self.run_sync({ORD: ([self.fila("nueva", ORD)], [], [], NUEVA),
                            MEN: RuntimeError("timeout")})
        m = self.estado()
        self.assertEqual(m["feed_incremental_ultima_entrada"], NUEVA)
        self.assertEqual(m["feed_incremental_ultima_entrada_en_base"], NUEVA)
        self.assertEqual(m["feed_menores_ultima_entrada_en_base"], INITS[MEN])
        self.assertEqual(res["estado_fuentes"][ORD]["total_en_base"], 2)
        self.assertEqual(res["estado_fuentes"][MEN]["total_en_base"], 1)
