import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import xml.etree.ElementTree as ET

from feed_parser import NAMESPACES, extraer_ubicacion_detallada
from municipios_ejecucion import resolver_municipio
from prueba_municipios_historico import simular
from sincronizar_licitaciones import evaluar_y_enriquecer

CAT = [
    ("vila real", "Vila-real", "12"), ("valencia", "València", "46"),
    ("serra", "Serra", "46"), ("oliva", "Oliva", "46"),
    ("gandia", "Gandia", "46"), ("catarroja", "Catarroja", "46"),
    ("albal", "Albal", "46"), ("silla", "Silla", "46"),
    ("carcaixent", "Carcaixent", "46"), ("burriana", "Borriana", "12"),
]
CP = {"46001": {"municipio":"València", "provincia":"Valencia/València"},
      "46780": {"municipio":"Oliva", "provincia":"Valencia/València"}}


def ejecutar(titulo, organo="", **kw):
    fila = {"titulo":titulo, "organo_contratante":organo, "provincia":"Valencia/València"}
    anterior, historico = kw.pop("anterior", None), kw.pop("historico", False)
    return resolver_municipio(fila | kw, CAT, CP, anterior=anterior, historico=historico)


class Municipios(unittest.TestCase):
    def test_vilareal_con_sede_en_valencia(self):
        r = ejecutar("Obras del nuevo Centro de Salud de Vilareal IV (Castellón)", "Conselleria de Sanidad",
                     municipio="València", codigo_postal="46001", codigo_postal_organo="46001",
                     _ubicaciones_ejecucion=[{"nuts":"ES523"}])
        self.assertEqual((r["municipio"], r["provincia"], r["codigo_postal"]), ("Vila-real", "Castellón/Castelló", None))

    def test_serra_antes_del_ambito_provincial(self):
        r = ejecutar("Intersección de las carreteras CV-310 y CV-328 en el término municipal de Serra",
                     "Diputación de Valencia")
        self.assertEqual(r["municipio"], "Serra")

    def test_provincial_no_usa_sede(self):
        r = ejecutar("Conservación de carreteras de la Diputación de Valencia", "Diputación de Valencia",
                     _ubicaciones_ejecucion=[{"nuts":"ES523"}], municipio="València")
        self.assertIsNone(r["municipio"])
        self.assertEqual(r["provincia"], "Valencia/València")
        self.assertEqual(r["ambito_ubicacion"], "ambito_provincial")

    def test_xml_preserva_municipio_aunque_cp_sea_distinto(self):
        r = ejecutar("Rehabilitación del centro municipal", "Ayuntamiento de Serra",
            _ubicaciones_ejecucion=[{"fuente":"xml_proyecto","municipio":"Serra","codigo_postal":"46001"}])
        self.assertEqual(r["municipio"],"Serra")
        self.assertIsNone(r["codigo_postal"])

    def test_cp_de_ejecucion_univoco(self):
        r = ejecutar("Rehabilitación integral", "Diputación de Valencia",
                     _ubicaciones_ejecucion=[{"codigo_postal":"46780"}])
        self.assertEqual((r["municipio"], r["municipio_fuente"]), ("Oliva", "cp_ejecucion_univoco"))

    def test_lugares_multiple_sin_elegir_uno(self):
        r = ejecutar("Obras en Silla y Carcaixent", "Generalitat Valenciana")
        self.assertIsNone(r["municipio"])
        self.assertEqual(r["ambito_ubicacion"], "varios_municipios")

    def test_dos_lugares_xml_no_se_reducen_a_uno(self):
        r = ejecutar("Varias actuaciones", "Diputación de Valencia",
                _ubicaciones_ejecucion=[{"fuente":"xml_lote","municipio":m} for m in ("Oliva","Gandia")])
        self.assertIsNone(r["municipio"])
        self.assertEqual(r["ambito_ubicacion"], "varios_municipios")

    def test_fallback_municipal_solo_huecos(self):
        r = ejecutar("Reparación de edificio municipal", "Alcaldía del Ayuntamiento de Oliva")
        self.assertEqual((r["municipio"], r["municipio_confianza"]), ("Oliva","baja"))
        previo = {"municipio":"Gandia", "provincia":"Valencia/València", "municipio_fuente":"titulo_contexto_explicito"}
        self.assertEqual(ejecutar("Reparación de edificio municipal", "Alcaldía del Ayuntamiento de Oliva", anterior=previo)["municipio"], "Gandia")

    def test_inferencia_no_contradice_provincia_historica(self):
        r = ejecutar("Reparación de edificio municipal", "Alcaldía del Ayuntamiento de Oliva",
                     provincia="Alicante/Alacant", codigo_nuts="ES521", historico=True)
        self.assertIsNone(r["municipio"])

    def test_inferencia_no_contradice_provincia_en_xml(self):
        r = ejecutar("Reparación de edificio municipal", "Alcaldía del Ayuntamiento de Oliva",
                     _ubicaciones_ejecucion=[{"provincia":"Castellón/Castelló"}])
        self.assertIsNone(r["municipio"])

    def test_solo_comunidad_sin_sede(self):
        r = ejecutar("Plan Director de la Comunitat Valenciana","Conselleria de Presidencia",
                     _ubicaciones_ejecucion=[{"nuts":"ES52"}])
        self.assertIsNone(r["municipio"])
        self.assertIsNone(r["provincia"])

    def test_historico_no_sustituye_xml_por_titulo(self):
        r = ejecutar("Centro de salud de Vila-real", municipio="Borriana", municipio_fuente="xml_proyecto", historico=True)
        self.assertEqual(r["municipio"], "Borriana")

    def test_titulo_unico_activa_provincia_ine(self):
        catalogo = CAT + [("oropesa del mar", "Orpesa/Oropesa del Mar", "12")]
        fila = {"titulo": "Rehabilitación de la Torre del Rey de Oropesa del Mar fase I",
                "organo_contratante": "Diputación de Castellón",
                "provincia": "Valencia/València"}
        r = resolver_municipio(fila, catalogo, CP, historico=True)
        self.assertEqual((r["municipio"], r["provincia"], r["municipio_fuente"]),
                         ("Orpesa/Oropesa del Mar", "Castellón/Castelló", "titulo_municipio_unico"))

    def test_calles_y_agost_no_son_siempre_municipios(self):
        catalogo = CAT + [("calles", "Calles", "46"), ("agost", "Agost", "03")]
        for titulo in ("Destoconar alcorques de varias calles del municipio",
                       "Servei de cartelleria per als mesos de juliol, agost i setembre"):
            self.assertIsNone(resolver_municipio({"titulo": titulo}, catalogo, CP)["municipio"])

    def test_titulo_unico_corrige_inferencia_debil(self):
        resultado = ejecutar("Traslado de equipamiento del hospital de Burriana",
                             "Generalitat Valenciana", municipio="Gandia",
                             municipio_confianza="baja", historico=True)
        self.assertEqual((resultado["municipio"], resultado["provincia"]),
                         ("Borriana", "Castellón/Castelló"))

    def test_parser_separa_ejecucion_y_sede(self):
        root=ET.fromstring(
            f'<root xmlns:cac="{NAMESPACES["cac"]}" xmlns:cbc="{NAMESPACES["cbc"]}">'
            '<cac:ProcurementProject><cac:RealizedLocation><cbc:CountrySubentityCode>ES52</cbc:CountrySubentityCode>'
            '</cac:RealizedLocation></cac:ProcurementProject>'
            '<cac:Party><cac:PostalAddress><cbc:PostalZone>46001</cbc:PostalZone>'
            '<cbc:CityName>Valencia</cbc:CityName></cac:PostalAddress></cac:Party></root>'
        )
        r=extraer_ubicacion_detallada(root, root.find("cac:ProcurementProject",NAMESPACES),root.find("cac:Party",NAMESPACES))
        self.assertEqual(r["codigo_postal_organo"],"46001")
        self.assertIsNone(r["_ubicaciones_ejecucion"][0]["codigo_postal"])

    def test_sincronizador_conserva_filtros(self):
        f={"titulo":"Centro de salud de Vila-real", "provincia":"Valencia", "cpv":"71240000", "fecha_publicacion":"2026-12-01",
           "estado":"PUB","_ubicaciones_ejecucion":[{"nuts":"ES523"}],"pbl_sin_iva":500000}
        with patch("sincronizar_licitaciones.catalogo_aliases_ine",return_value=CAT):
            self.assertEqual(evaluar_y_enriquecer(f.copy(), CP)[0]["municipio"],"Vila-real")
            self.assertEqual(evaluar_y_enriquecer(f|{"cpv":"85000000"},CP)[1],"cpv_fuera_71_45")
            self.assertEqual(evaluar_y_enriquecer(f|{"fecha_publicacion":"2024-12-31"},CP)[1],"fecha_relevante_anterior_inicio_base")

    def test_copia_historica_no_escribe_en_origen(self):
        with tempfile.TemporaryDirectory() as carpeta:
            origen=Path(carpeta)/"origen.db"
            copia=Path(carpeta)/"copia.db"
            with sqlite3.connect(origen) as db:
                db.execute("CREATE TABLE licitaciones (id text, municipio text, provincia text, titulo text, municipio_fuente text, municipio_confianza text, ambito_ubicacion text, latitud real, longitud real)")
                db.execute("INSERT INTO licitaciones (id,titulo) VALUES ('1','Centro de Salud de Vila-real')")
            with patch("prueba_municipios_historico.catalogo_aliases_ine",return_value=CAT), patch("prueba_municipios_historico.cargar_maestro",return_value=CP):
                self.assertEqual(simular(origen,copia)["rellenos_por_titulo"],1)
                with self.assertRaises(FileExistsError):
                    simular(origen,copia)
            with sqlite3.connect(origen) as db:
                self.assertIsNone(db.execute("SELECT municipio FROM licitaciones").fetchone()[0])
            with sqlite3.connect(copia) as db:
                self.assertEqual(db.execute("SELECT municipio FROM licitaciones").fetchone()[0],"Vila-real")


if __name__ == "__main__":
    unittest.main()
