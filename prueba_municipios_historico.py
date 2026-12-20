"""Simula la actualización histórica; nunca escribe en la base de origen."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3

from municipios_ejecucion import CAMPOS, normaliza, resolver_municipio
from sincronizar_licitaciones import cargar_maestro, catalogo_aliases_ine

CAMPOS_EDITABLES = (*CAMPOS, "latitud", "longitud")


def simular(origen, destino, inferidos=False, solo_inferidos=False, solo_titulo=False):
    origen, destino = Path(origen).resolve(), Path(destino).resolve()
    if not origen.is_file():
        raise FileNotFoundError(origen)
    destino.touch(exist_ok=False)
    with sqlite3.connect(origen.as_uri() + "?mode=ro", uri=True) as fuente, sqlite3.connect(destino) as copia:
        fuente.backup(copia)
        copia.row_factory = sqlite3.Row
        catalogo, maestro = catalogo_aliases_ine(), cargar_maestro()
        cont = Counter()
        for row in fuente.execute("SELECT id FROM licitaciones ORDER BY id"):
            fila = dict(copia.execute("SELECT * FROM licitaciones WHERE id=?", row).fetchone())
            propuesta = resolver_municipio(fila, catalogo, maestro, historico=True, inferir_ayuntamiento=inferidos)
            antes, despues = normaliza(fila.get("municipio")), normaliza(propuesta.get("municipio"))
            cont["examinados"] += 1
            if antes and not despues:
                raise RuntimeError("La simulación no puede borrar municipios ya asignados")
            if solo_inferidos and (antes or propuesta.get("municipio_fuente") != "organo_municipal_ultimo_recurso"):
                cont["sin_cambio_municipal"] += 1
                continue
            if solo_titulo:
                titular = propuesta.get("municipio_fuente") in {"titulo_municipio_unico", "titulo_contexto_explicito"}
                if not titular or (antes and fila.get("municipio_confianza") != "baja"):
                    cont["sin_cambio_municipal"] += 1
                    continue
                nueva_provincia = normaliza(propuesta.get("provincia"))
                if despues and nueva_provincia != normaliza(fila.get("provincia")):
                    vieja = normaliza(fila.get("provincia"))
                    componentes = {normaliza(i) for i in str(propuesta.get("provincia") or "").split("/")}
                    if vieja not in componentes:
                        cont["provincias_completadas_o_corregidas"] += 1
            if (antes == despues and (not solo_titulo or nueva_provincia == normaliza(fila.get("provincia")))) or not despues:
                cont["sin_cambio_municipal"] += 1
                continue
            campos = [(k, v) for k, v in propuesta.items() if k in CAMPOS_EDITABLES]
            copia.execute(
                "UPDATE licitaciones SET " + ", ".join(f"{k}=?" for k, _ in campos) + " WHERE id=?",
                [v for _, v in campos] + [fila["id"]],
            )
            if antes and antes != despues:
                cont["municipios_corregidos"] += 1
            elif antes:
                cont["municipios_con_provincia_actualizada"] += 1
            elif propuesta.get("municipio_confianza") == "baja":
                cont["rellenos_por_ayuntamiento"] += 1
            else:
                cont["rellenos_por_titulo"] += 1
        if copia.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("La copia no supera la comprobación SQLite")
        if fuente.execute("SELECT COUNT(*) FROM licitaciones").fetchone()[0] != copia.execute("SELECT COUNT(*) FROM licitaciones").fetchone()[0]:
            raise RuntimeError("Cambió el número de expedientes")
    return dict(cont)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origen", type=Path, required=True)
    parser.add_argument("--copia", type=Path, required=True)
    parser.add_argument("--incluir-inferidos", action="store_true", help="También rellena huecos por ayuntamiento, con confianza baja")
    parser.add_argument("--solo-inferidos", action="store_true", help="Aplica solo inferencias municipales por ayuntamiento en fichas vacías")
    parser.add_argument("--solo-titulo", action="store_true", help="Rellena huecos y revisa inferencias débiles por título")
    args = parser.parse_args()
    print(json.dumps(simular(args.origen, args.copia, args.incluir_inferidos or args.solo_inferidos, args.solo_inferidos, args.solo_titulo), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
