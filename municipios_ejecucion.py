"""Resuelve municipio de ejecución, sin usar la sede como evidencia oficial."""
from functools import lru_cache
import re
import unicodedata

PROVINCIAS = {"03": "Alicante/Alacant", "12": "Castellón/Castelló", "46": "Valencia/València"}
NUTS = {"ES521": "03", "ES522": "12", "ES523": "46"}
CAPITALES = {"valencia", "alicante", "castellon"}
HOMONIMOS_COMUNES = {"real", "planes", "silla", "oliva", "serra", "torre", "torres",
                     "llosa", "salinas", "piles", "losa", "pina", "agost", "calles", "barracas",
                     "san isidro", "sant isidre", "manises", "almassera", "miramar", "la font",
                     "la vall", "la vila", "cabanes", "campello", "castello", "montesinos",
                     "la nucia", "bellus", "fontanars", "la granja", "bolbaite"}
AMBIGUOS = CAPITALES | HOMONIMOS_COMUNES
LOCATIVO = re.compile(r"\b(?:en|a|del termino municipal de|t m de|t m|municipio de|localidad de)\s+$")
MUNICIPAL = r"\b(?:ayuntamiento|ajuntament)\s+(?:de|del|d)\s+"
SUPRAMUNICIPAL = re.compile(
    r"\b(?:diputacion|diputacio|mancomunidad|mancomunitat|conselleria|autoridad portuaria|"
    r"consorcio|generalitat|universidad|universitat|adif|ferrocarrils)\b"
)
AMBITO_MULTI = re.compile(r"\b(?:varios|diversos|distintos|multiples) municipios\b")
CAMPOS = ("municipio", "provincia", "municipio_fuente", "municipio_confianza", "ambito_ubicacion")
OFICIALES = {"xml_proyecto", "xml_lote"}


def normaliza(valor):
    texto = unicodedata.normalize("NFKD", str(valor or "")).casefold()
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in texto if not unicodedata.combining(c))))


@lru_cache(maxsize=1)
def _reglas(catalogo):
    indice = {alias: (municipio, provincia) for alias, municipio, provincia in catalogo}
    if "almassora" in indice:
        indice.setdefault("almazora", indice["almassora"])
    if "vila real" in indice:
        indice.setdefault("vilareal", indice["vila real"])
    nombres = "(?:" + "|".join(map(re.escape, sorted(indice, key=lambda x: (-len(x), x)))) + ")"
    lugar = re.compile(
        r"\b(?P<contexto>termino municipal|municipio|localidad|consultorio auxiliar|centro de salud|estacion|edar)"
        r"(?:\s+(?:de la|de l|de|del|d|en))?\s+(?P<municipio>" + nombres + r")\b"
    )
    par = re.compile(r"\b(?:en|entre)\s+(" + nombres + r")\s+(?:y|i|a)\s+(" + nombres + r")\b")
    tramo = re.compile(r"\b(" + nombres + r")\s+(" + nombres + r")\s+(?:y|i)\s+(" + nombres + r")\s+(" + nombres + r")\b")
    return indice, lugar, par, tramo, re.compile(MUNICIPAL + "(" + nombres + r")\b"), re.compile(r"\b(" + nombres + r")\b")


