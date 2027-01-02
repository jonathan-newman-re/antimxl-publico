#!/usr/bin/env python3
"""antimxl — interruptor y herramientas del modo autónomo Antimxl para Claude Code.

Sólo biblioteca estándar; sirve en Windows, macOS y Linux. Lo usan el titular y las sesiones.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CASA = Path.home()
DATOS = CASA / ".antimxl"
ESTADO = DATOS / "estado.json"
CONFIG = DATOS / "config.json"
# La autorización del titular para que el agente antimxl:copiloto estudie y responda por él las preguntas no reservadas.
COPILOTO = DATOS / "copiloto.json"
SESIONES = DATOS / "sesiones"
PLATAFORMAS = DATOS / "plataformas.json"
FICHA_CUADRO = DATOS / "ficha-cuadro.md"
DOCUMENTOS = DATOS / "documentos.json"
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or CASA / ".claude")
WINDOWS = os.name == "nt"
ESTE_ARCHIVO = Path(__file__).resolve()

CONFIG_INICIAL = {
    "titular": "El titular",
    "cuentasGoogle": [],
    "panelEstado": True,
    "abrirPanel": True,
    "banda": True,
    "compactarEntreFases": True,
    "compactarAntesDePreguntar": True,
    "umbralTokens": 335000,
    "minimoTokensConversacion": 250000,
    "ventanaCompactacion": 400000,
    # Sin porcentaje el motor compacta a ~33 000 tokens del tope de la ventana y puede reusar el resumen que
    # precalcula; con uno compacta antes y casi siempre en el momento, con el turno detenido.
    "porcentajeCompactacion": None,
    # Equipos donde el titular autorizó cambios sin preguntar (`antimxl confiar`).
    "dispositivosDeConfianza": [],
    "repo": "",
}

# Los valores por defecto de versiones anteriores: `instalar` los cambia por los de ahora.
VALORES_VIEJOS = {"umbralTokens": 200000, "minimoTokensConversacion": 20000, "porcentajeCompactacion": 50}

def ahora() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def leer_json(ruta: Path, defecto=None):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def escribir_texto(ruta: Path, texto: str) -> None:
    """UTF-8 con LF en todos los sistemas: `write_text` sólo acepta `newline` desde Python 3.10."""
    ruta.write_bytes(texto.encode("utf-8"))


def escribir_json(ruta: Path, valor) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(ruta.suffix + ".tmp")
    escribir_texto(temporal, json.dumps(valor, indent=2, ensure_ascii=False) + "\n")
    os.replace(temporal, ruta)


def config() -> dict:
    return {**CONFIG_INICIAL, **(leer_json(CONFIG, {}) or {})}


def sin_valores_viejos(c: dict) -> dict:
    """Quita de config.json los valores por defecto de versiones anteriores, para que tomen los de ahora."""
    return {k: v for k, v in c.items() if not (k in VALORES_VIEJOS and VALORES_VIEJOS[k] == v)}


def describir_compactacion(c: dict) -> str:
    ventana = int(c["ventanaCompactacion"])
    pct = c.get("porcentajeCompactacion")
    if pct is None:
        return f"el motor a ~{ventana - 33000:,} tokens (ventana de {ventana:,})"
    return f"el motor al {int(pct)}% de {ventana:,} tokens"


def encendido() -> bool:
    return (leer_json(ESTADO, {}) or {}).get("activo", True) is not False


# La lista de correos autorizados, en la raíz del plugin (la lee el mod al iniciar cada sesión).
LISTA = "autorizados.json"


def huella(correo: str) -> str:
    return hashlib.sha256(correo.strip().lower().encode("utf-8")).hexdigest()


def repo() -> Path | None:
    candidato = config().get("repo")
    if candidato and (Path(candidato) / LISTA).is_file():
        return Path(candidato)
    propio = ESTE_ARCHIVO.parent.parent
    if (propio / LISTA).is_file():
        return propio
    return None


def autorizados(base: Path | None = None) -> list[str]:
    base = base or repo()
    if not base:
        return []
    datos = leer_json(base / LISTA, {}) or {}
    return [h for h in datos.get("huellas", []) if isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h)]


def acceso_abierto(base: Path | None = None) -> bool:
    """La copia pública (`antimxl exportar`) dice `"abierto": true`: la usa cualquier cuenta y la lista no cuenta."""
    base = base or repo()
    return bool(base) and (leer_json(base / LISTA, {}) or {}).get("abierto") is True


def correo_de_claude() -> str | None:
    if os.environ.get("ANTIMXL_CORREO"):
        return os.environ["ANTIMXL_CORREO"]
    datos = leer_json(Path(os.environ.get("CLAUDE_CONFIG_DIR") or CASA) / ".claude.json", {}) or {}
    return (datos.get("oauthAccount") or {}).get("emailAddress")


# ---------------------------------------------------------------- interruptor y consulta

def cmd_estado(a) -> int:
    activo = encendido()
    correo = correo_de_claude()
    lista = autorizados()
    abierto = acceso_abierto()
    autorizado = True if abierto else bool(correo) and huella(correo) in lista if lista else None
    sesiones = fichas_de_sesion()
    vivas = [s for s in sesiones if not s.get("terminada")]
    if a.json:
        print(json.dumps({"activo": activo, "autorizado": autorizado, "sesiones_abiertas": len(vivas),
                          "sesiones_con_antimxl": sum(s.get("antimxl") == "activo" for s in vivas),
                          "copiloto": bool(copiloto_desde())}, ensure_ascii=False))
        return 0
    print(f"Antimxl: {'ENCENDIDO' if activo else 'apagado'}")
    desde = copiloto_desde()
    print(f"Copiloto: {f'encendido desde {desde}' if desde else 'apagado'}")
    if abierto:
        print("Acceso: abierto, lo usa cualquier cuenta de Claude")
    elif autorizado is None:
        print("Correo: no encontré la lista de autorizados (¿falta `antimxl instalar`?)")
    else:
        print(f"Correo de Claude de este equipo: {'autorizado' if autorizado else 'NO autorizado'}")
    print(f"Sesiones con ficha: {len(vivas)} abiertas, {sum(s.get('antimxl') == 'activo' for s in vivas)} con Antimxl activo")
    c = config()
    print(f"Compactación: {describir_compactacion(c)}; el mod, al terminar un turno, desde {int(c['umbralTokens']):,}")
    print(f"Entre fases: {'sí' if c['compactarEntreFases'] else 'no'}; antes de preguntar: "
          f"{'sí' if c['compactarAntesDePreguntar'] else 'no'}; sólo si la conversación pasa de "
          f"{int(c['minimoTokensConversacion']):,} tokens")
    confianza = equipos_de_confianza(c)
    print(f"Equipos de confianza: {len(confianza)}"
          + (f" (este equipo: {'sí' if any(es_este_equipo(d) for d in confianza) else 'no'})" if confianza else ""))
    return 0


def cambiar(activo: bool, por: str) -> None:
    escribir_json(ESTADO, {"activo": activo, "cambiado": ahora(), "por": por})


def cmd_encender(a) -> int:
    cambiar(True, a.por)
    print("Antimxl encendido. Las sesiones abiertas lo notan en segundos.")
    return 0


def cmd_apagar(a) -> int:
    cambiar(False, a.por)
    print("Antimxl apagado. Las sesiones abiertas lo notan en segundos; `antimxl encender` lo reactiva.")
    return 0


COPILOTO_HACE = ("cuando la sesión vaya a dejarte preguntas, el agente antimxl:copiloto las estudia y las responde, "
                 "y la sesión sigue; a ti sólo te llegan las reservadas")
COPILOTO_NO_CUBRE = ("publicar o enviar, comprar o contratar, lo que no se puede deshacer, secretos, 2FA, OAuth, "
                     "términos ni los permisos de Claude Code")


def copiloto_desde() -> str:
    """El día (AAAA-MM-DD) desde el que el copiloto está encendido, o "" si está apagado. Lo mismo que lee el mod."""
    c = leer_json(COPILOTO, {}) or {}
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(c.get("cambiado", ""))) if isinstance(c, dict) and c.get("activo") is True else None
    return m.group(0) if m else ""


def cmd_copiloto(a) -> int:
    # Encenderlo es la autorización expresa del titular: la corre él, o la sesión cuando él lo pide con sus palabras.
    if a.accion:
        escribir_json(COPILOTO, {"activo": a.accion == "encender", "cambiado": ahora(), "por": a.por})
    desde = copiloto_desde()
    if desde:
        print(f"Copiloto encendido desde {desde}: {COPILOTO_HACE}.")
        print(f"No cubre: {COPILOTO_NO_CUBRE}. `antimxl copiloto apagar` lo apaga.")
    else:
        print(f"Copiloto apagado. Encendido, {COPILOTO_HACE}. `antimxl copiloto encender` lo enciende.")
    print("Las sesiones abiertas lo notan en su siguiente mensaje.")
    return 0


def fichas_de_sesion() -> list[dict]:
    fichas = []
    for ruta in SESIONES.glob("*.json"):
        datos = leer_json(ruta)
        if isinstance(datos, dict):
            fichas.append(datos)
    return sorted(fichas, key=lambda f: f.get("actualizado", ""), reverse=True)


def cmd_sesiones(a) -> int:
    fichas = fichas_de_sesion()
    if not a.todas:
        fichas = [f for f in fichas if not f.get("terminada")]
    fichas = fichas[: a.max]
    if a.json:
        print(json.dumps(fichas, ensure_ascii=False, indent=2))
        return 0
    if not fichas:
        print("No hay sesiones con ficha de Antimxl.")
        return 0
    for f in fichas:
        marca = {"activo": "●", "apagado": "○"}.get(f.get("antimxl"), "·")
        contexto = f" · contexto {f['contexto_pct']}%" if f.get("contexto_pct") is not None else ""
        paso = f" · {f['paso_actual']}" if f.get("paso_actual") else ""
        print(f"{marca} {f.get('sesion', '')[:8]}  {Path(f.get('cwd') or '').name or '-'}{contexto}{paso}")
    return 0


def cmd_plataformas(a) -> int:
    datos = leer_json(PLATAFORMAS)
    if not datos:
        print(f"No hay registro en {PLATAFORMAS}.")
        return 1
    filas = datos.get("plataformas", [])
    if a.texto:
        t = a.texto.lower()
        filas = [p for p in filas if t in json.dumps(p, ensure_ascii=False).lower()]
    if a.json:
        print(json.dumps(filas, ensure_ascii=False, indent=2))
        return 0
    for p in filas:
        print(f"- {p.get('nombre')} [{p.get('categoria', '')}] {p.get('cuenta') or ''} · acceso {p.get('acceso') or '?'}"
              f" · verificar: {p.get('verificar_sesion') or '-'}")
    return 0


# ---------------------------------------------------------------- preflight
# `antimxl preflight [tarea]` verifica de una vez las sesiones que pide una tarea, para que la sesión junte en una
# sola petición al titular lo que caducó. Sólo corre las órdenes de lectura del registro (status, whoami, list…),
# sin terminal, sin ventana y sin mirar su salida; nunca imprime las cuentas del registro.

VACIAS = {"que", "los", "las", "del", "para", "por", "con", "una", "uno", "unos", "unas", "como", "mas", "sus",
          "este", "esta", "esto", "estos", "estas", "ese", "esa", "eso", "pero", "sin", "sobre", "entre", "desde",
          "hasta", "todo", "todos", "toda", "todas", "the", "and", "for", "with", "from", "into", "app", "apps",
          "com", "net", "org", "www", "http", "https", "html"}
# Además, palabras que no distinguen un repo ni su despliegue.
GENERICAS = VACIAS | {"cli", "git", "github", "sitio", "web", "api", "worker", "workers", "servidor", "via",
                      "confirmar", "carpeta", "nombre", "deploy", "npm", "run", "node"}
# Una orden se corre sola sólo si termina en uno de estos verbos de lectura…
VERBOS_SEGUROS = {"status", "whoami", "get", "list", "ls", "show", "info", "me", "estado", "get-caller-identity",
                  "version", "--version", "-v", "help", "--help", "-h"}
SOLO_INSTALADO = {"version", "--version", "-v", "help", "--help", "-h"}
# …y no trae ninguna de estas raíces (se buscan dentro de cada palabra: mejor verificar a mano de más)…
RAICES_PELIGROSAS = ("push", "delete", "remove", "destroy", "deploy", "publish", "create", "install", "reset",
                     "revoke", "kill", "stop", "drop", "purge", "prune", "login", "logout", "update", "upgrade",
                     "set", "write", "merge", "transfer", "pay", "send", "exec", "run", "apply", "clone", "fetch",
                     "pull", "commit", "edit", "rename", "move", "upload", "download", "import", "export",
                     "token", "secret", "passw", "archive", "rotate", "disable", "enable", "approve", "close",
                     "lock", "cancel", "start", "terminate", "shutdown", "reboot", "attach", "detach", "rollback",
                     "promote", "invite", "grant", "sync", "restore", "trigger", "invoke", "format")
# …ni una de estas palabras sueltas.
CORTAS_PELIGROSAS = {"add", "rm", "del", "put", "post", "patch", "cp", "mv", "new", "up", "down", "on", "off"}
# Lectores de archivos, gestores de paquetes (npx instala sin preguntar), intérpretes, lanzadores y órdenes que
# borran, mueven o cambian permisos: en cualquier lugar de la orden, la dejan para verificar a mano.
NO_CORRER = {"cat", "type", "more", "less", "head", "tail", "get-content", "gc", "bat", "nl", "od", "xxd", "strings",
             "npx", "bunx", "pnpm", "npm", "yarn", "uvx", "pipx", "sh", "bash", "zsh", "cmd", "powershell", "pwsh",
             "python", "python3", "py", "node", "deno", "bun", "curl", "wget", "iwr", "irm", "invoke-webrequest",
             "invoke-restmethod", "rm", "del", "rmdir", "mv", "cp", "dd", "shred", "truncate", "tee", "touch", "ln",
             "chmod", "chown", "ssh", "scp", "sudo", "su", "doas", "runas", "gsudo", "wsl", "env", "xargs", "find",
             "eval", "iex", "invoke-expression", "start-process", "nohup", "nice", "timeout", "watch", "open",
             "start", "explorer", "reg", "schtasks", "msiexec", "mshta", "rundll32", "regsvr32", "wscript",
             "cscript", "certutil", "bitsadmin", "diskpart", "mkfs", "pkill", "killall", "taskkill"}
# git, sólo en estas formas de lectura.
GIT_LECTURA = re.compile(r"git (?:config (?:--global |--system |--local )?(?:--get )?user\.(?:name|email)"
                         r"|ls-remote https://[A-Za-z0-9._:/@-]+|credential-manager github list|--version|version)")
SEGURA = re.compile(r"[A-Za-z0-9._:/@-]+")
HOST_SSH = re.compile(r"[A-Za-z0-9._@-]+")
CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
HERRAMIENTA_MCP = re.compile(r"mcp__[\w-]+__[\w-]+")
# Lo que abrevia el ejecutable con el que se verifica una plataforma, para que la tarea la encuentre por su nombre.
ALIAS_CLI = {"gh": "github", "doctl": "digitalocean", "atlas": "mongodb", "wrangler": "cloudflare",
             "gcloud": "google", "az": "azure", "aws": "amazon"}


def normalizar(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).lower()


def palabras(texto: str, vacias: set[str] = VACIAS) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", normalizar(texto)) if len(w) >= 3 and not w.isdigit() and w not in vacias}


def coincide(w: str, claves: set[str]) -> bool:
    """w, una palabra de lo que se busca. Vale igual, un prefijo de 5 letras o más («mongo» → mongodb) o una
    flexión corta («pagos» → pago); «cloudflare» ya no encuentra «cloud» ni «sube» encuentra «subempleo»."""
    return any(w == k or (len(w) >= 5 and k.startswith(w))
               or (len(k) >= 4 and w.startswith(k) and len(w) - len(k) <= 2) for k in claves)


def host(url) -> str:
    sitio = re.sub(r"^[a-z][a-z0-9+.-]*://", "", str(url or "").strip(), flags=re.I).split("/")[0]
    return sitio.split("@")[-1].split("?")[0].split("#")[0]


def tapar(texto: str) -> str:
    return CORREO.sub("[correo]", texto)


def orden_partes(p: dict) -> list[str]:
    try:
        return shlex.split(orden_de(str(p.get("verificar_sesion") or "")) or "")
    except ValueError:
        return []


def nombres_de(p: dict) -> set[str]:
    """El id, el nombre, el ejecutable con el que se verifica y lo que abrevia (gh → github), sin genéricas."""
    partes = orden_partes(p)
    exe = ejecutable(partes[0]) if partes else ""
    return palabras(f"{p.get('id') or ''} {p.get('nombre') or ''} {exe}", GENERICAS) | palabras(ALIAS_CLI.get(exe, ""))


def claves_de(p: dict) -> set[str]:
    """Palabras con las que una tarea encuentra una plataforma (nunca la cuenta ni las notas)."""
    proyectos = p.get("proyectos") if isinstance(p.get("proyectos"), list) else []
    partes = [p.get("id"), p.get("nombre"), p.get("categoria"), host(p.get("url"))]
    return (palabras(" ".join(str(x) for x in partes if x)) | nombres_de(p)
            | palabras(" ".join(map(str, proyectos)), GENERICAS))


def elegir(datos: dict, texto: str | None) -> list[dict]:
    """Las plataformas que pide la tarea: por sus palabras y por los repos que nombra; sin texto, todas."""
    plataformas = [p for p in datos.get("plataformas", []) if isinstance(p, dict)]
    if not texto or not texto.strip():
        return plataformas
    tarea = palabras(texto)
    ids = {normalizar(str(p.get("id") or "")) for p in plataformas if any(coincide(w, claves_de(p)) for w in tarea)}
    for r in datos.get("repos", []) or []:
        if not isinstance(r, dict):
            continue
        propias = palabras(str(r.get("nombre") or ""), GENERICAS)
        if not any(coincide(w, propias) for w in tarea):
            continue
        dueno = normalizar(str(r.get("owner") or ""))
        stack = r.get("stack") if isinstance(r.get("stack"), list) else [r.get("stack") or ""]
        usa = palabras(" ".join([str(r.get("despliegue") or ""), *map(str, stack)]), GENERICAS) - propias
        for p in plataformas:
            pid = normalizar(str(p.get("id") or ""))
            if (dueno and pid == f"github-{dueno}") or any(coincide(w, nombres_de(p)) for w in usa):
                ids.add(pid)
    return [p for p in plataformas if normalizar(str(p.get("id") or "")) in ids]


def orden_de(verificar: str) -> str | None:
    """La orden de terminal de `verificar_sesion`, o None si se verifica en un conector o en el navegador."""
    v = verificar.strip()
    if not v or v[:3].upper() == "MCP" or "mcp__" in v or normalizar(v).startswith("claude in chrome"):
        return None
    primero = re.split(r"\s*;\s*", v, maxsplit=1)[0]
    primero = re.split(r"\s+\(", primero, maxsplit=1)[0]
    citada = re.search(r"[`'‘’]([^`'‘’]+)[`'‘’]", primero)
    return citada.group(1).strip() if citada else primero.strip()


def ejecutable(x: str) -> str:
    return re.sub(r"\.(exe|cmd|bat|ps1|sh)$", "", Path(x).name.lower())


def se_puede_correr(partes: list[str]) -> str | None:
    """None si la orden se puede correr sola; si no, por qué hay que verificarla a mano."""
    if not partes:
        return "no trae una orden"
    if any(ejecutable(x) in NO_CORRER for x in partes):
        return "lee archivos, baja paquetes o abre un intérprete"
    if not all(SEGURA.fullmatch(x) for x in partes):
        return "trae caracteres raros"
    if ejecutable(partes[0]) == "git":
        return None if GIT_LECTURA.fullmatch(" ".join(partes)) else "no parece de sólo lectura"
    minusculas = [x.lower() for x in partes]
    if len(partes) < 2 or minusculas[-1] not in VERBOS_SEGUROS:
        return "no parece de sólo lectura"
    if any(raiz in x for x in minusculas for raiz in RAICES_PELIGROSAS) or CORTAS_PELIGROSAS & set(minusculas):
        return "no parece de sólo lectura"
    return None


def verificar_orden(partes: list[str], timeout: int, lanzar=None, buscar=None) -> tuple[str, str]:
    """Corre una orden de lectura sin terminal, sin ventana y sin mirar su salida."""
    lanzar = lanzar or subprocess.run
    buscar = buscar or shutil.which
    ruta = buscar(partes[0])
    if not ruta:
        return "no-corre", f"no encontré «{Path(partes[0]).name}»"
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "NO_COLOR": "1"}
    extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {}
    try:
        r = lanzar([ruta, *partes[1:]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=timeout, env=env, **extra)
    except subprocess.TimeoutExpired:
        return "tiempo", f"no respondió en {timeout} s"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "no-corre", "no corre en este equipo"
    if r.returncode == 0:
        return "ok", "sesión activa"
    return "fallo", f"falló (código {r.returncode})"


def hosts_ssh(p: dict) -> list[str]:
    """El campo opcional `ssh`: un host o una lista (usuario@host o un alias de ~/.ssh/config)."""
    valor = p.get("ssh")
    lista = valor if isinstance(valor, list) else [valor] if valor else []
    return [h for h in lista if isinstance(h, str) and HOST_SSH.fullmatch(h) and not h.startswith("-")]


def preflight(datos: dict, texto: str | None, timeout: int = 15, lanzar=None, buscar=None) -> dict:
    elegidas = elegir(datos, texto)
    r = {"plataformas": len(elegidas), "cli": [], "ssh": [], "mcp": [], "navegador": [], "cerrajero": [],
         "para_el_titular": []}
    tareas = []
    for p in elegidas:
        ident = tapar(str(p.get("id") or ""))
        nombre = tapar(str(p.get("nombre") or p.get("id") or "?"))
        v = str(p.get("verificar_sesion") or "").strip()
        acceso = str(p.get("acceso") or "")
        herramienta = HERRAMIENTA_MCP.search(v)
        if v[:3].upper() == "MCP" or herramienta:
            r["mcp"].append({"id": ident, "nombre": nombre,
                             "detalle": herramienta.group(0) if herramienta else tapar(v)[:120]})
        elif normalizar(v).startswith("claude in chrome") or acceso == "otro" or acceso.startswith("google:"):
            r["navegador"].append({"id": ident, "nombre": nombre, "detalle": host(p.get("url"))})
        elif v:
            fila = {"id": ident, "nombre": nombre, "orden": "", "estado": "a-mano", "detalle": ""}
            r["cli"].append(fila)
            partes = orden_partes(p)
            if partes:
                fila["orden"] = Path(partes[0]).name
            motivo = se_puede_correr(partes)
            if motivo:
                fila["detalle"] = motivo
            else:
                tareas.append((fila, partes))
        for h in hosts_ssh(p):
            fila = {"id": ident, "nombre": nombre, "orden": "ssh " + h.split("@")[-1], "estado": "", "detalle": ""}
            r["ssh"].append(fila)
            tareas.append((fila, ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", h, "true"]))
        if p.get("llave_cerrajero"):
            r["cerrajero"].append({"id": ident, "nombre": nombre, "detalle": tapar(str(p["llave_cerrajero"]))})

    # Cada orden distinta corre una sola vez, aunque la verifiquen varias plataformas.
    filas_de: dict[tuple[str, ...], list[dict]] = {}
    for fila, partes in tareas:
        filas_de.setdefault(tuple(partes), []).append(fila)

    def una(partes: tuple[str, ...]) -> None:
        estado, detalle = verificar_orden(list(partes), timeout, lanzar, buscar)
        ultimo = partes[-1].lower()
        if ultimo in SOLO_INSTALADO:
            estado, detalle = ("ok", "instalado; no tiene sesión") if estado == "ok" else ("no-corre", detalle)
        elif estado == "ok" and ultimo in ("user.name", "user.email"):
            detalle = "configurado"
        elif estado == "ok" and partes[0] == "ssh":
            detalle = "entra con su llave"
        for fila in filas_de[partes]:
            fila["estado"], fila["detalle"] = estado, detalle

    if filas_de:
        with ThreadPoolExecutor(max_workers=min(8, len(filas_de))) as grupo:
            list(grupo.map(una, filas_de))
    for fila in r["cli"] + r["ssh"]:
        if fila["estado"] in ("fallo", "tiempo"):
            r["para_el_titular"].append(f"{fila['nombre']} ({fila['orden']}): {fila['detalle']}")
    return r


def cmd_preflight(a) -> int:
    datos = leer_json(PLATAFORMAS)
    if not isinstance(datos, dict):
        print(f"No hay registro en {PLATAFORMAS}.")
        return 1
    texto = " ".join(a.texto or []).strip() or None
    r = preflight(datos, texto, max(1, a.timeout))
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    if not r["plataformas"]:
        print(f"Ninguna plataforma del registro coincide con «{texto}». "
              "Corre `antimxl preflight` sin texto para verificarlas todas.")
        return 0
    de = f" de «{texto}»" if texto else ""
    print(f"Preflight{de}: {r['plataformas']} plataforma(s) del registro.")
    marcas = {"ok": "✓", "fallo": "✗", "tiempo": "✗", "no-corre": "?"}
    for clave, titulo in (("cli", "Sesiones de terminal"), ("ssh", "Servidores SSH")):
        if r[clave]:
            print(f"\n{titulo}")
            for x in r[clave]:
                orden = f" · {x['orden']}" if x["orden"] else ""
                print(f"  {marcas.get(x['estado'], '·')} {x['nombre']}{orden}: {x['detalle']}")
    if any(x["estado"] == "a-mano" for x in r["cli"]):
        print("  (las marcadas «·» se verifican a mano: `antimxl plataformas <id>` da la orden)")
    listas = (
        ("mcp", "Conectores MCP (verifícalos con una llamada de lectura)"),
        ("navegador", "En el navegador (Claude in Chrome: ábrelas al empezar para ver si la sesión sigue viva)"),
        ("cerrajero", "Llaves de Cerrajero (si hace falta contraseña, pídelas juntas con "
                      "`cerrajero entregar <llave> --motivo \"…\"`)"),
    )
    for clave, titulo in listas:
        if r[clave]:
            print(f"\n{titulo}")
            for x in r[clave]:
                detalle = f": {x['detalle']}" if x["detalle"] else ""
                print(f"  - {x['nombre']}{detalle}")
    if r["para_el_titular"]:
        print("\nPara el titular, de una vez:")
        for linea in r["para_el_titular"]:
            print(f"  - {linea}")
        print("Junta esto con lo que caduque en conectores o en el navegador y pídelo de una sola vez.")
    return 0


def cmd_config(a) -> int:
    c = leer_json(CONFIG, {}) or {}
    if a.clave is None:
        print(json.dumps({**CONFIG_INICIAL, **c}, ensure_ascii=False, indent=2))
        return 0
    if a.valor is None:
        print(json.dumps({**CONFIG_INICIAL, **c}.get(a.clave), ensure_ascii=False))
        return 0
    try:
        valor = json.loads(a.valor)
    except ValueError:
        valor = a.valor
    c[a.clave] = valor
    escribir_json(CONFIG, c)
    print(f"{a.clave} = {json.dumps(valor, ensure_ascii=False)}. Las sesiones nuevas lo toman al iniciar.")
    return 0


# ---------------------------------------------------------------- ficha y cuadro de formularios
# `antimxl ficha` compara la ficha de Cerrajero con lo que suelen pedir los formularios y dice qué hay, qué falta y
# cómo completarlo, para que la sesión pida todo de una vez antes de abrir el formulario. Sólo presencia: nunca
# imprime un valor de la ficha, y de las llaves sólo mira el tipo y para quién son.

TIPOS_DE_FORMULARIO = ("contacto", "alta", "fiscal", "kyc")
# Por clase de entidad: (ruta en la ficha, formularios que lo piden, pregunta para el titular).
# «a|b»: vale cualquiera de las rutas y la primera es donde se guarda. «ruta*»: sólo vale si trae un único valor;
# con varios hay que elegir uno (se guarda en la primera ruta).
CAMPOS = {
    "persona": [
        ("nombre_completo", "contacto alta fiscal kyc", "Nombre completo, como en tu identificación"),
        ("correo_principal|correos*", "contacto alta fiscal kyc", "Correo que uso por defecto en formularios personales"),
        ("telefono_principal|telefonos*", "contacto alta kyc", "Teléfono que uso por defecto, con lada de país"),
        ("nacionalidad", "alta kyc", "Nacionalidad o nacionalidades"),
        ("pais_residencia", "alta fiscal kyc", "País y ciudad de residencia"),
        ("direcciones.residencia|direcciones.particular", "alta fiscal kyc",
         "Domicilio particular vigente (calle y número, ciudad, estado o provincia, código postal, país)"),
        ("ocupacion", "alta kyc", "Ocupación o puesto que declaras"),
        ("idioma_formularios|idiomas", "contacto", "Idioma preferido en formularios y avisos"),
        ("zona_horaria", "contacto", "Zona horaria"),
    ],
    "sociedad": [
        ("razon_social", "alta fiscal kyc", "Razón social exacta, como en el acta o la constancia fiscal"),
        ("nombre_comercial", "contacto alta", "Nombre comercial"),
        ("tipo_sociedad", "alta kyc", "Tipo de sociedad"),
        ("pais", "contacto alta fiscal kyc", "País de constitución"),
        ("fecha_constitucion", "alta kyc", "Fecha de constitución"),
        ("giro", "contacto alta kyc", "Giro o actividad"),
        ("sitio_web|dominio", "contacto alta", "Sitio web"),
        ("correo_principal|correos*", "contacto alta fiscal kyc", "Correo de contacto para formularios y facturas"),
        ("telefono_principal|telefonos*", "contacto alta fiscal kyc", "Teléfono de la empresa, con lada de país"),
        ("direccion.domicilio_fiscal|direccion.domicilio_registrado", "alta fiscal kyc", "Domicilio fiscal o registrado"),
        ("regimen_fiscal", "fiscal", "Régimen fiscal, como en la constancia"),
        ("representante_legal", "alta fiscal kyc", "Representante legal (nombre y cargo)"),
        ("quien_firma", "alta kyc", "Quién firma y con qué facultades"),
        ("socios", "kyc", "Socios o beneficiarios finales, con su porcentaje"),
    ],
    "marca": [
        ("nombre_comercial", "contacto alta", "Nombre comercial"),
        ("opera_bajo|razon_social", "alta fiscal kyc", "Sociedad bajo la que opera (quién firma y factura)"),
        ("giro", "contacto alta", "Giro o actividad"),
        ("sitio_web|dominio", "contacto alta", "Sitio web"),
        ("correo_principal|correos*", "contacto alta fiscal", "Correo de contacto para formularios"),
        ("telefono_principal|telefonos*", "contacto alta", "Teléfono de contacto, con lada de país"),
    ],
}
# Secretos: sólo se mira si hay una llave de ese tipo para la entidad. (tipo de llave, formularios, cómo se llama)
LLAVES = {
    "persona": [("identificacion", "kyc", "identificación oficial (pasaporte, INE o CURP)")],
    "sociedad": [("identificacion", "fiscal kyc", "identificación fiscal (RFC, BN o equivalente)"),
                 ("banco", "fiscal kyc", "cuenta bancaria")],
    "marca": [],
}
TIPOS_DE_IDENTIFICACION = {"identificacion", "curp", "rfc", "ine", "sin", "pasaporte"}
# Archivos que piden los formularios: su ubicación vive en ~/.antimxl/documentos.json (`antimxl documento`).
DOCUMENTOS_ESPERADOS = {
    "persona": [("identificacion", "kyc", "identificación oficial"),
                ("comprobante_domicilio", "kyc", "comprobante de domicilio")],
    "sociedad": [("acta_constitutiva", "fiscal kyc", "acta constitutiva o certificado de constitución"),
                 ("constancia_fiscal", "fiscal kyc", "constancia fiscal vigente"),
                 ("comprobante_domicilio", "fiscal kyc", "comprobante de domicilio"),
                 ("poder_representante", "kyc", "poder o resolución que faculta a quien firma")],
    "marca": [],
}
ENTIDAD = re.compile(r"(persona|empresa):[a-z0-9][a-z0-9-]*")
TIPO_DE_DOCUMENTO = re.compile(r"[a-z0-9][a-z0-9_]*")


def cerrajero(*args: str, lanzar=None, buscar=None):
    """El JSON de una orden de lectura de Cerrajero, o None si no está instalado o la orden falló."""
    ruta = (buscar or shutil.which)("cerrajero")
    if not ruta:
        return None
    extra = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {}
    try:
        r = (lanzar or subprocess.run)([ruta, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, timeout=30, **extra)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    salida = r.stdout.decode("utf-8", "replace") if isinstance(r.stdout, bytes) else str(r.stdout or "")
    try:
        return json.loads(salida)
    except ValueError:
        return None


def valor_en(datos, ruta: str):
    for parte in ruta.split("."):
        if not isinstance(datos, dict):
            return None
        datos = datos.get(parte)
    return datos


def hay(valor) -> bool:
    return bool(valor.strip()) if isinstance(valor, str) else bool(valor) or isinstance(valor, (int, float))


def estado_del_campo(datos: dict, rutas: str) -> tuple[str, str]:
    """(«ok», la ruta donde está), («elegir», …) si hay varios valores y ninguno marcado como principal, o («falta», …)."""
    primera = rutas.split("|")[0].rstrip("*")
    elegir = False
    for ruta in rutas.split("|"):
        unico = ruta.endswith("*")
        v = valor_en(datos, ruta.rstrip("*"))
        if not hay(v):
            continue
        if unico and isinstance(v, (dict, list)) and len(v) > 1:
            elegir = True
            continue
        return "ok", ruta.rstrip("*")
    return ("elegir" if elegir else "falta"), primera


def clase_de(grupo: str, datos: dict) -> str:
    if grupo == "personas":
        return "persona"
    declarada = str(datos.get("clase") or "").lower()
    if declarada in ("sociedad", "marca"):
        return declarada
    return "sociedad" if datos.get("razon_social") and datos.get("tipo_sociedad") else "marca"


def leer_documentos() -> dict:
    datos = leer_json(DOCUMENTOS, {}) or {}
    return datos["documentos"] if isinstance(datos.get("documentos"), dict) else {}


def revisar_ficha(ficha: dict, llaves: list, documentos: dict, tipo: str | None = None,
                  entidad: str | None = None) -> list[dict]:
    """Por entidad: qué campos, llaves y documentos hay y cuáles faltan para los formularios de `tipo`
    (uno, o varios separados por coma: un formulario de varios pasos suele mezclarlos)."""
    de_tipo = {x.strip() for x in (tipo or "").split(",") if x.strip()}
    pide = (lambda tipos: bool(de_tipo & set(tipos.split()))) if de_tipo else (lambda tipos: True)
    filas = []
    for grupo, prefijo in (("personas", "persona"), ("empresas", "empresa")):
        for clave, datos in (ficha.get(grupo) or {}).items():
            ident = f"{prefijo}:{clave}"
            if entidad and entidad not in (ident, clave) or not isinstance(datos, dict):
                continue
            clase = clase_de(grupo, datos)
            fila = {"entidad": ident, "clase": clase, "tiene": [], "elegir": [], "falta": [], "llaves_tiene": [],
                    "llaves_faltan": [], "documentos_tiene": [], "documentos_por_confirmar": [],
                    "documentos_faltan": []}
            for rutas, tipos, pregunta in CAMPOS[clase]:
                if not pide(tipos):
                    continue
                estado, campo = estado_del_campo(datos, rutas)
                fila["tiene" if estado == "ok" else estado].append(
                    campo if estado == "ok" else {"campo": campo, "pregunta": pregunta})
            propias = {str(k.get("tipo") or "").lower() for k in llaves
                       if isinstance(k, dict) and k.get("para") == ident}
            for tipo_llave, tipos, nombre in LLAVES[clase]:
                if not pide(tipos):
                    continue
                validos = TIPOS_DE_IDENTIFICACION if tipo_llave == "identificacion" else {tipo_llave}
                fila["llaves_tiene" if propias & validos else "llaves_faltan"].append(
                    {"tipo": tipo_llave, "nombre": nombre})
            anotados = documentos.get(ident) if isinstance(documentos.get(ident), dict) else {}
            for doc, tipos, nombre in DOCUMENTOS_ESPERADOS[clase]:
                if not pide(tipos):
                    continue
                d = anotados.get(doc)
                if isinstance(d, dict) and d.get("ubicacion") or hay(valor_en(datos, f"documentos.{doc}")):
                    confirmado = not isinstance(d, dict) or d.get("confirmado") is not False
                    fila["documentos_tiene" if confirmado else "documentos_por_confirmar"].append(doc)
                else:
                    fila["documentos_faltan"].append({"tipo": doc, "nombre": nombre})
            pedidos = [fila[k] for k in ("tiene", "elegir", "falta", "llaves_tiene", "llaves_faltan",
                                         "documentos_tiene", "documentos_por_confirmar", "documentos_faltan")]
            fila["total"] = sum(map(len, pedidos))
            fila["listos"] = len(fila["tiene"]) + len(fila["llaves_tiene"]) + len(fila["documentos_tiene"])
            filas.append(fila)
    return filas


def lineas_del_cuadro(filas: list[dict], detalle: bool) -> list[str]:
    lineas = []
    for f in filas:
        completa = f["listos"] == f["total"]
        lineas.append(f"{f['entidad']} · {f['clase']} · {f['listos']} de {f['total']}" + (" · completa" if completa else ""))
        if detalle and f["tiene"]:
            lineas.append("  tiene: " + ", ".join(f["tiene"]))
        if f["falta"]:
            lineas.append("  falta: " + ", ".join(x["campo"] for x in f["falta"]))
        if f["elegir"]:
            lineas.append("  hay varios, falta elegir el principal: " + ", ".join(x["campo"] for x in f["elegir"]))
        if f["llaves_faltan"]:
            lineas.append("  llaves que faltan (las guarda el titular): " + ", ".join(x["nombre"] for x in f["llaves_faltan"]))
        documentos = ([f"{d} (por confirmar)" for d in f["documentos_por_confirmar"]]
                      + [f"falta {x['tipo']}" for x in f["documentos_faltan"]])
        if detalle:
            documentos = f["documentos_tiene"] + documentos
        if documentos:
            lineas.append("  documentos: " + ", ".join(documentos))
    return lineas


def lineas_de_preguntas(filas: list[dict]) -> list[str]:
    """Lo que falta, como preguntas numeradas para el titular, con la orden que guarda cada respuesta."""
    lineas, n = [], 0
    for f in filas:
        for x in f["elegir"] + f["falta"]:
            n += 1
            lineas.append(f"{n}. {f['entidad']} · {x['pregunta']}")
            lineas.append(f"   cerrajero ficha poner {f['entidad']}.{x['campo']} \"<respuesta>\"")
    if lineas:
        lineas.insert(0, "Para el titular (contesta por número; si algo no aplica, dilo y se guarda «no aplica»):")
    secretos = [f"  cerrajero guardar {x['tipo']} --etiqueta \"{x['nombre']}\" --para {f['entidad']}"
                for f in filas for x in f["llaves_faltan"]]
    if secretos:
        lineas += ["", "Secretos (los escribe el titular; cada orden le abre una ventana):", *secretos]
    documentos = [f"  antimxl documento {f['entidad']} {x['tipo']} \"<ruta o enlace>\"   # {x['nombre']}"
                  for f in filas for x in f["documentos_faltan"]]
    documentos += [f"  antimxl documento {f['entidad']} {d} --confirmar"
                   for f in filas for d in f["documentos_por_confirmar"]]
    if documentos:
        lineas += ["", "Documentos (dónde está cada archivo; con --confirmar, el que ya está anotado):", *documentos]
    return lineas


def cmd_ficha(a) -> int:
    a.tipo = ",".join(x.strip() for x in (a.tipo or "").split(",") if x.strip()) or None
    desconocidos = [x for x in (a.tipo or "").split(",") if x and x not in TIPOS_DE_FORMULARIO]
    if desconocidos:
        print(f"Tipo de formulario desconocido: {', '.join(desconocidos)}. Valen: {', '.join(TIPOS_DE_FORMULARIO)} "
              "(varios, separados por coma).", file=sys.stderr)
        return 2
    ficha = cerrajero("ficha")
    if not isinstance(ficha, dict):
        print("No pude leer la ficha: Cerrajero no está instalado o no hay bóveda (`cerrajero iniciar`).")
        return 1
    llaves = cerrajero("llaves", "--json")
    filas = revisar_ficha(ficha, llaves if isinstance(llaves, list) else [], leer_documentos(), a.tipo, a.entidad)
    if not filas:
        conocidas = [f["entidad"] for f in revisar_ficha(ficha, [], {})]
        print(f"No hay ficha para «{a.entidad}». Entidades: {', '.join(conocidas)}.")
        return 1
    por_confirmar = len(ficha.get("_por_confirmar") or [])
    if a.json:
        print(json.dumps({"tipo": a.tipo, "por_confirmar": por_confirmar, "entidades": filas}, ensure_ascii=False, indent=2))
        return 0
    para = f" para un formulario «{a.tipo}»" if a.tipo else ""
    cabecera = f"Ficha de Cerrajero{para}: {len(filas)} entidad(es), sólo presencia (los datos: `cerrajero formulario <entidad>`)."
    cuerpo = lineas_de_preguntas(filas) if a.preguntas else lineas_del_cuadro(filas, bool(a.entidad))
    if a.preguntas and not cuerpo:
        cuerpo = ["No falta nada."]
    pie = []
    if por_confirmar:
        pie.append(f"Por confirmar: {por_confirmar} nota(s) (`cerrajero ficha _por_confirmar`).")
    if not a.preguntas and any(f["listos"] < f["total"] for f in filas):
        pie.append("Para completarla: `antimxl ficha --preguntas` da las preguntas y la orden que guarda cada respuesta.")
    print("\n".join([cabecera, *cuerpo, *pie]))
    if a.guardar:
        todas = revisar_ficha(ficha, llaves if isinstance(llaves, list) else [], leer_documentos())
        texto = ["# Cuadro de la ficha para formularios", "",
                 f"Generado: {ahora()[:10]} con `antimxl ficha --guardar`. Sólo presencia, sin valores.",
                 "Formularios: " + ", ".join(TIPOS_DE_FORMULARIO) + " (`antimxl ficha <entidad> --tipo <tipo>[,<tipo>]`).", "",
                 "```", *lineas_del_cuadro(todas, True), "```", ""]
        if por_confirmar:
            texto += [f"Por confirmar: {por_confirmar} nota(s) (`cerrajero ficha _por_confirmar`).", ""]
        texto += ["Para completarla: `antimxl ficha --preguntas`.", ""]
        FICHA_CUADRO.parent.mkdir(parents=True, exist_ok=True)
        escribir_texto(FICHA_CUADRO, "\n".join(texto))
        print(f"Cuadro guardado en {FICHA_CUADRO}.")
    return 0


def cmd_documento(a) -> int:
    datos = leer_json(DOCUMENTOS, {}) or {}
    documentos = datos["documentos"] if isinstance(datos.get("documentos"), dict) else {}
    if a.entidad and not ENTIDAD.fullmatch(a.entidad):
        print("La entidad va como persona:<clave> o empresa:<clave> (`antimxl ficha` las lista).", file=sys.stderr)
        return 2
    if not a.tipo:
        vistas = {a.entidad: documentos.get(a.entidad, {})} if a.entidad else documentos
        if a.json:
            print(json.dumps(vistas, ensure_ascii=False, indent=2))
            return 0
        filas = [(e, t, d) for e, ds in vistas.items() if isinstance(ds, dict) for t, d in ds.items() if isinstance(d, dict)]
        if not filas:
            print("No hay documentos anotados." + (f" Registro: {DOCUMENTOS}." if not a.entidad else ""))
            return 0
        for e, t, d in filas:
            marca = "" if d.get("confirmado") is not False else " (por confirmar)"
            nota = f" · {d['nota']}" if d.get("nota") else ""
            print(f"- {e} · {t}{marca}: {d.get('ubicacion', '')}{nota}")
        return 0
    if not TIPO_DE_DOCUMENTO.fullmatch(a.tipo) or not a.entidad:
        print("El tipo va en minúsculas y con guion bajo: acta_constitutiva, constancia_fiscal…", file=sys.stderr)
        return 2
    propios = documentos.setdefault(a.entidad, {})
    if a.quitar:
        if propios.pop(a.tipo, None) is None:
            print("Sin cambios: no estaba anotado.")
            return 0
        if not propios:
            del documentos[a.entidad]
    elif a.confirmar and not a.ubicacion:
        if not isinstance(propios.get(a.tipo), dict):
            print("No está anotado: dame también su ruta o enlace.", file=sys.stderr)
            return 2
        propios[a.tipo]["confirmado"] = True
    elif not a.ubicacion:
        d = propios.get(a.tipo)
        print(d.get("ubicacion", "") if isinstance(d, dict) else "No está anotado.")
        return 0 if isinstance(d, dict) else 1
    else:
        propios[a.tipo] = {"ubicacion": a.ubicacion.strip()[:500], "confirmado": not a.por_confirmar, "anotado": ahora()[:10],
                           **({"nota": a.nota.strip()[:200]} if a.nota else {})}
    escribir_json(DOCUMENTOS, {"actualizado": ahora()[:10], "documentos": documentos})
    print(("Quitado" if a.quitar else "Anotado") + f": {a.entidad} · {a.tipo}.")
    return 0


# ---------------------------------------------------------------- equipos de confianza
# La autorización permanente del titular para que Antimxl cambie cosas en sus equipos sin preguntar. Vive en el
# config.json de cada equipo; el mod la pone en las reglas de la sesión. Sólo el titular añade equipos.

NOMBRE_DE_EQUIPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,59}")
CONFIANZA_CUBRE = ("crear, editar, mover y renombrar sus archivos; instalar o actualizar herramientas gratuitas en su "
                   "usuario; configurar CLIs y herramientas de desarrollo; arrancar y parar procesos locales")
CONFIANZA_NO_CUBRE = ("borrado definitivo fuera del proyecto, secretos, gastos, elevar privilegios, ajustes de seguridad "
                      "del sistema o de Claude Code, ni nada que salga del equipo (publicar, enviar)")


def este_equipo() -> str:
    import socket
    nombre = os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or socket.gethostname() or "este-equipo"
    return nombre.split(".")[0]


def equipos_de_confianza(c: dict | None = None) -> list[dict]:
    lista = (c if c is not None else leer_json(CONFIG, {}) or {}).get("dispositivosDeConfianza")
    return [d for d in lista if isinstance(d, dict) and isinstance(d.get("nombre"), str)] if isinstance(lista, list) else []


def es_este_equipo(d: dict) -> bool:
    return not d.get("ssh") and d["nombre"].lower() == este_equipo().lower()


def cmd_confiar(a) -> int:
    nombre = a.nombre or este_equipo()
    if not NOMBRE_DE_EQUIPO.fullmatch(nombre):
        print("El nombre del equipo sólo lleva letras, números, punto, guion y guion bajo.", file=sys.stderr)
        return 2
    if a.ssh:
        if not HOST_SSH.fullmatch(a.ssh) or a.ssh.startswith("-"):
            print("Eso no parece un host de SSH (usuario@host o un alias de ~/.ssh/config).", file=sys.stderr)
            return 2
        entrada = {"nombre": nombre, "ssh": a.ssh, "desde": ahora()}
    elif nombre.lower() != este_equipo().lower():
        print(f"«{nombre}» no es este equipo ({este_equipo()}): para otro equipo, añade --ssh <host>.", file=sys.stderr)
        return 2
    else:
        entrada = {"nombre": nombre, "casa": CASA.as_posix(), "desde": ahora()}
    c = leer_json(CONFIG, {}) or {}
    c["dispositivosDeConfianza"] = [d for d in equipos_de_confianza(c) if d["nombre"].lower() != nombre.lower()] + [entrada]
    escribir_json(CONFIG, c)
    donde = f"por SSH ({a.ssh})" if a.ssh else "este equipo"
    print(f"Equipo de confianza: {nombre} ({donde}).")
    print(f"Antimxl puede ahí, sin preguntar: {CONFIANZA_CUBRE}.")
    print(f"No cubre: {CONFIANZA_NO_CUBRE}.")
    print("Las sesiones nuevas lo toman al iniciar; `antimxl desconfiar` lo quita.")
    return 0


def cmd_desconfiar(a) -> int:
    nombre = a.nombre or este_equipo()
    c = leer_json(CONFIG, {}) or {}
    antes = equipos_de_confianza(c)
    despues = [d for d in antes if d["nombre"].lower() != nombre.lower()]
    if len(despues) == len(antes):
        print(f"Sin cambios: «{nombre}» no estaba entre los equipos de confianza.")
        return 0
    c["dispositivosDeConfianza"] = despues
    escribir_json(CONFIG, c)
    print(f"«{nombre}» ya no es un equipo de confianza. Las sesiones nuevas lo toman al iniciar.")
    return 0


def cmd_dispositivos(a) -> int:
    lista = equipos_de_confianza()
    if a.json:
        print(json.dumps(lista, ensure_ascii=False, indent=2))
        return 0
    if not lista:
        print("No hay equipos de confianza. `antimxl confiar` añade este equipo.")
        return 0
    for d in lista:
        donde = f"por SSH ({d['ssh']})" if d.get("ssh") else "este equipo" if es_este_equipo(d) else "otro equipo (no aplica aquí)"
        print(f"- {d['nombre']} · {donde} · desde {str(d.get('desde', ''))[:10]}")
    print(f"Cubre: {CONFIANZA_CUBRE}.")
    print(f"No cubre: {CONFIANZA_NO_CUBRE}.")
    return 0


# ---------------------------------------------------------------- correos autorizados

def reescribir_autorizados(base: Path, lista: list[str]) -> None:
    ruta = base / LISTA
    datos = leer_json(ruta, {}) or {}
    datos["huellas"] = lista
    escribir_texto(ruta, json.dumps(datos, ensure_ascii=False, indent=2) + "\n")


def git(base: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(base), *args], capture_output=True, text=True)


def cambiar_autorizacion(correo: str, agregar: bool, empujar: bool) -> int:
    base = repo()
    if not base:
        print("No encuentro el repositorio de Antimxl (config «repo»).", file=sys.stderr)
        return 2
    if "@" not in correo:
        print("Eso no parece un correo.", file=sys.stderr)
        return 2
    lista = autorizados(base)
    h = huella(correo)
    if agregar and h in lista or not agregar and h not in lista:
        print("Sin cambios: " + ("ya estaba autorizado." if agregar else "no estaba autorizado."))
        return 0
    lista = lista + [h] if agregar else [x for x in lista if x != h]
    reescribir_autorizados(base, lista)
    print(("Autorizado" if agregar else "Revocado") + f". Lista: {len(lista)} correo(s).")
    if acceso_abierto(base):
        print("Ojo: la lista está abierta («abierto»: true) y la usa cualquier cuenta; quita «abierto» para que cuente.")
    if (base / ".git").exists():
        git(base, "add", LISTA)
        r = git(base, "commit", "-q", "-m", "Antimxl: " + ("autoriza" if agregar else "revoca") + " un correo")
        if r.returncode == 0:
            print("Commit hecho en el repositorio de Antimxl.")
            if empujar:
                p = git(base, "push", "-q")
                print("Publicado con push." if p.returncode == 0 else "No pude hacer push: " + (p.stderr.strip() or p.stdout.strip()))
            else:
                print("Publícalo con: antimxl autorizar … --push, o git push en " + str(base))
    return 0


def cmd_autorizar(a) -> int:
    return cambiar_autorizacion(a.correo, True, a.push)


def cmd_revocar(a) -> int:
    return cambiar_autorizacion(a.correo, False, a.push)


# ---------------------------------------------------------------- copia pública

# Lo que `antimxl exportar` escribe en lugar de la lista de correos: la copia pública la usa cualquier cuenta.
LISTA_PUBLICA = {
    "_nota": "Copia pública: cualquier cuenta usa Antimxl. Para limitarla a ciertos correos, quita «abierto» y "
             "autoriza cada uno con `antimxl autorizar <correo>` (guarda el SHA-256 del correo, no el correo).",
    "abierto": True,
    "huellas": [],
}
# En los .md, lo que sólo vale para el repositorio privado va entre <!-- privado --> y <!-- /privado -->, y lo de la
# copia pública dentro de un comentario «<!-- publico» … «/publico -->», con {{repo}} donde va su dueño/nombre.
BLOQUE_PRIVADO = re.compile(r"[ \t]*<!-- privado -->.*?<!-- /privado -->[ \t]*\n?", re.S)
BLOQUE_PUBLICO = re.compile(r"[ \t]*<!-- publico\n(.*?)/publico -->[ \t]*\n?", re.S)
# En los .py, lo que sólo vale para el repositorio privado (integraciones con herramientas propias) va entre una línea que dice
# «# <privado>» y otra «# </privado>», con la sangría del código; con el bloque se van hasta dos líneas en blanco.
BLOQUE_PRIVADO_PY = re.compile(r"^[ \t]*# <privado>[ \t]*\n.*?^[ \t]*# </privado>[ \t]*(?:\n|\Z)(?:[ \t]*\n){0,2}",
                               re.S | re.M)
MARCA_PRIVADA_PY = re.compile(r"^[ \t]*# </?privado>", re.M)
REPO_GITHUB = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
AUTOR_PUBLICO = ("Antimxl", "noreply@antimxl.invalid")
CORREOS_COMUNES = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
                   "icloud.com", "me.com", "proton.me", "protonmail.com", "example.com", "ejemplo.com"}
PRIVADO_EXTRA = DATOS / "privado.txt"


def _git(carpeta: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(carpeta), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)


def para_publicar(texto: str, repo_publico: str) -> str:
    """Un .md tal como va en la copia pública: sin bloques privados, con los públicos a la vista y su repositorio."""
    texto = BLOQUE_PUBLICO.sub(lambda m: m.group(1), BLOQUE_PRIVADO.sub("", texto))
    return texto.replace("{{repo}}", repo_publico)


def codigo_para_publicar(texto: str) -> str:
    """Un .py tal como va en la copia pública: sin sus bloques «# <privado>» … «# </privado>»."""
    return BLOQUE_PRIVADO_PY.sub("", texto)


