#!/usr/bin/env python3
"""
Prueba la compuerta de status-pane (hooks/status-gate.py) con windows.patch aplicado, sin tocar la
instalación: clona status-pane en una carpeta temporal, aplica el parche y corre la compuerta con
transcripciones sintéticas, bajo una carpeta personal falsa (HOME y USERPROFILE).

    python probar_compuerta.py [--repo RUTA_O_URL] [--parche ARCHIVO]

--repo    de dónde clonar: por omisión el clon instalado (STATUS_PANE_DIR o
          ~/.local/share/status-pane) si existe, si no GitHub. Se copia sin enlaces duros, así que
          el original no cambia.
--parche  por omisión, windows.patch junto a este archivo. Con un parche anterior se ve qué casos
          cambian.

Termina con código 1 si algún caso no da lo esperado. Solo usa la biblioteca estándar y corre con
Python 3.8 o posterior.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple, Optional

AQUI = Path(__file__).resolve().parent
UPSTREAM = "https://github.com/naorlov/status-pane"
SESION = "prueba-compuerta"
WINDOWS = os.name == "nt"
# Que una variable heredada (por ejemplo, dentro de un hook de git) no lleve los comandos a otro repositorio.
GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
# Fragmentos de los motivos de bloqueo de la compuerta.
ATRASADO = "is behind this turn's work"
CONTRADICTORIO = "contradict themselves"

ESTADO_VALIDO = """# Goal
Probar la compuerta, con acentos: canción, año

# Waiting on you

# Steps
- [x] Preparar
- [>] Probar
  - [ ] Caso
