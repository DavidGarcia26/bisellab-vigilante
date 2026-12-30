"""Vigilante de las herramientas de herramientas.json. Se ejecuta en GitHub Actions, con el portátil apagado.

    python vigilar.py anterior.json estado.json

Solo mira y apunta: no corrige, no publica cambios en ninguna herramienta y no borra nada. Escribe un archivo de estado
que será PÚBLICO: nombres, webs, qué falla y desde cuándo. Nunca lleva direcciones de bases de datos, códigos de error,
usuarios, clientes ni claves.

Entorno (secretos opcionales del repositorio; lo que falte sale como «sin vigilar», nunca como «bien»):
  BASES          {"obra-controlada": "https://….supabase.co", …}
  COPIAS_REPO    dueño/repositorio de las copias
  COPIAS_TOKEN   clave de solo lectura de ese repositorio
Solo usa la biblioteca estándar.
"""
import concurrent.futures
import datetime as dt
import http.client
import json
import os
import pathlib
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

AQUI = pathlib.Path(__file__).resolve().parent
CADA_MIN = 10
ESPERA_S = 120                  # entre la primera comprobación fallida y la segunda
DIAS_CERTIFICADO = 7
CONTROLES = ("https://www.cloudflare.com", "https://www.wikipedia.org")  # si no responde ninguna, falla la conexión del vigilante
BASE = re.compile(r"https://[a-z0-9]{20}\.supabase\.co/?")

# de más a menos grave: horas que tiene que durar para ser urgente, y lo que lee David
TIPOS = {
    "web": (0, "La web no responde"),
    "base": (0, "La base de datos no responde"),
    "certificado": (0, "El certificado de la web está a punto de caducar"),
    "copia": (48, "Sin copia de seguridad reciente"),
    "copia_sin_datos": (24, "No se pueden comprobar las copias"),
    "web_sin_datos": (24, "No se puede comprobar la web"),
    "base_sin_datos": (24, "No se puede comprobar la base de datos"),
}
# de una herramienta sin acabar solo corre prisa que se quede sin copias
URGE_EN_DESARROLLO = ("copia", "copia_sin_datos")


class SinConexion(Exception):
    pass


def ahora() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def pedir(url: str, cabeceras: dict | None = None, espera: int = 20) -> tuple[int, str, bytes]:
    """(código, dirección final, contenido). Un código de error también es una respuesta; sin respuesta, OSError."""
    p = urllib.request.Request(url, headers={"User-Agent": "vigilante", **(cabeceras or {})})
    try:
        with urllib.request.urlopen(p, timeout=espera) as r:
            return r.status, r.url, r.read(4 << 20)
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.url or url, b""


def _dominio(url: str) -> str:
    return ".".join((urllib.parse.urlsplit(url).hostname or "").split(".")[-2:])


def mirar_web(url: str) -> str | None:
    try:
        codigo, final, _ = pedir(url)
    except (OSError, ValueError, http.client.HTTPException):
        return "web"
    # un 3xx final es una redirección sin salida; 402, un servicio suspendido
    if 300 <= codigo < 400 or codigo in (402, 404, 410) or codigo >= 500 or _dominio(final) != _dominio(url):
        return "web"                # acabar en otro dominio suele ser una página de «sitio no disponible»
    return "web_sin_datos" if codigo >= 400 else None       # 401, 403, 429…: bloquea al vigilante, no está caída


def mirar_base(url: str) -> str | None:
    """Sin clave, Supabase contesta 401 si el proyecto está en marcha. En pausa contesta 540 o su dirección deja de
    existir. No llega a consultar la base: no ve una base bloqueada por dentro."""
    try:
        codigo = pedir(url.rstrip("/") + "/auth/v1/health")[0]
    except (OSError, ValueError, http.client.HTTPException):
        return "base"
    if codigo in (200, 401):
        return None
    return "base" if codigo in (402, 404) or codigo >= 500 else "base_sin_datos"


def caduca(url: str) -> dt.datetime | None:
    """Cuándo caduca el certificado; None si no se puede leer (si no es válido, ya falla la web)."""
    u = urllib.parse.urlsplit(url)
    try:
        with socket.create_connection((u.hostname, u.port or 443), timeout=15) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=u.hostname) as t:
                fin = ssl.cert_time_to_seconds(t.getpeercert()["notAfter"])
    except (OSError, KeyError, ValueError):
        return None
    return dt.datetime.fromtimestamp(fin, dt.timezone.utc)


