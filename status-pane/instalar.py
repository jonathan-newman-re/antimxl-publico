#!/usr/bin/env python3
"""
Instala status-pane (https://github.com/naorlov/status-pane, licencia MIT) para Antimxl.

a) Clona el repositorio en ~/.local/share/status-pane (o en STATUS_PANE_DIR), o lo adelanta solo
   por fast-forward. En Windows lo deja con windows.patch aplicado y no avanza a un commit donde el
   parche no aplique: sin el parche, la compuerta llama os.kill sobre el PID de Claude Code, y en
   Windows os.kill termina el proceso.
b) Registra la compuerta Stop (hooks/status-gate.py) en ~/.claude/settings.json.
c) Instala desde el clon los plugins status-pane-inbox y status-pane-request-view.

Nunca toca ~/.claude/CLAUDE.md: Antimxl inyecta las instrucciones del estado.
Solo usa la biblioteca estándar y corre con Python 3.8 o posterior. Se puede repetir.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "https://github.com/naorlov/status-pane"
REVIEWED = "3cf58a9"
MARKETPLACE = "status-pane"
PLUGINS = {"status-pane-inbox": "plugin", "status-pane-request-view": "request-view-plugin"}
GATE = "status-gate.py"
# Lo que Antimxl usa del clon. Upstream lo quitó al reescribirse en Go como pitwall.
NECESARIOS = ("bin/status-pane", f"hooks/{GATE}")
WINDOWS = os.name == "nt"
PATCH = Path(__file__).resolve().parent / "windows.patch"
# Que una variable heredada (por ejemplo, dentro de un hook de git) no lleve los comandos a otro repositorio.
GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}


class Falla(Exception):
    """Un error tras el cual los pasos siguientes no tienen sentido."""


def mostrar(cmd) -> str:
    partes = [str(parte) for parte in cmd]
    return subprocess.list2cmdline(partes) if WINDOWS else shlex.join(partes)


def corto(commit) -> str:
    return commit[:7] if commit else "?"


def misma_ruta(a, b) -> bool:
    if not a or not b:
        return False
    return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))


def sin_cr(ruta: Path) -> bytes:
    return ruta.read_bytes().replace(b"\r\n", b"\n")


def archivos_del_parche() -> set:
    return set(re.findall(r"^diff --git a/\S+ b/(\S+)$", PATCH.read_text(encoding="utf-8"), re.M))


def escribir_atomico(ruta: Path, datos: bytes) -> None:
    fd, temporal = tempfile.mkstemp(dir=str(ruta.parent), prefix=ruta.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as archivo:
            archivo.write(datos)
            archivo.flush()
            os.fsync(archivo.fileno())
        if ruta.exists():
            shutil.copymode(str(ruta), temporal)
        try:
            os.replace(temporal, str(ruta))
        except PermissionError:
            # Windows no reemplaza un archivo que otro proceso tiene abierto sin compartir el borrado.
            ruta.write_bytes(datos)
            os.unlink(temporal)
    finally:
        if os.path.exists(temporal):
            os.unlink(temporal)


class Instalacion:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.dry_run = args.dry_run
        self.errores: list = []
        self.avisos: list = []
        self.detenida = False
        destino = os.environ.get("STATUS_PANE_DIR") or "~/.local/share/status-pane"
        self.clon = Path(os.path.abspath(os.path.expanduser(destino)))
        self.parche = PATCH

    # -- mensajes y comandos ------------------------------------------------------------------

    def error(self, texto: str) -> None:
        self.errores.append(texto)
        print(f"ERROR: {texto}", flush=True)

    def aviso(self, texto: str) -> None:
        self.avisos.append(texto)
        print(f"AVISO: {texto}", flush=True)

    def plan(self, cmd) -> None:
        print(f"  (dry-run) {mostrar(cmd)}", flush=True)

    def correr(self, cmd, cambia=True, capturar=False, env=None, binario=False) -> subprocess.CompletedProcess:
        """Corre cmd; con --dry-run, uno que cambia algo solo se muestra."""
        cmd = [str(parte) for parte in cmd]
        vacio = b"" if binario else ""
        if cambia:
            if self.dry_run:
                self.plan(cmd)
                return subprocess.CompletedProcess(cmd, 0, vacio, vacio)
            print(f"  $ {mostrar(cmd)}", flush=True)
        opciones = {"env": env}
        if capturar or binario:
            opciones["capture_output"] = True
            if not binario:
                opciones.update(encoding="utf-8", errors="replace")
        try:
            return subprocess.run(cmd, **opciones)
        except OSError as e:
            return subprocess.CompletedProcess(cmd, 127, vacio, str(e).encode() if binario else str(e))

    def git(self, *args, cambia=False, capturar=True, env=None, binario=False, red=False) -> subprocess.CompletedProcess:
        entorno = dict(env or GIT_ENV)
        if red:
            entorno["GIT_TERMINAL_PROMPT"] = "0"
        return self.correr(["git", "-C", self.clon, *args], cambia=cambia, capturar=capturar, env=entorno, binario=binario)

    def rev(self, nombre: str):
        r = self.git("rev-parse", "--verify", "-q", nombre + "^{commit}")
        return r.stdout.strip() if r.returncode == 0 else None

    # -- a) clon y parche -----------------------------------------------------------------------

    def preparar_parche(self, carpeta: Path) -> None:
        # Un checkout con core.autocrlf=true le pone CRLF al parche, y git apply ya no lo reconoce.
        if WINDOWS and PATCH.is_file() and b"\r\n" in PATCH.read_bytes():
            self.parche = carpeta / PATCH.name
            self.parche.write_bytes(sin_cr(PATCH))

    def paso_clon(self) -> None:
        print(f"== Repositorio: {self.clon}", flush=True)
        if not shutil.which("git"):
            raise Falla("git no está en el PATH.")
        if WINDOWS and not PATCH.is_file():
            raise Falla(f"no encuentro {PATCH}; debe estar junto a instalar.py.")
        if (self.clon / ".git").exists():
            self.actualizar()
        elif self.clon.exists() and (not self.clon.is_dir() or any(self.clon.iterdir())):
            raise Falla(f"{self.clon} existe y no es un clon de git; elige otra carpeta con STATUS_PANE_DIR.")
        else:
            self.clonar()
        if (self.clon / ".git").exists():
            self.revisar_version()

    def parche_aplica(self, commit: str) -> bool:
        """Si windows.patch aplica sobre commit, probado en un índice temporal, sin tocar el clon."""
        with tempfile.TemporaryDirectory(prefix="status-pane-") as temporal:
            env = dict(GIT_ENV, GIT_INDEX_FILE=os.path.join(temporal, "index"))
            if self.git("read-tree", commit, env=env).returncode != 0:
                return False
            return self.git("apply", "--cached", "--check", self.parche, env=env).returncode == 0

    def sirve(self, commit: str) -> bool:
        """Si commit trae el visor y la compuerta."""
        return all(self.git("cat-file", "-e", f"{commit}:{archivo}").returncode == 0 for archivo in NECESARIOS)

    def volver_a_la_revisada(self) -> None:
        """Lleva el clon a REVIEWED cuando su versión ya no trae el visor y la compuerta, sin perder cambios locales."""
        if not self.sirve(REVIEWED):
            raise Falla(f"{self.clon} no parece un clon de status-pane (falta {' o '.join(NECESARIOS)}); no lo toco.")
        self.aviso(
            f"la versión actual de upstream ({corto(self.rev('HEAD'))}) ya no trae {' ni '.join(NECESARIOS)}; "
            f"dejo el clon en {REVIEWED}, la versión revisada."
        )
        r = self.git("reset", "-q", "--keep", REVIEWED, cambia=True)
        if r.returncode != 0:
            raise Falla(f"git reset --keep {REVIEWED} falló: {r.stderr.strip()}")

    def clonar(self) -> None:
        cmd = ["git", "clone", "-q"]
        if WINDOWS:
            # Sin checkout: ningún archivo sin parche llega al disco antes de elegir el commit. LF,
            # como en upstream, aunque la configuración global tenga core.autocrlf=true.
            cmd += ["--no-checkout", "-c", "core.autocrlf=false"]
        cmd += [REPO, self.clon]
        if self.dry_run:
            self.plan(cmd)
            if WINDOWS:
                self.plan(["git", "-C", self.clon, "reset", "-q", "--hard", "HEAD"])
                self.plan(["git", "-C", self.clon, "apply", self.parche])
            return
        self.clon.parent.mkdir(parents=True, exist_ok=True)
        r = self.correr(cmd, env=dict(GIT_ENV, GIT_TERMINAL_PROMPT="0"))
        if r.returncode != 0:
            raise Falla(f"git clone {REPO} falló (código {r.returncode}).")
        if not WINDOWS:
            if not self.sirve("HEAD"):
                self.volver_a_la_revisada()
            return
        objetivo = self.rev("HEAD")
        if not self.parche_aplica(objetivo):
            if not self.parche_aplica(REVIEWED):
                raise Falla(f"windows.patch no aplica sobre {corto(objetivo)} ni sobre {REVIEWED}; el clon queda sin archivos.")
            self.error(
                f"windows.patch no aplica sobre la versión actual de upstream ({corto(objetivo)}); dejo el clon en "
                f"{REVIEWED}, la versión revisada. Para avanzar hace falta un parche nuevo."
            )
            objetivo = REVIEWED
        r = self.git("reset", "-q", "--hard", objetivo, cambia=True)
        if r.returncode != 0:
            raise Falla(f"git reset --hard {corto(objetivo)} falló: {r.stderr.strip()}")
        self.aplicar()

    def actualizar(self) -> None:
        if not self.sirve("HEAD"):
            # Un instalador anterior pudo avanzar el clon hasta pitwall. Con commits propios no lo toco.
            if self.git("merge-base", "--is-ancestor", "HEAD", "@{u}").returncode != 0:
                raise Falla(f"{self.clon} no trae {' ni '.join(NECESARIOS)} y tiene commits propios o no sigue a upstream; no lo toco.")
            self.volver_a_la_revisada()
        r = self.git("fetch", "-q", cambia=True, red=True)
        if r.returncode != 0:
            self.aviso(f"git fetch falló; sigo con lo que ya tiene el clon. {r.stderr.strip()}")
        elif self.dry_run:
            print("  (dry-run) sin fetch, lo que sigue usa la última copia conocida de upstream.", flush=True)
        head = self.rev("HEAD")
        objetivo = self.elegir_objetivo(head)
        if WINDOWS:
            self.parchear(head, objetivo)
        elif objetivo == head:
            print(f"El clon está al día ({corto(head)}).", flush=True)
        else:
            r = self.git("merge", "-q", "--ff-only", objetivo, cambia=True)
            if r.returncode != 0:
                self.aviso(f"git merge --ff-only falló; el clon sigue en {corto(head)}. {r.stderr.strip()}")

    def elegir_objetivo(self, head: str) -> str:
        """El commit al que avanzar: el de upstream si es fast-forward y, en Windows, si el parche aplica."""
        upstream = self.rev("@{u}")
        if upstream is None:
            self.aviso("la rama del clon no sigue ninguna rama remota; no lo actualizo.")
            return head
        if upstream == head:
            return head
        if self.git("merge-base", "--is-ancestor", head, upstream).returncode != 0:
            self.aviso("el clon tiene commits propios o upstream reescribió su historia; solo avanzo por fast-forward, así que no lo actualizo.")
            return head
        if WINDOWS and not self.parche_aplica(upstream):
            self.error(
                f"upstream avanzó a {corto(upstream)}, pero windows.patch no aplica ahí; el clon se queda en "
                f"{corto(head)} con el parche. Para avanzar hace falta un parche nuevo."
            )
            return head
        if not self.sirve(upstream):
            self.aviso(
                f"upstream avanzó a {corto(upstream)}, que ya no trae {' ni '.join(NECESARIOS)}; "
                f"el clon se queda en {corto(head)}."
            )
            return head
        return upstream

    def parchear(self, head: str, objetivo: str) -> None:
        if not self.parche_aplica(objetivo):
            raise Falla(f"windows.patch no aplica sobre {corto(objetivo)}; dejo el clon como está.")
        # Contra HEAD, para contar también lo que esté en el índice.
        cambiados = set(self.git("diff", "HEAD", "--name-only", "-z").stdout.split("\0")) - {""}
        aplicado = (
            bool(cambiados)
            and cambiados <= archivos_del_parche()
            and self.git("apply", "-R", "--check", self.parche).returncode == 0
        )
        if aplicado and objetivo == head:
            print(f"windows.patch ya está aplicado sobre {corto(head)}.", flush=True)
            return
        if cambiados and not aplicado:
            self.respaldar()
        if self.git("diff", "--cached", "--quiet").returncode != 0:
            # git checkout -- . restaura desde el índice: primero lo devuelvo a HEAD.
            r = self.git("reset", "-q", cambia=True)
            if r.returncode != 0:
                raise Falla(f"git reset falló: {r.stderr.strip()}")
        r = self.git("checkout", "--", ".", cambia=True)
        if r.returncode != 0:
            raise Falla(f"git checkout -- . falló: {r.stderr.strip()}")
        if objetivo != head:
            r = self.git("merge", "-q", "--ff-only", objetivo, cambia=True)
            if r.returncode != 0:
                self.aviso(f"git merge --ff-only falló; el clon sigue en {corto(head)}. {r.stderr.strip()}")
        self.aplicar()

    def respaldar(self) -> None:
        """Guarda en .git los cambios del clon que no son este windows.patch, antes de que git checkout los descarte."""
        carpeta = self.git("rev-parse", "--absolute-git-dir").stdout.strip()
        destino = Path(carpeta) / f"instalar-respaldo-{datetime.datetime.now():%Y%m%d-%H%M%S}.diff"
        if self.dry_run:
            print(f"  (dry-run) guardaría los cambios del clon que no son este windows.patch en {destino}", flush=True)
            return
        diff = ("diff", "HEAD", "--binary", "--no-ext-diff", "--no-color", "--src-prefix=a/", "--dst-prefix=b/")
        destino.write_bytes(self.git(*diff, binario=True).stdout)
        self.aviso(
            f"el clon tenía cambios que no son este windows.patch (una versión anterior del parche o cambios "
            f"locales); los guardé en {destino} antes de descartarlos."
        )

    def aplicar(self) -> None:
        r = self.git("apply", self.parche, cambia=True)
        if r.returncode != 0:
            raise Falla(f"git apply windows.patch falló y el clon quedó sin parche:\n{r.stderr.strip()}")
        if not self.dry_run:
            print("windows.patch aplicado.", flush=True)

    def revisar_version(self) -> None:
        head, revisado = self.rev("HEAD"), self.rev(REVIEWED)
        if head is None:
            return
        if revisado is None:
            self.aviso(f"el clon no contiene {REVIEWED}, la versión revisada: revisa todo el código antes de usarlo.")
        elif head == revisado:
            print(f"El clon está en {REVIEWED}, la versión revisada.", flush=True)
        elif self.git("merge-base", "--is-ancestor", revisado, head).returncode == 0:
            cuantos = self.git("rev-list", "--count", f"{revisado}..{head}").stdout.strip()
            self.aviso(
                f"el clon está {cuantos} commit(s) por delante de {REVIEWED}, la versión revisada. Revísalos con: "
                f"{mostrar(['git', '-C', self.clon, 'log', '-p', REVIEWED + '..HEAD'])}"
            )
        else:
            self.aviso(
                f"HEAD ({corto(head)}) no desciende de {REVIEWED}, la versión revisada: upstream reescribió su "
                "historia. Revisa todo el código antes de usarlo."
            )

    # -- b) compuerta Stop ------------------------------------------------------------------------

    def comando_hook(self) -> str:
        if not WINDOWS:
            return f"~/.claude/hooks/{GATE}"
        ruta = (self.clon / "hooks" / GATE).as_posix()
        if any(caracter in ruta for caracter in '"$`%'):
            raise Falla(f"la ruta {ruta} tiene caracteres que el comando del hook no puede citar; usa otra con STATUS_PANE_DIR.")
        return f'python -X utf8 "{ruta}"'

    def paso_hook(self) -> None:
        print("== Compuerta Stop", flush=True)
        claude = Path.home() / ".claude"
        if not self.dry_run and not (self.clon / "hooks" / GATE).is_file():
            raise Falla(f"no encuentro {self.clon / 'hooks' / GATE}.")
        comando = self.comando_hook()
        self.crear_carpeta(claude / "status")
        if WINDOWS:
            self.revisar_windows()
        else:
            self.enlazar(claude)
        self.registrar(claude / "settings.json", comando)

    def crear_carpeta(self, carpeta: Path) -> None:
        if carpeta.is_dir():
            return
        if self.dry_run:
            self.plan(["mkdir", "-p", carpeta])
        else:
            carpeta.mkdir(parents=True, exist_ok=True)

    def revisar_windows(self) -> None:
        home = os.environ.get("HOME")
        if home and not misma_ruta(home, Path.home()):
            self.aviso(
                f"HOME ({home}) no es {Path.home()}: el plugin busca el estado bajo HOME y la compuerta bajo "
                "USERPROFILE, así que no verían los mismos archivos."
            )
        python = shutil.which("python")
        if python is None:
            self.aviso("python no está en el PATH, y el hook lo llama así: la compuerta no correría.")
            return
        try:
            r = subprocess.run(
                [python, "-c", "import sys; print(sys.version_info >= (3, 8))"],
                capture_output=True, text=True, timeout=60,
            )
            funciona = r.returncode == 0 and r.stdout.strip() == "True"
        except (OSError, subprocess.SubprocessError):
            funciona = False
        if not funciona:
            self.aviso(f"{python} no corre o es anterior a 3.8; la compuerta necesita Python 3.8 o posterior como `python`.")

    def enlazar(self, claude: Path) -> None:
        """Los enlaces de upstream: ~/.claude/bin/status-pane, status-pane-inbox-wait y ~/.claude/hooks/status-gate.py."""
        enlaces = [
            (self.clon / "bin" / "status-pane", claude / "bin" / "status-pane"),
            (self.clon / "bin" / "status-pane-inbox-wait", claude / "bin" / "status-pane-inbox-wait"),
            (self.clon / "hooks" / GATE, claude / "hooks" / GATE),
        ]
        for origen, destino in enlaces:
            if destino.is_symlink() and os.readlink(str(destino)) == str(origen):
                continue
            if self.dry_run:
                self.plan(["ln", "-sf", origen, destino])
                continue
            if destino.is_dir() and not destino.is_symlink():
                raise Falla(f"{destino} es una carpeta; no la reemplazo.")
            destino.parent.mkdir(parents=True, exist_ok=True)
            temporal = destino.with_name(destino.name + ".instalar")
            if temporal.is_symlink() or temporal.exists():
                temporal.unlink()
            os.symlink(str(origen), str(temporal))
            os.replace(str(temporal), str(destino))
            print(f"  {destino} -> {origen}", flush=True)
        if not shutil.which("status-pane"):
            print("El visor queda en ~/.claude/bin/status-pane; para llamarlo como status-pane, añade ~/.claude/bin al PATH.")

    def registrar(self, ruta: Path, comando: str) -> None:
        real = Path(os.path.realpath(str(ruta)))
        ajustes = {}
        if real.exists():
            try:
                texto = real.read_text(encoding="utf-8-sig")
                ajustes = json.loads(texto) if texto.strip() else {}
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                raise Falla(f"{real} no es JSON válido ({e}); no lo toco. Corrígelo o usa --sin-hook.")
        if not isinstance(ajustes, dict):
            raise Falla(f"{real} no contiene un objeto JSON; no lo toco.")
        hooks = ajustes.get("hooks", {})
        stop = hooks.get("Stop", []) if isinstance(hooks, dict) else None
        if not isinstance(stop, list):
            raise Falla(f'"hooks" o "hooks.Stop" de {real} no tienen la forma esperada; no lo toco.')

        def es_compuerta(hook) -> bool:
            return isinstance(hook, dict) and GATE in str(hook.get("command", ""))

        def con_compuerta(grupo) -> bool:
            return isinstance(grupo, dict) and isinstance(grupo.get("hooks"), list) and any(map(es_compuerta, grupo["hooks"]))

        actuales = [hook for grupo in stop if con_compuerta(grupo) for hook in grupo["hooks"] if es_compuerta(hook)]
        if len(actuales) == 1 and actuales[0].get("type") == "command" and actuales[0].get("command") == comando:
            print(f"La compuerta ya está registrada en {real}.", flush=True)
            return
        nuevo = []
        for grupo in stop:
            if con_compuerta(grupo):
                resto = [hook for hook in grupo["hooks"] if not es_compuerta(hook)]
                if resto:
                    nuevo.append({**grupo, "hooks": resto})
            else:
                nuevo.append(grupo)
        nuevo.append({"hooks": [{"type": "command", "command": comando}]})
        # Copias, para que el orden y el resto de las claves queden como estaban.
        hooks = dict(hooks)
        hooks["Stop"] = nuevo
        ajustes = dict(ajustes)
        ajustes["hooks"] = hooks
        prefijo = "  (dry-run) " if self.dry_run else "  "
        for hook in actuales:
            print(f"{prefijo}quito de hooks.Stop: {hook.get('command')}", flush=True)
        print(f"{prefijo}añado a hooks.Stop: {comando}", flush=True)
        if self.dry_run:
            return
        real.parent.mkdir(parents=True, exist_ok=True)
        if real.exists():
            respaldo = real.with_name(real.name + ".status-pane.bak")
            shutil.copy2(str(real), str(respaldo))
            print(f"  respaldo: {respaldo}", flush=True)
        escribir_atomico(real, (json.dumps(ajustes, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        print(f"Compuerta registrada en {real}.", flush=True)

    # -- c) plugins ---------------------------------------------------------------------------------

    def buscar_claude(self):
        pedido = self.args.claude
        if pedido:
            ruta = os.path.expanduser(pedido)
            encontrado = os.path.abspath(ruta) if os.path.isfile(ruta) else shutil.which(ruta)
            if not encontrado:
                self.error(f"--claude {pedido}: no existe ese archivo ni está en el PATH.")
            return encontrado
        encontrado = shutil.which("claude")
        if not encontrado:
            a_mano = [["marketplace", "add", str(self.clon)]] + [["install", f"{p}@{MARKETPLACE}"] for p in PLUGINS]
            self.error(
                "claude no está en el PATH; repite con --claude RUTA, o instala a mano: "
                + "; ".join(mostrar(["claude", "plugin", *pasos]) for pasos in a_mano)
            )
        return encontrado

    def json_de(self, cmd):
        r = self.correr(cmd, cambia=False, capturar=True)
        if r.returncode == 0:
            try:
                return json.loads(r.stdout)
            except json.JSONDecodeError:
                pass
        self.error(f"{mostrar(cmd)} no devolvió JSON (código {r.returncode}): {(r.stderr or r.stdout).strip()[:300]}")
        return None

    def marketplace(self, claude: str):
        """(si se pudo leer la lista, la entrada del marketplace status-pane o None)."""
        lista = self.json_de([claude, "plugin", "marketplace", "list", "--json"])
        if not isinstance(lista, list):
            return False, None
        return True, next((m for m in lista if isinstance(m, dict) and m.get("name") == MARKETPLACE), None)

    def instalados(self, claude: str) -> dict:
        lista = self.json_de([claude, "plugin", "list", "--json"])
        return {p.get("id"): p for p in lista if isinstance(p, dict)} if isinstance(lista, list) else {}

    def paso_plugins(self) -> None:
        print("== Plugins", flush=True)
        claude = self.buscar_claude()
        if claude is None:
            return
        if self.dry_run:
            self.plan([claude, "plugin", "marketplace", "add", self.clon])
            for nombre in PLUGINS:
                print(f"  (dry-run) {mostrar([claude, 'plugin', 'install', nombre + '@' + MARKETPLACE])}  (update si ya está)", flush=True)
            return
        leido, entrada = self.marketplace(claude)
        if not leido:
            return
        if entrada is None:
            r = self.correr([claude, "plugin", "marketplace", "add", self.clon])
            leido, entrada = self.marketplace(claude)
            if not leido:
                return
            if entrada is None:
                self.error(f"no pude agregar el marketplace {MARKETPLACE} desde {self.clon} (código {r.returncode}).")
                return
        if entrada.get("source") != "directory" or not misma_ruta(entrada.get("path"), self.clon):
            origen = entrada.get("path") or entrada.get("repo") or entrada.get("url") or entrada.get("source")
            self.error(
                f"el marketplace {MARKETPLACE} ya existe y apunta a {origen}, no al clon. Quítalo con "
                f"{mostrar([claude, 'plugin', 'marketplace', 'remove', MARKETPLACE])} y repite."
            )
            return
        instalados = self.instalados(claude)
        for nombre in PLUGINS:
            plugin = f"{nombre}@{MARKETPLACE}"
            accion = "update" if plugin in instalados else "install"
            r = self.correr([claude, "plugin", accion, plugin])
            if r.returncode != 0:
                reportar = self.aviso if accion == "update" else self.error
                reportar(f"claude plugin {accion} {plugin} terminó con código {r.returncode}.")
        instalados = self.instalados(claude)
        for nombre, carpeta in PLUGINS.items():
            self.comparar_copia(claude, f"{nombre}@{MARKETPLACE}", self.clon / carpeta, instalados.get(f"{nombre}@{MARKETPLACE}"))

    def comparar_copia(self, claude: str, plugin: str, fuente: Path, entrada) -> None:
        """Claude Code usa una copia del plugin y no la renueva si la versión no cambió: que tenga el parche."""
        if entrada is None:
            self.aviso(f"{plugin} no aparece en `claude plugin list`.")
            return
        # readFromFolder: Claude Code lee el plugin de esa carpeta; si no, de su copia en installPath.
        usada = entrada.get("readFromFolder") or entrada.get("installPath")
        original = fuente / "hooks" / "register.tsx"
        copia = Path(usada or "") / "hooks" / "register.tsx"
        if not usada or not copia.is_file() or not original.is_file():
            self.aviso(f"no pude comparar la copia instalada de {plugin} con el clon.")
        elif sin_cr(copia) != sin_cr(original):
            self.aviso(
                f"la copia de {plugin} que usa Claude Code ({usada}) no es la del clon: no la renueva si la "
                f"versión no cambió. Reinstálalo con {mostrar([claude, 'plugin', 'uninstall', '--keep-data', plugin])} "
                f"y {mostrar([claude, 'plugin', 'install', plugin])}"
            )
        else:
            print(f"{plugin}: la copia que usa Claude Code coincide con el clon.", flush=True)

    # -- cierre -------------------------------------------------------------------------------------

    def resumen(self) -> None:
        if self.errores:
            print(f"\nTerminó con {len(self.errores)} error(es):")
            for texto in self.errores:
                print(f"  - {texto}")
            if self.detenida:
                print("Me detuve en ese error: los pasos siguientes no se hicieron.")
        elif self.dry_run:
            print("\nFin del dry-run: no cambié nada.")
        elif self.args.solo_parche or (self.args.sin_hook and self.args.sin_plugins):
            print("\nListo: el clon está preparado.")
        else:
            print("\nListo. Reinicia Claude Code para que cargue los cambios.")
        if self.avisos:
            print(f"({len(self.avisos)} aviso(s) arriba.)")


def main(argv=None) -> int:
    # UTF-8 también cuando la salida va a una tubería (Git Bash, un archivo); la consola de Windows ya lo es.
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(
        prog="instalar.py",
        description="Instala status-pane para Antimxl: el clon (con windows.patch en Windows), la compuerta Stop y los plugins.",
    )
    parser.add_argument("--solo-parche", action="store_true", help="solo clona o actualiza el repositorio (y en Windows aplica el parche)")
    parser.add_argument("--sin-plugins", action="store_true", help="no instala ni actualiza los plugins")
    parser.add_argument("--sin-hook", action="store_true", help="no registra la compuerta en ~/.claude/settings.json")
    parser.add_argument("--claude", metavar="RUTA", help="el ejecutable de Claude Code, si claude no está en el PATH")
    parser.add_argument("--dry-run", action="store_true", help="muestra lo que haría, sin cambiar nada")
    args = parser.parse_args(argv)

    instalacion = Instalacion(args)
    with tempfile.TemporaryDirectory(prefix="status-pane-parche-") as temporal:
        try:
            instalacion.preparar_parche(Path(temporal))
            instalacion.paso_clon()
            if not args.solo_parche:
                if not args.sin_hook:
                    instalacion.paso_hook()
                if not args.sin_plugins:
                    instalacion.paso_plugins()
        except Falla as falla:
            instalacion.error(str(falla))
            instalacion.detenida = True
        except OSError as e:
            instalacion.error(f"error del sistema: {e}")
            instalacion.detenida = True
    instalacion.resumen()
    return 1 if instalacion.errores else 0


if __name__ == "__main__":
    sys.exit(main())