- [ ] Entregar
"""
# Dos pasos de primer nivel en curso: la compuerta lo señala aunque el estado esté al día.
ESTADO_CONTRADICTORIO = ESTADO_VALIDO.replace("- [x] Preparar", "- [>] Preparar")
# Las autorizaciones del titular que copia Antimxl: el visor ignora la sección y sigue leyendo los pasos.
ESTADO_AUTORIZADO = ESTADO_VALIDO.replace(
    "# Steps", "# Authorized\n- push a la rama mejora/x de mi-repo\n  - sin --force\n\n# Steps"
)


class Caso(NamedTuple):
    nombre: str
    transcript: list
    esperado: str  # "pasa" o "bloquea"
    fragmento: str = ""  # lo que debe decir el motivo del bloqueo
    estado: Optional[str] = ESTADO_VALIDO  # None: la sesión no tiene archivo de estado
    stop_hook_active: bool = False
    solo_windows: bool = False


_ids = itertools.count(1)


def escrito(texto: str = "haz el cambio, por favor") -> list:
    """Un prompt que escribió el titular: la compuerta solo mira lo que vino después del último."""
    return [{"type": "user", "message": {"role": "user", "content": texto}}]


def herramienta(nombre: str, entrada: dict, error: bool = False) -> list:
    """Una llamada a una herramienta y su resultado, como los guarda Claude Code en el transcript."""
    ident = f"toolu_prueba_{next(_ids):03d}"
    resultado = (
        "<tool_use_error>File has not been read yet. Read it first before writing to it.</tool_use_error>"
        if error
        else "ok"
    )
    return [
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": ident, "name": nombre, "input": entrada}],
            },
        },
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": ident, "content": resultado, "is_error": error}
                ],
            },
        },
    ]


def casos(estado: str, casa: Path) -> list:
    def bash(orden: str = "git status") -> list:
        return herramienta("Bash", {"command": orden})

    def escribir(ruta: str = estado, error: bool = False) -> list:
        return herramienta("Write", {"file_path": ruta, "content": ESTADO_VALIDO}, error)

    def leer() -> list:
        return herramienta("Read", {"file_path": estado})

    plan = herramienta("mcp__ccd_turn__update_plan", {"advance": True})
    buscar = herramienta("ToolSearch", {"query": "select:PushNotification"})
    contabilidad = (
        herramienta("mcp__ccd_session__mark_chapter", {"title": "Pruebas"})
        + herramienta("PushNotification", {"message": "Listo"})
        + herramienta("TaskStop", {"task_id": "t-1"})
        + herramienta("TodoWrite", {"todos": []})
        + herramienta("TaskCreate", {"subject": "x"})
        + herramienta("TaskUpdate", {"taskId": "1", "status": "completed"})
        + herramienta("TaskList", {})
        + herramienta("TaskGet", {"taskId": "1"})
    )
    hermana = str(casa / ".claude" / "status-old" / f"{SESION}.md")
    return [
        Caso("solo lecturas y contabilidad", escrito() + leer() + herramienta("Grep", {"pattern": "x"}) + buscar + plan, "pasa"),
        Caso("trabajo y luego Write del estado", escrito() + bash() + escribir(), "pasa"),
        Caso(
            "trabajo y luego Edit del estado",
            escrito() + bash() + herramienta("Edit", {"file_path": estado, "old_string": "[ ]", "new_string": "[x]"}),
            "pasa",
        ),
        Caso("trabajo y luego MultiEdit del estado", escrito() + bash() + herramienta("MultiEdit", {"file_path": estado, "edits": []}), "pasa"),
        Caso("Write del estado y luego Read del estado", escrito() + bash() + escribir() + leer(), "pasa"),
        Caso("Write del estado y luego update_plan", escrito() + bash() + escribir() + plan, "pasa"),
        Caso("Write del estado y luego ToolSearch", escrito() + bash() + escribir() + buscar, "pasa"),
        Caso("Write del estado y luego el resto de la contabilidad", escrito() + bash() + escribir() + contabilidad, "pasa"),
        Caso(
            "Write del estado y luego mcp__antimxl__fase",
            escrito() + bash() + escribir() + herramienta("mcp__antimxl__fase", {"resumen": "x", "siguiente": "y"}),
            "pasa",
        ),
        Caso("Write del estado y luego más trabajo", escrito() + bash() + escribir() + bash("git commit -m x"), "bloquea", ATRASADO),
        Caso("trabajo y solo un Read del estado", escrito() + bash() + leer(), "bloquea", ATRASADO),
        Caso("trabajo y un Write del estado que falló", escrito() + bash() + escribir(error=True), "bloquea", ATRASADO),
        Caso("Write que falló, Read y Write del estado", escrito() + bash() + escribir(error=True) + leer() + escribir(), "pasa"),
        Caso("trabajo y un Write en ~/.claude/status-old", escrito() + bash() + escribir(hermana), "bloquea", ATRASADO),
        Caso(
            "Write del estado escrito con / y en mayúsculas",
            escrito() + bash() + escribir(estado.replace("\\", "/").upper()),
            "pasa",
            solo_windows=True,
        ),
        Caso("trabajo y luego status-pane-inbox-wait", escrito() + bash() + bash(f"~/.claude/bin/status-pane-inbox-wait {SESION}"), "pasa"),
        Caso("stop_hook_active", escrito() + bash(), "pasa", stop_hook_active=True),
        Caso("sesión sin archivo de estado", escrito() + bash(), "pasa", estado=None),
        Caso("trabajo solo en un turno anterior", escrito() + bash() + escrito("ahora solo mira") + leer(), "pasa"),
        Caso("estado contradictorio", escrito() + bash() + escribir(), "bloquea", CONTRADICTORIO, estado=ESTADO_CONTRADICTORIO),
        Caso("estado con # Authorized", escrito() + bash() + escribir(), "pasa", estado=ESTADO_AUTORIZADO),
        Caso(
            "estado con # Authorized y contradictorio",
            escrito() + bash() + escribir(),
            "bloquea",
            CONTRADICTORIO,
            estado=ESTADO_AUTORIZADO.replace("- [x] Preparar", "- [>] Preparar"),
        ),
    ]


def git(*args: str) -> None:
    r = subprocess.run(["git", *args], env=GIT_ENV, capture_output=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} falló:\n{r.stderr.strip()}")


def repo_por_omision() -> str:
    instalado = Path(os.environ.get("STATUS_PANE_DIR") or Path.home() / ".local" / "share" / "status-pane")
    return str(instalado) if (instalado / ".git").is_dir() else UPSTREAM


def correr(compuerta: Path, casa: Path, transcript: Path, stop_hook_active: bool) -> tuple:
    """Corre la compuerta como hook Stop: ("pasa", ""), ("bloquea", motivo) o ("error", detalle)."""
    entrada = {
        "session_id": SESION,
        "transcript_path": str(transcript),
        "stop_hook_active": stop_hook_active,
        "hook_event_name": "Stop",
    }
    entorno = dict(os.environ, HOME=str(casa), USERPROFILE=str(casa))
    # -I deja fuera PYTHONUTF8 y compañía: la compuerta debe leer y escribir UTF-8 por su cuenta.
    r = subprocess.run(
        [sys.executable, "-I", str(compuerta)],
        input=json.dumps(entrada, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env=entorno,
        timeout=60,
    )
    salida = r.stdout.decode("utf-8", "replace").strip()
    if r.returncode != 0:
        return "error", r.stderr.decode("utf-8", "replace").strip() or salida
    if not salida:
        return "pasa", ""
    try:
        datos = json.loads(salida)
    except json.JSONDecodeError:
        return "error", salida
    return ("bloquea", datos.get("reason", "")) if datos.get("decision") == "block" else ("error", salida)


def borrar(carpeta: Path) -> None:
    """Git deja sus objetos de solo lectura, y en Windows rmtree no borra esos archivos."""
    for raiz, _, archivos in os.walk(carpeta):
        for nombre in archivos:
            try:
                os.chmod(os.path.join(raiz, nombre), stat.S_IREAD | stat.S_IWRITE)
            except OSError:
                pass
    shutil.rmtree(carpeta, ignore_errors=True)


def probar(clon: Path, carpeta: Path) -> int:
    """Corre los casos; devuelve cuántos no dieron lo esperado."""
    casa = carpeta / "casa"
    estado = casa / ".claude" / "status" / f"{SESION}.md"
    estado.parent.mkdir(parents=True)
    # Con un proceso vivo en <sesión>.waiter.pid, la compuerta de macOS y Linux no pide status-pane-inbox-wait.
    estado.with_suffix(".waiter.pid").write_text(str(os.getpid()), encoding="utf-8")
    fallas = 0
    for numero, caso in enumerate(casos(str(estado), casa), 1):
        if caso.solo_windows and not WINDOWS:
            print(f"--     {numero:2}  {caso.nombre}: solo en Windows")
            continue
        if caso.estado is None:
            estado.unlink(missing_ok=True)
        else:
            with open(estado, "w", encoding="utf-8", newline="") as f:
                f.write(caso.estado)
        transcript = carpeta / f"transcript-{numero:02d}.jsonl"
        with open(transcript, "w", encoding="utf-8", newline="") as f:
            f.writelines(json.dumps(entrada, ensure_ascii=False) + "\n" for entrada in caso.transcript)
        resultado, motivo = correr(clon / "hooks" / "status-gate.py", casa, transcript, caso.stop_hook_active)
        if resultado == caso.esperado and caso.fragmento in motivo:
            print(f"ok     {numero:2}  {caso.nombre}: {resultado}")
            continue
        fallas += 1
        esperado = caso.esperado + (f" con «{caso.fragmento}»" if caso.fragmento else "")
        print(f"FALLA  {numero:2}  {caso.nombre}: se esperaba «{esperado}» y dio «{resultado}»")
        for linea in motivo.splitlines()[:6]:
            print(f"           {linea}")
    return fallas


def main() -> int:
    for flujo in (sys.stdout, sys.stderr):
        flujo.reconfigure(encoding="utf-8", errors="replace")
    opciones = argparse.ArgumentParser(description="Prueba la compuerta de status-pane con el parche de Antimxl.")
    opciones.add_argument("--repo", default=repo_por_omision(), help="clon o URL de status-pane")
    opciones.add_argument("--parche", type=Path, default=AQUI / "windows.patch", help="el parche a probar")
    args = opciones.parse_args()

    # Un checkout con core.autocrlf=true le pone CRLF al parche, y git apply ya no lo reconoce.
    parche = args.parche.read_bytes().replace(b"\r\n", b"\n")
    base = re.search(rb"Base: \S+ ([0-9a-f]{7,40})", parche)
    if not base:
        print(f"{args.parche} no dice sobre qué commit de status-pane se aplica («Base: ...»).", file=sys.stderr)
        return 1
    carpeta = Path(tempfile.mkdtemp(prefix="probar-compuerta-"))
    try:
        clon = carpeta / "status-pane"
        git("clone", "-q", "--no-checkout", "--no-hardlinks", "-c", "core.autocrlf=false", args.repo, str(clon))
        git("-C", str(clon), "checkout", "-q", base.group(1).decode())
        (carpeta / "parche.diff").write_bytes(parche)
        git("-C", str(clon), "apply", str(carpeta / "parche.diff"))
        print(f"status-pane {base.group(1).decode()} desde {args.repo}, con {args.parche.name}\n")
        fallas = probar(clon, carpeta)
    finally:
        borrar(carpeta)
    print("\nTodos los casos dieron lo esperado." if not fallas else f"\n{fallas} casos no dieron lo esperado.")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