def ultimas_copias(repo: str, token: str, api: str = "https://api.github.com") -> dict[str, dt.datetime]:
    """Fecha de la última copia de cada herramienta, por el nombre con que la guarda copiar.py."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("COPIAS_REPO")
    fechas: dict[str, dt.datetime] = {}
    for pagina in range(1, 11):
        codigo, _, cuerpo = pedir(f"{api}/repos/{repo}/releases?per_page=100&page={pagina}",
                                  {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        if codigo != 200:
            raise OSError("copias")
        lista = json.loads(cuerpo)
        for x in lista:
            m = re.fullmatch(r"(.+)-(\d{8}-\d{6})", x.get("tag_name") or "")
            if m and x.get("assets") and not x.get("draft"):         # sin archivo dentro no es una copia
                f = dt.datetime.strptime(m[2], "%Y%m%d-%H%M%S").replace(tzinfo=dt.timezone.utc)
                fechas[m[1]] = max(f, fechas.get(m[1], f))
        if len(lista) < 100:
            break
    return fechas


def _dos_veces(pruebas: dict, esperar) -> dict:
    """Hace todas las pruebas y repite, pasado un rato, solo las que fallan: un fallo cuenta si se repite."""
    def ronda(claves):
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            return dict(zip(claves, ex.map(lambda k: pruebas[k](), claves)))
    r = ronda(list(pruebas))
    malas = [k for k, v in r.items() if v]
    if malas:
        esperar(ESPERA_S)
        r.update(ronda(malas))
    return r


def _anteriores(anterior: dict) -> dict:
    """Desde cuándo dura cada incidencia ya apuntada."""
    r = {}
    for h in anterior.get("herramientas") or []:
        for i in h.get("incidencias") or []:
            r[h.get("clave"), i.get("tipo")] = i.get("desde")
    return r


def vigilar(lista: list[dict], anterior: dict, entorno: dict, *, web=mirar_web, base=mirar_base, certificado=caduca,
            copias=ultimas_copias, esperar=time.sleep, reloj=ahora) -> dict:
    inicio = reloj()
    try:
        bases = dict(json.loads(entorno.get("BASES") or "{}"))
    except (ValueError, TypeError):
        sys.exit("El secreto BASES no está bien escrito. Cópialo otra vez entero.")
    if not all(isinstance(u, str) and BASE.fullmatch(u) for u in bases.values()):
        sys.exit("En el secreto BASES hay una dirección mal escrita. Cópialo otra vez entero.")
    pruebas = {(h["clave"], "web"): (lambda u=h["web"]: web(u)) for h in lista}
    pruebas |= {(h["clave"], "base"): (lambda u=bases[h["clave"]]: base(u)) for h in lista if bases.get(h["clave"])}
    fallos = _dos_veces(pruebas, esperar)
    if any(fallos.values()) and all(web(u) == "web" for u in CONTROLES):
        raise SinConexion
    repo, token = entorno.get("COPIAS_REPO"), entorno.get("COPIAS_TOKEN")
    fechas = None
    if repo and token:
        try:
            fechas = copias(repo, token)
        except (OSError, ValueError, http.client.HTTPException):
            fechas = None

    antes, fin, salida = _anteriores(anterior), reloj(), []
    for h in lista:
        clave = h["clave"]
        sin_certificado = False
        vistas: dict[str, str | None] = {}          # tipo → desde cuándo, si se sabe
        for que in ("web", "base"):
            if fallos.get((clave, que)):
                vistas[fallos[clave, que]] = None
        if "web" not in vistas:
            c = certificado(h["web"])
            sin_certificado = c is None
            if c and c - fin < dt.timedelta(days=DIAS_CERTIFICADO):
                vistas["certificado"] = None
        if h.get("copiar") and repo and token:
            if fechas is None:
                vistas["copia_sin_datos"] = None
            elif clave not in fechas:
                vistas["copia"] = None
            elif fin - fechas[clave] >= dt.timedelta(hours=TIPOS["copia"][0]):
                vistas["copia"] = fechas[clave].isoformat()
        for que in ("web", "base", "copia"):
            if f"{que}_sin_datos" in vistas and (clave, que) in antes:
                vistas[que] = None                  # no poder comprobarlo no demuestra que se haya arreglado
        incidencias = []
        for tipo, (horas, texto) in TIPOS.items():
            if tipo in vistas:
                desde = vistas[tipo] or antes.get((clave, tipo)) or inicio.isoformat()
                urgente = (fin - dt.datetime.fromisoformat(desde) >= dt.timedelta(hours=horas)
                           and not (h.get("en_desarrollo") and tipo not in URGE_EN_DESARROLLO))
                incidencias.append({"tipo": tipo, "texto": texto, "desde": desde, "urgente": urgente})
        sin_vigilar = [n for n, falta in (("base de datos", not bases.get(clave)), ("certificado", sin_certificado),
                                          ("copias", not (h.get("copiar") and repo and token))) if falta]
        salida.append({"clave": clave, "nombre": h["nombre"], "web": h["web"], "incidencias": incidencias,
                       "sin_vigilar": sin_vigilar})

    orden = list(TIPOS)
    urgencias = [{"herramienta": h["nombre"], "web": h["web"], **{k: i[k] for k in ("tipo", "texto", "desde")}}
                 for h in salida for i in h["incidencias"] if i["urgente"]]
    urgencias.sort(key=lambda x: (orden.index(x["tipo"]), x["desde"]))
    return {"version": 1, "hecho": fin.isoformat(), "cada_min": CADA_MIN, "urgencias": urgencias, "herramientas": salida}


def principal(anterior: pathlib.Path, destino: pathlib.Path) -> None:
    lista = json.loads((AQUI / "herramientas.json").read_text("utf-8"))
    try:
        previo = json.loads(anterior.read_text("utf-8"))
        previo = previo if isinstance(previo, dict) else {}
    except (OSError, ValueError):
        previo = {}                 # primera vez
    try:
        estado = vigilar(lista, previo, dict(os.environ))
    except SinConexion:
        sys.exit("El vigilante no tiene conexión: no se cambia el estado.")
    destino.write_text(json.dumps(estado, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(lista)} herramientas vigiladas, {len(estado['urgencias'])} urgencias")


if __name__ == "__main__":
    principal(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
