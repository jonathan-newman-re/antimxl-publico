# status-pane en Windows (Antimxl)

[status-pane](https://github.com/naorlov/status-pane) (naorlov, licencia MIT) lleva el estado de cada sesión en `~/.claude/status/<sesión>.md`. Tiene tres partes:

- un visor curses;
- una compuerta Stop (`hooks/status-gate.py`), que no deja cerrar el turno si el estado quedó atrasado o se contradice;
- dos plugins: `status-pane-inbox` y `status-pane-request-view`.

Esta carpeta lo adapta a Windows 11 ARM64 y a Antimxl. El parche solo se aplica en Windows: en macOS y Linux corre upstream sin parche (ver Notas).

- `windows.patch`: el parche sobre upstream `3cf58a9`. Se aplica con `git apply windows.patch` en la raíz del clon.
- `instalar.py`: el instalador. Usa Python 3.8 o posterior y solo la biblioteca estándar.
- `probar_compuerta.py`: prueba la compuerta con el parche, sin tocar la instalación (ver Probar la compuerta).

## Qué cambia el parche y por qué

1. **No más `os.kill`: evita cerrar Claude Code** (`hooks/status-gate.py`).
   - El riesgo: en Windows, `os.kill(pid, 0)` llama a `TerminateProcess`. El plugin inbox escribe el PID de Claude Code en `<sesión>.waiter.pid`, así que sin el parche la compuerta cerraría Claude Code al final de cada turno.
   - La solución: en Windows la compuerta solo pregunta si el proceso vive. Usa `OpenProcess` y luego `GetExitCodeProcess` (compara con `STILL_ACTIVE`, 259) por ctypes, y nunca llama a `os.kill`.
   - Tampoco le pide a Claude correr `status-pane-inbox-wait`. Es un script sh cuyo `$$` es un PID de MSYS, no de Windows. Los pedidos los entrega el plugin inbox.
2. **Visor sin curses** (`bin/status-pane`).
   - `curses` y `termios` pasan a ser opcionales. Así la compuerta puede cargar el visor como módulo para usar `parse()` y `contradictions()`.
   - Sin curses, el visor sale con un mensaje en español e inglés en lugar de un traceback.
3. **UTF-8 explícito** en la compuerta, para no depender de cp1252 ni de `-X utf8`. Cubre:
   - el transcript;
   - el archivo de estado;
   - la bandeja;
   - stdin y stdout.
4. **Rutas comparadas sin distinguir mayúsculas ni separador** (`is_status_upkeep`).
   - Usa `normcase(normpath)` en los dos lados, así `C:/Users/...` y `c:\users\...` cuentan igual.
   - La carpeta del estado se compara con separador final, así `~/.claude/status-old` no pasa por ella.
5. **El cierre de fase de Antimxl no cuenta como trabajo** (`TURN_CLOSING_TOOLS` en `hooks/status-gate.py`). `mcp__antimxl__fase` cierra el turno justo después de que Claude puso el estado al día. Sin la excepción, la compuerta la contaría como trabajo posterior al estado y pediría una vuelta extra en cada cierre de fase, antes de que Antimxl pueda compactar.
6. **La contabilidad tampoco cuenta como trabajo** (`BOOKKEEPING_TOOLS`).
   - Son `ToolSearch`, `PushNotification`, `TaskStop`, `TodoWrite`, `TaskCreate`, `TaskUpdate`, `TaskList`, `TaskGet`, `mcp__ccd_turn__update_plan` y `mcp__ccd_session__mark_chapter`. No dejan nada pendiente en el estado.
   - Upstream solo exime las lecturas (`Read`, `Grep`, `Glob`). Por eso pedía reescribir el estado después de, por ejemplo, avanzar la lista de tareas de la app.
   - Cualquier otra herramienta, incluidas las demás de MCP, sigue contando como trabajo.
7. **Solo una escritura pone el estado al día** (`is_status_upkeep` y `failed_tool_uses`).
   - Cuenta un `Write`, `Edit` o `MultiEdit` del archivo de estado.
   - Upstream aceptaba cualquier herramienta con una ruta bajo `~/.claude/status`, incluido un `Read`. Así, leer el estado bastaba para cerrar un turno con el estado atrasado.
   - Una escritura cuyo resultado fue un error no cuenta, por ejemplo «File has not been read yet». El estado sigue atrasado.
   - `status-pane-inbox-wait` cuenta igual que en upstream.
8. **`plugin/hooks/register.tsx`**:
   - corta `transcriptPath` con `/[\\/]/`;
   - la expresión de `STATUS_FILE` acepta `/` y `\`.

   Nada más cambia en los mods.

## Lo que no corre en Windows

- **El visor curses.** No hay `windows-curses` para Windows ARM64 (ni `termios`). Lo reemplaza el panel de Antimxl en el escritorio. La compuerta sí funciona.
- **`status-pane-inbox-wait`.** El plugin inbox hace su trabajo.

## Uso

```
python instalar.py --claude "C:\ruta\a\claude.exe"
```

Si `claude` está en el PATH, `--claude` sobra. Prueba primero con `--dry-run`. El instalador hace tres pasos.

1. **Clona o adelanta el repositorio** en `~/.local/share/status-pane`, o en `STATUS_PANE_DIR`. Solo avanza por fast-forward.
   - En Windows clona sin checkout y con LF, restaura los archivos de upstream (`git checkout -- .`) y aplica `windows.patch`.
   - Si el parche no aplica sobre un upstream nuevo, el clon se queda en el commit anterior con el parche y el instalador termina con error. Al clonar desde cero, ese commit es `3cf58a9`.
   - En macOS y Linux, si la versión de upstream ya no trae `bin/status-pane` o `hooks/status-gate.py` (se reescribió en Go como pitwall), el clon se queda en la versión que tenía. Al clonar desde cero, o si ya había avanzado hasta pitwall, pasa a `3cf58a9`.
   - Si `windows.patch` cambió (una versión nueva de Antimxl), guarda lo que había en un respaldo y aplica el parche nuevo.
   - Nunca deja el clon sin parche en Windows.
2. **Registra la compuerta** en `hooks.Stop` de `~/.claude/settings.json`.
   - En Windows el comando es `python -X utf8 "C:/Users/<usuario>/.local/share/status-pane/hooks/status-gate.py"`.
   - En macOS y Linux es `~/.claude/hooks/status-gate.py`, más los enlaces de upstream en `~/.claude/hooks` y `~/.claude/bin`.
   - Quita las entradas viejas de `status-gate.py` y conserva todo lo demás. Escribe con `indent=2` en UTF-8 y crea `~/.claude/status`.
3. **Instala los plugins.**
   - Corre `claude plugin marketplace add <clon>` y luego `claude plugin install` (o `update`) de `status-pane-inbox@status-pane` y `status-pane-request-view@status-pane`.
   - Al final comprueba que la copia que usa Claude Code coincida con el clon.

Nunca toca `~/.claude/CLAUDE.md`, porque Antimxl inyecta las instrucciones del estado. Se puede repetir: lo que ya está hecho no se rehace. Termina con código 1 si hubo errores. Al final, reinicia Claude Code.

| Opción | Efecto |
|---|---|
| `--solo-parche` | solo el clon (y en Windows el parche) |
| `--sin-hook` | no toca `settings.json` |
| `--sin-plugins` | no instala ni actualiza los plugins |
| `--claude RUTA` | el ejecutable de Claude Code |
| `--dry-run` | muestra lo que haría, sin cambiar nada |

## Respaldos

- `~/.claude/settings.json.status-pane.bak`: copia de `settings.json` antes de cada cambio.
- `<clon>/.git/instalar-respaldo-<fecha>.diff`: cambios del clon que no eran este `windows.patch` (una versión anterior del parche o cambios locales), guardados antes de descartarlos.

## Probar la compuerta

```
python probar_compuerta.py
```

- Clona status-pane en una carpeta temporal y aplica `windows.patch`. Copia sin enlaces duros, así que el original no cambia.
- Corre la compuerta con 20 transcripciones sintéticas, bajo una carpeta personal falsa (`HOME` y `USERPROFILE`). No toca la instalación ni `~/.claude`.
- Cubre:
  - lo que cuenta como trabajo y lo que pone el estado al día;
  - el estado contradictorio;
  - `stop_hook_active`;
  - una sesión sin archivo de estado.
- Termina con código 1 si algún caso no da lo esperado.

| Opción | Efecto |
|---|---|
| `--repo RUTA_O_URL` | de dónde clonar; por omisión el clon instalado si existe, si no GitHub |
| `--parche ARCHIVO` | otro parche, por ejemplo uno anterior, para ver qué casos cambian |

Con el parche de Antimxl 0.2 fallan 7 casos: los de la contabilidad, el `Read` del estado, la escritura fallida y `~/.claude/status-old`.

## Notas

- **En macOS y Linux no se aplica el parche.**
  - La compuerta de upstream no conoce `mcp__antimxl__fase` ni la contabilidad (puntos 5 y 6). Después de ellas pide una vuelta extra para reescribir el estado. Es una sola, porque después de un bloqueo deja cerrar el turno, y Antimxl compacta al terminar esa vuelta.
  - También acepta un `Read` del estado como si lo hubiera puesto al día.
- **HOME y USERPROFILE deben ser la misma carpeta.** El plugin busca el estado bajo `HOME` y la compuerta bajo `USERPROFILE`. El instalador avisa si difieren.
- **El `python` del PATH de Claude Code debe ser Python 3.8 o posterior.** No sirve el alias de la Microsoft Store en WindowsApps.
- **Los commits de upstream posteriores a `3cf58a9` no están revisados.** El instalador avisa; revísalos con `git -C <clon> log -p 3cf58a9..HEAD`.
- **Claude Code puede quedarse con una copia vieja del plugin.** No renueva su copia si la versión no cambió. Si el instalador avisa de eso, corre `claude plugin uninstall --keep-data <plugin>@status-pane` y luego `claude plugin install <plugin>@status-pane`.