def compila(codigo: str, nombre: str) -> bool:
    try:
        compile(codigo, nombre, "exec")
    except (SyntaxError, ValueError):
        return False
    return True


def terminos_privados(base: Path) -> list[str]:
    """Lo que no puede aparecer en la copia: el titular, sus correos (de config.json, de su cuenta de Claude y de git),
    su usuario del sistema, sus equipos de confianza, el dueño del repositorio privado, las huellas de la lista y las
    líneas de ~/.antimxl/privado.txt."""
    c = config()
    crudos: list[str] = []
    titular = str(c.get("titular") or "")
    if titular and titular != CONFIG_INICIAL["titular"]:
        crudos += [titular] + titular.split()
    correos = [x for x in (c.get("cuentasGoogle") or []) if isinstance(x, str)]
    correos.append(correo_de_claude() or "")
    for clave in ("user.name", "user.email"):
        valor = subprocess.run(["git", "config", "--get", clave], capture_output=True, text=True).stdout.strip()
        if "@" in valor:
            correos.append(valor)
        elif valor:
            crudos += [valor] + valor.split()
    for correo in filter(None, correos):
        local, _, dominio = correo.lower().partition("@")
        crudos += [correo, local] + ([dominio] if dominio not in CORREOS_COMUNES else [])
    crudos.append(CASA.name)
    for d in equipos_de_confianza(c):
        crudos += [str(d.get("nombre") or ""), str(d.get("ssh") or "")]
    for origen in {base, repo() or base}:
        url = _git(origen, "remote", "get-url", "origin").stdout.strip()
        m = re.search(r"github\.com[/:]([A-Za-z0-9-]+)/", url)
        if m:
            crudos.append(m.group(1))
    crudos += autorizados(base)
    if PRIVADO_EXTRA.is_file():
        crudos += [x.strip() for x in PRIVADO_EXTRA.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    vistos: list[str] = []
    for termino in crudos:
        t = termino.strip().lower()
        if len(t) >= 4 and t not in vistos:
            vistos.append(t)
    return vistos


def hallazgos(carpeta: Path, archivos: list[str], terminos: list[str], permitido: str = "") -> list[str]:
    """Dónde aparece cada término. `permitido` (el dueño/nombre del repositorio público, que el README nombra a
    propósito) se quita de cada línea antes de buscar: el resto de la línea se revisa igual."""
    encontrados = []
    for nombre in archivos:
        try:
            texto = (carpeta / nombre).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for numero, linea in enumerate(texto.lower().splitlines(), 1):
            if permitido:
                linea = linea.replace(permitido.lower(), " ")
            for termino in terminos:
                if termino in linea:
                    encontrados.append(f"{nombre}:{numero}: «{termino}»")
    return encontrados


def cmd_exportar(a) -> int:
    base = ESTE_ARCHIVO.parent.parent
    destino = Path(a.carpeta).expanduser().resolve()
    if not REPO_GITHUB.fullmatch(a.repo):
        print("--repo va como dueño/nombre de GitHub, por ejemplo mi-usuario/antimxl.", file=sys.stderr)
        return 2
    if _git(base, "rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        print(f"{base} no es un repositorio git: exportar copia lo que git sigue.", file=sys.stderr)
        return 2
    if _git(base, "status", "--porcelain").stdout.strip():
        print("Hay cambios sin commit en el repositorio de Antimxl: haz commit antes de exportar.", file=sys.stderr)
        return 2
    raiz = Path(_git(base, "rev-parse", "--show-toplevel").stdout.strip()).resolve()
    if destino == raiz or raiz in destino.parents or destino in raiz.parents:
        print("La carpeta de la copia no puede estar dentro del repositorio privado ni contenerlo.", file=sys.stderr)
        return 2
    propio_git = (destino / ".git").exists()
    if not propio_git:
        if destino.exists() and any(destino.iterdir()):
            print(f"{destino} no está vacía y no es la copia de una exportación anterior.", file=sys.stderr)
            return 2
        existente = next((x for x in (destino, *destino.parents) if x.exists()), destino)
        if _git(existente, "rev-parse", "--is-inside-work-tree").stdout.strip() == "true":
            print(f"{destino} está dentro de otro repositorio git: elige una carpeta fuera de cualquier repositorio.",
                  file=sys.stderr)
            return 2
    if propio_git and _git(destino, "status", "--porcelain").stdout.strip():
        print(f"{destino} tiene cambios sin commit: guárdalos o descártalos antes de exportar encima.", file=sys.stderr)
        return 2
    archivos = [x for x in _git(base, "ls-files", "-z").stdout.split("\0") if x]
    version = (leer_json(base / ".claude-plugin" / "plugin.json", {}) or {}).get("version", "")
    if a.dry_run:
        print(f"Exportaría {len(archivos)} archivos de Antimxl {version} a {destino} para {a.repo}.")
        return 0
    destino.mkdir(parents=True, exist_ok=True)
    if propio_git:
        # Una exportación anterior: se quita lo que git sigue allí (recuperable con git) y se copia de nuevo.
        for viejo in [x for x in _git(destino, "ls-files", "-z").stdout.split("\0") if x]:
            (destino / viejo).unlink(missing_ok=True)
    for nombre in archivos:
        origen, copia = base / nombre, destino / nombre
        copia.parent.mkdir(parents=True, exist_ok=True)
        if nombre == LISTA:
            escribir_texto(copia, json.dumps(LISTA_PUBLICA, ensure_ascii=False, indent=2) + "\n")
        elif nombre.endswith(".md"):
            escribir_texto(copia, para_publicar(origen.read_text(encoding="utf-8"), a.repo))
        elif nombre.endswith(".py"):
            escribir_texto(copia, codigo_para_publicar(origen.read_text(encoding="utf-8")))
            shutil.copymode(origen, copia)
        else:
            shutil.copy2(origen, copia)

    def contenido(n: str) -> str:
        return (destino / n).read_text(encoding="utf-8")

    restos = [n for n in archivos
              if (n.endswith(".md") and any(m in contenido(n) for m in ("<!-- privado", "<!-- publico", "{{repo}}")))
              or (n.endswith(".py") and MARCA_PRIVADA_PY.search(contenido(n)))]
    rotos = [n for n in archivos if n.endswith(".py") and n not in restos and not compila(contenido(n), n)]
    encontrados = hallazgos(destino, archivos, terminos_privados(base), a.repo)
    if restos or rotos or encontrados:
        print(f"La copia quedó en {destino}, sin commit, porque hay que corregir esto antes de publicarla:")
        avisos = ([f"{n}: un bloque privado o público sin cerrar, o {{{{repo}}}} sin cambiar" for n in restos]
                  + [f"{n}: sin sus bloques privados ya no es Python válido" for n in rotos] + encontrados)
        for linea in avisos:
            print("  " + linea)
        print("Corrígelo en el repositorio privado (o quita la línea de ~/.antimxl/privado.txt si no es tuya) y vuelve a exportar.")
        return 1
    if not propio_git:
        _git(destino, "init", "-q")
        _git(destino, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(destino, "add", "-A")
    if not _git(destino, "status", "--porcelain").stdout.strip():
        print(f"Sin cambios: la copia en {destino} ya tiene Antimxl {version}.")
        return 0
    nombre_autor, correo_autor = AUTOR_PUBLICO
    # La fecha va en UTC: la zona horaria del equipo también dice dónde vive el titular.
    fecha = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S +0000")
    fechas = {"GIT_AUTHOR_DATE": fecha, "GIT_COMMITTER_DATE": fecha}
    r = _git(destino, "-c", f"user.name={nombre_autor}", "-c", f"user.email={correo_autor}", "commit", "-q",
             "-m", f"Antimxl {version}".strip(), env={**os.environ, **fechas})
    if r.returncode != 0:
        print("No pude hacer el commit: " + (r.stderr.strip() or r.stdout.strip()), file=sys.stderr)
        return 1
    print(f"Copia pública de Antimxl {version} lista en {destino} ({len(archivos)} archivos, un commit de «{nombre_autor}»).")
    print("Revisada: sin tu nombre, tus correos, tu usuario, tus equipos, las huellas de la lista ni el código privado;"
          " la fecha va en UTC.")
    print(f"Para publicarla, crea en GitHub el repositorio {a.repo} (vacío, sin README ni licencia) y luego:")
    print(f"  git -C \"{destino}\" push -u https://github.com/{a.repo}.git main")
    print(f"o, con gh: gh repo create {a.repo} --public --source \"{destino}\" --push")
    return 0


# ---------------------------------------------------------------- instalación

def buscar_claude(explicito: str | None) -> str | None:
    if explicito:
        return explicito
    en_path = shutil.which("claude")
    if en_path:
        return en_path
    candidatos = []
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or CASA / "AppData" / "Local")
        candidatos = glob.glob(str(base / "Claude-Data" / "*" / "claude-code" / "*" / "*" / "claude.exe"))
        candidatos += glob.glob(str(base / "AnthropicClaude" / "**" / "claude.exe"), recursive=True)
    else:
        candidatos = [str(CASA / ".local" / "bin" / "claude"), str(CASA / ".claude" / "local" / "claude")]

    def version(ruta: str):
        return [int(x) for x in re.findall(r"\d+", Path(ruta).parent.parent.name)] or [0]

    existentes = [c for c in candidatos if Path(c).is_file()]
    return max(existentes, key=version) if existentes else None


def poner_variables_de_compactacion(c: dict, simular: bool) -> None:
    ruta = CLAUDE / "settings.json"
    ajustes = leer_json(ruta, {}) or {}
    env = ajustes.setdefault("env", {})
    nuevo = {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(int(c["ventanaCompactacion"]))}
    pct = c.get("porcentajeCompactacion")
    if pct is not None:
        nuevo["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = str(int(pct))
    # Sin porcentaje en config.json, el que haya dejado una versión anterior sobra.
    quitar = pct is None and "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE" in env
    if all(env.get(k) == v for k, v in nuevo.items()) and not quitar:
        print("· Compactación ya configurada en settings.json")
        return
    if simular:
        print(f"· (simulado) settings.json env ← {nuevo}{', sin CLAUDE_AUTOCOMPACT_PCT_OVERRIDE' if quitar else ''}")
        return
    if ruta.exists():
        shutil.copy2(ruta, ruta.with_name("settings.json.antimxl.bak"))
    env.update(nuevo)
    if quitar:
        del env["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"]
    escribir_json(ruta, ajustes)
    print(f"· settings.json: compacta {describir_compactacion(c)}")


def instalar_cli(simular: bool) -> Path:
    destino = DATOS / "antimxl.py"
    bin_dir = CASA / ".local" / "bin"
    if simular:
        print(f"· (simulado) copiar CLI a {destino} y lanzadores en {bin_dir}")
        return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.resolve() != ESTE_ARCHIVO:
        shutil.copy2(ESTE_ARCHIVO, destino)
    bin_dir.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    if WINDOWS:
        (bin_dir / "antimxl.cmd").write_text(f'@echo off\r\n"{python}" -I "{destino}" %*\r\n', encoding="utf-8")
        posix = "/" + python[0].lower() + python[2:].replace("\\", "/") if re.match(r"^[A-Za-z]:\\", python) else python
        sh = f'#!/bin/sh\n# Antimxl para shells tipo bash en Windows. En PowerShell/cmd se usa antimxl.cmd.\nexec "{posix}" -I "$HOME/{destino.relative_to(CASA).as_posix()}" "$@"\n'
    else:
        sh = f'#!/bin/sh\nexec "{python}" -I "{destino}" "$@"\n'
    lanzador = bin_dir / "antimxl"
    escribir_texto(lanzador, sh)
    try:
        lanzador.chmod(0o755)
    except OSError:
        pass
    print(f"· CLI instalada: {destino} (comando `antimxl`)")
    return destino


def correr(orden: list[str], simular: bool, ya_hecho: tuple[str, ...] = ()) -> int:
    print("  $ " + " ".join(f'"{x}"' if " " in x else x for x in orden))
    if simular:
        return 0
    r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace")
    salida = (r.stdout + r.stderr).strip()
    if r.returncode != 0 and any(t in salida.lower() for t in ya_hecho):
        print("    ya estaba hecho")
        return 0
    if salida:
        print("    " + salida.replace("\n", "\n    ")[:1500])
    return r.returncode


def cmd_instalar(a) -> int:
    base = repo() or ESTE_ARCHIVO.parent.parent
    print("Instalando Antimxl")
    DATOS.mkdir(parents=True, exist_ok=True)
    SESIONES.mkdir(parents=True, exist_ok=True)
    c = leer_json(CONFIG, {}) or {}
    if a.titular:
        c["titular"] = a.titular
    if a.cuenta_google:
        c["cuentasGoogle"] = a.cuenta_google
    if (base / LISTA).is_file():
        c["repo"] = str(base)
    c = {**CONFIG_INICIAL, **sin_valores_viejos(c)}
    if not a.dry_run:
        escribir_json(CONFIG, c)
        if not ESTADO.exists():
            cambiar(True, "instalar")
    print(f"· Datos en {DATOS} (encendido: {'sí' if encendido() else 'no'})")
    instalar_cli(a.dry_run)
    poner_variables_de_compactacion(c, a.dry_run)

    claude = buscar_claude(a.claude)
    status_pane = base / "status-pane" / "instalar.py"
    if not a.sin_status_pane and status_pane.is_file():
        print("· status-pane:")
        orden = [sys.executable, str(status_pane)] + (["--claude", claude] if claude else ["--sin-plugins"]) + (["--dry-run"] if a.dry_run else [])
        if correr(orden, False) != 0:
            print("  status-pane no se instaló del todo; revisa la salida de arriba.")

    if not a.sin_plugin:
        if not claude:
            print("· No encontré el comando claude: instala el plugin con «/plugin install antimxl --marketplace <origen>».")
        else:
            origen = a.origen or str(base)
            print(f"· Plugin desde {origen}:")
            correr([claude, "plugin", "marketplace", "add", origen], a.dry_run, ("already",))
            correr([claude, "plugin", "marketplace", "update", "antimxl"], a.dry_run)
            if correr([claude, "plugin", "install", "antimxl@antimxl", "--scope", "user"], a.dry_run) != 0:
                correr([claude, "plugin", "install", "antimxl@antimxl"], a.dry_run)
            correr([claude, "plugin", "enable", "antimxl@antimxl"], a.dry_run, ("already enabled",))

    print("Listo. Las sesiones nuevas de Claude Code arrancan con Antimxl encendido; `antimxl apagar` lo apaga.")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="antimxl", description="Interruptor y herramientas del modo autónomo Antimxl.")
    sub = p.add_subparsers(dest="orden")
    e = sub.add_parser("estado", help="encendido o apagado, autorización y sesiones")
    e.add_argument("--json", action="store_true")
    e.set_defaults(fn=cmd_estado)
    for nombre, fn, ayuda in (("encender", cmd_encender, "enciende Antimxl en todas las sesiones"),
                              ("apagar", cmd_apagar, "apaga Antimxl en todas las sesiones")):
        x = sub.add_parser(nombre, help=ayuda)
        x.add_argument("--por", default="cli", help="quién lo cambia (por ejemplo, cli)")
        x.set_defaults(fn=fn)
    cp = sub.add_parser("copiloto", help="el agente que estudia y responde por el titular las preguntas no reservadas")
    cp.add_argument("accion", nargs="?", choices=("encender", "apagar"))
    cp.add_argument("--por", default="cli", help="quién lo cambia (por ejemplo, cli)")
    cp.set_defaults(fn=cmd_copiloto)
    s = sub.add_parser("sesiones", help="sesiones de Claude con su estado de Antimxl")
    s.add_argument("--json", action="store_true")
    s.add_argument("--todas", action="store_true", help="incluye las terminadas")
    s.add_argument("--max", type=int, default=30)
    s.set_defaults(fn=cmd_sesiones)
    pl = sub.add_parser("plataformas", help="busca en el registro de plataformas")
    pl.add_argument("texto", nargs="?")
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(fn=cmd_plataformas)
    pf = sub.add_parser("preflight", help="verifica de una vez las sesiones que pide una tarea")
    pf.add_argument("texto", nargs="*", help="la tarea; sin texto, todas las plataformas del registro")
    pf.add_argument("--json", action="store_true")
    pf.add_argument("--timeout", type=int, default=15, help="segundos por orden")
    pf.set_defaults(fn=cmd_preflight)
    fi = sub.add_parser("ficha", help="qué tiene y qué le falta a la ficha de Cerrajero para llenar formularios")
    fi.add_argument("entidad", nargs="?", help="persona:<clave> o empresa:<clave>; sin ella, todas")
    fi.add_argument("--tipo", help="sólo lo que pide ese formulario: " + ", ".join(TIPOS_DE_FORMULARIO)
                    + "; varios, separados por coma")
    fi.add_argument("--preguntas", action="store_true", help="lo que falta, como preguntas para el titular")
    fi.add_argument("--guardar", action="store_true", help="escribe el cuadro en ~/.antimxl/ficha-cuadro.md")
    fi.add_argument("--json", action="store_true")
    fi.set_defaults(fn=cmd_ficha)
    do = sub.add_parser("documento", help="dónde está cada documento legal o fiscal (acta, constancia…)")
    do.add_argument("entidad", nargs="?")
    do.add_argument("tipo", nargs="?", help="acta_constitutiva, constancia_fiscal, comprobante_domicilio…")
    do.add_argument("ubicacion", nargs="?", help="ruta local o enlace")
    do.add_argument("--nota")
    do.add_argument("--por-confirmar", action="store_true", help="la ubicación es una conjetura")
    do.add_argument("--confirmar", action="store_true", help="el titular confirmó el que ya estaba anotado")
    do.add_argument("--quitar", action="store_true")
    do.add_argument("--json", action="store_true")
    do.set_defaults(fn=cmd_documento)
    co = sub.add_parser("confiar", help="el titular autoriza cambios sin preguntar en un equipo suyo")
    co.add_argument("nombre", nargs="?", help="sin nombre, este equipo")
    co.add_argument("--ssh", help="host de otro equipo suyo (usuario@host o alias de ~/.ssh/config)")
    co.set_defaults(fn=cmd_confiar)
    de = sub.add_parser("desconfiar", help="quita un equipo de confianza")
    de.add_argument("nombre", nargs="?", help="sin nombre, este equipo")
    de.set_defaults(fn=cmd_desconfiar)
    di = sub.add_parser("dispositivos", help="equipos de confianza y qué cubre la autorización")
    di.add_argument("--json", action="store_true")
    di.set_defaults(fn=cmd_dispositivos)
    cf = sub.add_parser("config", help="ver o cambiar ~/.antimxl/config.json")
    cf.add_argument("clave", nargs="?")
    cf.add_argument("valor", nargs="?")
    cf.set_defaults(fn=cmd_config)
    for nombre, fn, ayuda in (("autorizar", cmd_autorizar, "autoriza un correo (propietario del repo)"),
                              ("revocar", cmd_revocar, "revoca un correo (propietario del repo)")):
        x = sub.add_parser(nombre, help=ayuda)
        x.add_argument("correo")
        x.add_argument("--push", action="store_true", help="publica el cambio con git push")
        x.set_defaults(fn=fn)
    ex = sub.add_parser("exportar", help="deja una copia pública, sin tus datos ni la historia, lista para publicar")
    ex.add_argument("carpeta", help="carpeta nueva o vacía (o la de una exportación anterior), fuera de este repositorio")
    ex.add_argument("--repo", required=True, help="dueño/nombre del repositorio público en GitHub")
    ex.add_argument("--dry-run", action="store_true")
    ex.set_defaults(fn=cmd_exportar)
    i = sub.add_parser("instalar", help="instala o actualiza Antimxl en este equipo")
    i.add_argument("--titular")
    i.add_argument("--cuenta-google", action="append", help="repetible: cuentas de Google para «Continuar con Google»")
    i.add_argument("--origen", help="de dónde instalar el plugin: carpeta o propietario/repo de GitHub")
    i.add_argument("--claude", help="ruta del ejecutable de Claude Code")
    i.add_argument("--sin-status-pane", action="store_true")
    i.add_argument("--sin-plugin", action="store_true")
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(fn=cmd_instalar)
    a = p.parse_args(argv)
    if not getattr(a, "fn", None):
        return cmd_estado(argparse.Namespace(json=False))
    return a.fn(a)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