def resolver_municipio(fila, catalogo, maestro, *, anterior=None, historico=False, inferir_ayuntamiento=True):
    """Devuelve solo campos territoriales. No altera filtros, estado ni identificadores.

    Histórico: no borra municipios ni reemplaza lugares marcados como oficiales
    sin el XML original. En novedades el índice postal solo se consulta para
    direcciones de ejecución extraídas directamente, nunca para la sede.
    """
    actual = str(fila.get("municipio") or "").strip()
    previo = str((anterior or {}).get("municipio") or "").strip()
    original = {k: fila.get(k) for k in CAMPOS}
    indice, lugar, par, tramos, busca_organo, menciones = _reglas(tuple(catalogo))
    titulo = normaliza(fila.get("titulo"))
    organo = normaliza(fila.get("organo_contratante"))
    lugares = {
        indice[m["municipio"]] for m in lugar.finditer(titulo)
        if m["municipio"] not in AMBIGUOS or m["contexto"] in {"municipio", "termino municipal", "localidad"}
    }

    candidatos_titulo = set(lugares)
    ubicacion_clara = set(lugares)
    for m in menciones.finditer(titulo):
        alias = m[1]
        candidato = indice[alias]
        antes = titulo[max(0, m.start() - 150):m.start()]
        despues = titulo[m.end():].lstrip()
        # Estas menciones nombran a un organismo, no el lugar de ejecución.
        if re.search(r"\b(?:provincia|provincias|diputacion|diputacio|sede|puerto|port|aeropuerto|aeroport|universidad|universitat)(?:\s+(?:de|del|d))?\s+$", antes):
            continue
        if re.search(r"\b(?:avinguda(?: de l)?|calle|carrer|avenida|deposito|partida|barrio|barri|hotel|restaurante)\s+$", antes) or (
            alias in HOMONIMOS_COMUNES and re.search(r"\b(?:tossal de|palau|palacio)\s+$", antes)
        ):
            continue
        locativo = LOCATIVO.search(antes)
        if alias in AMBIGUOS and not locativo and candidato not in lugares:
            continue
        if alias == "calles" and re.match(r"(?:de|del|que|y|municipales|adyacentes|principales|afectadas)\b", despues):
            continue
        candidatos_titulo.add(candidato)
        if locativo or re.search(r"\b(?:edificio|hospital|centro|sede judicial|castillo|torre del rey)\s+(?:de|del|d)\s+$", antes):
            ubicacion_clara.add(candidato)

    def asignar(nombre, provincia, fuente, confianza, cp=None):
        salida = dict(zip(CAMPOS, (nombre, provincia, fuente, confianza, "municipio_concreto")))
        # No heredar un punto de la sede ni las coordenadas del municipio anterior.
        referencia = maestro.get(cp, {}) if cp else {}
        if normaliza(referencia.get("municipio")) != normaliza(nombre):
            referencia = {}
        if normaliza(actual) != normaliza(nombre) or not historico:
            salida.update(latitud=referencia.get("latitud"), longitud=referencia.get("longitud"))
        if not historico:
            salida["codigo_postal"] = cp
        return salida

    def sin_unico(ambito, fuente):
        if historico and actual:
            return original
        if previo:
            return {k: anterior.get(k) for k in CAMPOS} | {"latitud": anterior.get("latitud"), "longitud": anterior.get("longitud"), "codigo_postal": anterior.get("codigo_postal")}
        provincia = fila.get("provincia")
        if not historico:
            provincias = {
                PROVINCIAS[NUTS[str(u["nuts"]).upper()]] for u in posiciones
                if str(u.get("nuts") or "").upper() in NUTS
            }
            provincias.update(
                nombre for u in posiciones for nombre in PROVINCIAS.values()
                if normaliza(u.get("provincia")) in {
                    normaliza(nombre), *(normaliza(x) for x in nombre.split("/"))
                }
            )
            provincia = next(iter(provincias)) if len(provincias) == 1 else None
        return dict(zip(CAMPOS, (None, provincia, fuente, None, ambito))) | {
            "latitud": None, "longitud": None, **({} if historico else {"codigo_postal": None})
        }

    posiciones = fila.get("_ubicaciones_ejecucion") or ()
    oficiales = {}
    postales = {}
    for u in posiciones:
        n = str(u.get("municipio") or "").strip()
        cp = str(u.get("codigo_postal") or "").strip()
        candidato = indice.get(normaliza(n))
        maestro_cp = maestro.get(cp)
        if n and candidato:
            nombre, pr = candidato
            cp_compatible = cp if maestro_cp and normaliza(maestro_cp.get("municipio")) == normaliza(nombre) else None
            elegido = (nombre, PROVINCIAS[pr], u["fuente"], cp_compatible)
            anterior_oficial = oficiales.get(normaliza(nombre))
            if anterior_oficial is None or elegido[3] and not anterior_oficial[3]:
                oficiales[normaliza(nombre)] = elegido
        elif n:
            # Una localidad oficial que no consta en el catálogo no se sustituye
            # por otro municipio a partir de una sede o código postal.
            oficiales.setdefault(normaliza(n), (n, u.get("provincia") or PROVINCIAS.get(NUTS.get(str(u.get("nuts")))) or fila.get("provincia"), u["fuente"], None))
        elif maestro_cp:
            nombre = maestro_cp["municipio"]
            postales[normaliza(nombre)] = (nombre, maestro_cp.get("provincia"), cp)

    if len(oficiales) > 1:
        return sin_unico("varios_municipios", "xml_varios_municipios")
    if len(oficiales) == 1:
        n, pr, fuente, cp = next(iter(oficiales.values()))
        otro = any(normaliza(x[0]) != normaliza(n) for x in lugares)
        candidatos_postales_distintos = set(postales) - {normaliza(n)}
        if otro or candidatos_postales_distintos:
            if previo:
                return sin_unico("pendiente_identificar", "conflicto_ejecucion")
            return asignar(n, pr, fuente, "oficial", cp) | {"ambito_ubicacion":"pendiente_identificar"}
        return asignar(n, pr, fuente, "oficial", cp)

    if historico and actual and (fila.get("municipio_fuente") in OFICIALES or fila.get("municipio_confianza") == "oficial"):
        return original
    if previo and ((anterior or {}).get("municipio_fuente") in OFICIALES or (anterior or {}).get("municipio_confianza") == "oficial"):
        return sin_unico("pendiente_identificar", "ubicacion_anterior")
    # Si el XML nombra un solo lugar ya se resolvió arriba. Antes de inferir,
    # respetar que el título o los lugares postales identifiquen varios municipios.
    if len(lugares) > 1 or len(postales) > 1 or AMBITO_MULTI.search(titulo) or par.search(titulo) or ("tramos" in titulo and tramos.search(titulo)):
        return sin_unico("varios_municipios", "ambito_por_titulo")
    if len(postales) == 1:
        n, pr, cp = next(iter(postales.values()))
        if lugares and any(normaliza(x[0]) != normaliza(n) for x in lugares):
            return sin_unico("pendiente_identificar", "conflicto_ejecucion")
        return asignar(n, pr, "cp_ejecucion_univoco", "alta", cp)
    if len(candidatos_titulo) == 1 and len(lugares) == 1:
        n, pr = next(iter(lugares))
        return asignar(n, PROVINCIAS[pr], "titulo_contexto_explicito", "alta")
    if len(candidatos_titulo) > 1:
        return sin_unico("varios_municipios", "ambito_por_titulo")
    if re.search(r"\b(?:red de carreteras|red local|ejes viarios|area de carreteras|carreteras)\b", titulo):
        if "diputacion" in organo or re.search(r"\bprovincia (?:de )?(?:alicante|valencia|castellon)\b", titulo):
            return sin_unico("ambito_provincial", "ambito_por_titulo")
        if "generalitat" in titulo:
            return sin_unico("ambito_autonomico", "ambito_por_titulo")
    if re.search(r"\b(?:plan director|ambito autonomico)\b", titulo) and "comunitat valenciana" in titulo:
        return sin_unico("ambito_autonomico", "ambito_por_titulo")
    if re.search(r"\bred tranviaria\b", titulo) and re.search(r"\blineas\s+\d", titulo):
        return sin_unico("pendiente_identificar", "tramos_no_identificados")
    if len(candidatos_titulo) == 1 and not re.search(
        r"\b(?:en|entre)\s+(?:valencia|alicante|castellon)\s+y\s+(?:murcia|albacete|cuenca|teruel|tarragona)\b|"
        r"\bprovincias de\b|\by otros municipios\b|\bdana en valencia\b", titulo
    ):
        n, pr = next(iter(candidatos_titulo))
        provincia_guardada = normaliza(fila.get("provincia"))
        anteriores = {k for k, v in PROVINCIAS.items()
                      if provincia_guardada in {normaliza(i) for i in [v, *v.split("/")]}}
        contradiccion = bool(anteriores - {pr})
        actual_debil = not actual or fila.get("municipio_confianza") == "baja"
        anterior_debil = not previo or (anterior or {}).get("municipio_confianza") == "baja"
        if (not contradiccion or (n, pr) in ubicacion_clara) and (
            (historico and actual_debil) or (not historico and anterior_debil)
        ):
            return asignar(n, PROVINCIAS[pr], "titulo_municipio_unico", "media")
    if previo or (historico and actual):
        return sin_unico("pendiente_identificar", "ubicacion_anterior")
    municipal = busca_organo.search(organo)
    autoridad_local = municipal or re.search(r"\balcaldia (?:de|del|d)\b", organo)
    if inferir_ayuntamiento and autoridad_local and not SUPRAMUNICIPAL.search(organo):
        candidato = indice.get(municipal[1]) if municipal else indice.get(normaliza(fila.get("municipio_organo")))
        if candidato:
            n, pr = candidato
            nuts = {NUTS.get(str(u.get("nuts") or "").upper()) for u in posiciones} - {None}
            provincias = {
                cod for u in posiciones for cod, etiqueta in PROVINCIAS.items()
                if normaliza(u.get("provincia")) in {
                    normaliza(etiqueta), *(normaliza(x) for x in etiqueta.split("/"))
                }
            }
            if historico:
                guardadas = {normaliza(x) for x in str(fila.get("provincia") or "").split("/")}
                provincias.update(
                    cod for cod, etiqueta in PROVINCIAS.items()
                    if guardadas & {normaliza(x) for x in etiqueta.split("/")}
                )
                if cod_nuts := NUTS.get(str(fila.get("codigo_nuts") or "").upper()):
                    nuts.add(cod_nuts)
            nuts.update(provincias)
            otros = {indice[m] for m in menciones.findall(titulo) if m not in AMBIGUOS} - {candidato}
            if (not nuts or nuts == {pr}) and not otros:
                return asignar(n, PROVINCIAS[pr], "organo_municipal_ultimo_recurso", "baja")
    return sin_unico("pendiente_identificar", "sin_evidencia_municipal")
