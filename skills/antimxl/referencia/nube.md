# Continuar en la nube

El titular lo pide con el botón **Nube** (en la banda o en el panel de Antimxl), con `/antimxl nube [nota]` o con sus palabras. La sesión sigue en una sesión de Claude Code en la nube, con la conversación y un resumen; la de este equipo se archiva.

## Cómo llega

| Dónde | Qué hace |
| --- | --- |
| App de escritorio (o un anfitrión sobre el SDK) | El botón manda el pedido como prompt del titular, respaldado por su clic. Lo mueve la herramienta `mcp__ccd_session__move_to_cloud` («Continuar en la nube» de la app). |
| Terminal | El botón abre `/teleport`, donde el titular elige «Continue this session in the cloud». La nube sigue desde el último push de la rama. |
| `/antimxl nube [nota]` | Deja el pedido en la caja del prompt (en la terminal, `/teleport`) y el titular lo envía. La nota viaja en el pedido. |

## Al recibir el pedido

1. Deja el estado al día, con el paso en curso como `[~]`.
2. Si hay cambios sin commit, haz commit en una rama de trabajo; si estás en la rama principal, crea antes una. La app empuja la rama actual al moverla: el pedido del titular autoriza ese push y nada más (ni main, ni otras ramas, ni `--force`).
3. Llama a `move_to_cloud` con un `summary` (hasta 4000 caracteres) que diga:
   - el objetivo y cuándo está hecho;
   - lo hecho y cómo se verificó;
   - lo que falta, en orden, con archivos, ramas y comandos;
   - las preguntas abiertas al titular, cada una con tu opción recomendada;
   - las autorizaciones textuales de `# Authorized`, con su alcance;
   - que siga sola hasta terminar: sin «¿sigo?», las preguntas en una sola tanda, y gastos, secretos, 2FA y publicaciones fuera de lo autorizado, con el titular.
4. Después, una línea con el enlace de la sesión en la nube, y termina el turno.

## Cuando no se puede

`move_to_cloud` no mueve una sesión sin repo en GitHub o sin entorno en la nube, ni con cambios sin commit, y fuera de la app de escritorio no existe. Di en una línea por qué y cómo hacerlo a mano (en la terminal, `/teleport`; en la app, «Continuar en la nube» de la barra de título), deja el estado como estaba y sigue aquí, salvo que el titular diga otra cosa.

## En la nube

La sesión de la nube no tiene el archivo de estado, `~/.antimxl`, ni las sesiones, llaves y CLIs de este equipo, y puede correr sin Antimxl: lo que necesite para seguir sola va en el resumen o en el repo.
