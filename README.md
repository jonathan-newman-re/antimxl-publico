# Antimxl

Modo autónomo para Claude Code. Con Antimxl encendido, una sesión lleva el objetivo hasta el final sin detenerse entre fases, compacta su contexto al cerrar cada fase y antes de cada pregunta cuando ya pesa, muestra un panel con el plan en vivo y sólo se detiene cuando el trabajo está listo para publicarse sin una autorización que lo cubra, cuando el objetivo está cumplido o cuando algo sólo lo puede hacer o decidir su titular.

## Qué hace

- **Reglas de autonomía** en el prompt de sistema mientras está encendido: no pide «¿sigo?», decide lo que tiene una opción razonable por defecto, apunta cada duda real en cuanto aparece y sigue con lo demás, y al parar repite numeradas las preguntas abiertas para contestar «1 y 3 sí». Verifica antes de dar algo por hecho. Si el modo automático frena una acción, no busca otro camino: la apunta para el titular.
- **Compactación por fases.** La herramienta `mcp__antimxl__fase` cierra la fase: si la conversación ya pasa de 250 000 tokens (`minimoTokensConversacion`), Antimxl termina el turno, compacta la conversación conservando lo importante y manda seguir con la siguiente fase; si todavía es ligera, la sesión sigue en el mismo turno. Si el motor todavía no acepta la compactación, la reintenta cada pocos segundos; si en unos dos minutos no lo logra, manda seguir sin compactar. Antes de una pregunta compacta igual, con el mismo mínimo, y conserva la pregunta. Respaldo: el mod compacta al terminar un turno si el contexto pasa de 335 000 tokens (`umbralTokens`), y `antimxl instalar` pone `CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000` sin porcentaje: así el motor compacta solo a unos 367 000 tokens dentro de un turno largo y reusa el resumen que precalcula desde unos 304 000, en un segundo en vez de detener el turno dos o tres minutos. Con un porcentaje (`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`) el motor compacta antes y casi siempre en el momento, con el turno detenido. La compactación en cola se guarda en el estado del plugin: sobrevive a que el mod se recargue o la sesión se reanude; si lleva más de 15 minutos en cola, se descarta.
- **App de escritorio.** La app de escritorio corre sobre el SDK (`session.start` llega con `isInteractive: false`) y ahí `$.session.compact` no existe: Antimxl manda `/compact <instrucciones>` con `$.command.run`, lo confirma con el evento `session.compact` (o con la caída de tokens) y manda seguir; si no se confirma en 5 minutos, manda seguir sin compactar y el umbral del motor queda de respaldo. La ficha de la sesión dice qué ruta usó (`ruta_compactacion`).
- **Panel, banda y avisos.** Un panel en la app de escritorio con el objetivo, las preguntas que esperan al titular (numeradas), los pasos, el uso de contexto y las compactaciones; una banda sobre el prompt con el estado y los botones Panel, Apagar/Encender, Nube y Terminar; un aviso cada vez que aparece una pregunta nueva.
- **Continuar en la nube.** El botón **Nube** (en la banda y en el panel) pasa la sesión a una sesión de Claude Code en la nube, para que siga aunque apagues la computadora. En la app de escritorio le pide a la sesión, con tu clic como respaldo, que deje el estado al día, haga commit en una rama de trabajo y use «Continuar en la nube» de la app con un resumen de lo que falta, las preguntas abiertas y tus autorizaciones; en la terminal abre `/teleport` («Continue this session in the cloud»). `/antimxl nube [nota]` deja ese pedido en la caja del prompt. Hace falta el repo en GitHub y un entorno de nube en Claude Code.
- **Terminar la sesión.** El botón **Terminar** (en la banda y en el panel) la da por terminada aunque queden preguntas abiertas: la sesión no empieza nada más, pasa a su sección de la barra lateral de la app, sin fijar, apunta lo que quedó abierto y cierra con un resumen corto. Si hay un turno en curso, el pedido entra en ese turno. No hace commit, push, envíos ni borrados.
- **Estado en vivo con [status-pane](https://github.com/naorlov/status-pane)**: la sesión mantiene `~/.claude/status/<sesión>.md`; el hook `status-gate` no deja terminar un turno con el plan atrasado. En Windows se instala con un parche (ver `status-pane/README.md`).
- **Mandato y autorizaciones.** `/antimxl mandato [objetivo]` llena la caja del prompt con una plantilla para autorizar de una vez, al empezar, lo que la sesión puede hacer y hasta dónde. La sesión copia esas autorizaciones textuales bajo `# Authorized` del estado, el panel las muestra y la compactación las conserva. Sólo cuentan las que el titular escribe en la sesión.
- **Interruptor** compartido por todas las sesiones: `/antimxl encender|apagar` y el comando `antimxl`.
- **Accesos**: usa las sesiones ya abiertas del navegador y las CLIs y un registro local de plataformas (`~/.antimxl/plataformas.json`, que se consulta con `antimxl plataformas <texto>`). Al empezar una tarea, `antimxl preflight "<tarea>"` verifica de una vez las sesiones que va a pedir (sólo con órdenes de lectura, sin mostrar su salida) y junta lo que caducó en una sola petición al titular.
- **Formularios con la ficha de Cerrajero.** `antimxl ficha <entidad> --tipo <contacto|alta|fiscal|kyc>` compara la ficha con lo que pide ese tipo de formulario y dice qué hay, qué falta, qué llaves y qué documentos, sin mostrar ningún valor; `--preguntas` lo convierte en un cuestionario para el titular, con la orden que guarda cada respuesta. Así la sesión pide todo lo que falta de una sola vez, antes de abrir el formulario, y no vuelve a preguntar lo que ya se guardó. `antimxl documento` lleva el índice de dónde está cada archivo (acta, constancia fiscal, comprobante de domicilio…).
- **Equipos de confianza.** `antimxl confiar` guarda una autorización permanente del titular para que la sesión haga cambios locales en ese equipo sin preguntar (abajo).
- **Copiloto.** `/antimxl copiloto encender` guarda tu autorización para que el agente `antimxl:copiloto` estudie y responda por ti las preguntas de la sesión: sólo te llegan las de publicar, comprar o contratar, lo que no se puede deshacer y lo que exige tu mano (abajo).
- **Menos contexto.** El bloque de reglas tiene un tope de tamaño que vigila una prueba; la skill es un núcleo corto con referencias que se leen sólo cuando tocan; el estado se actualiza editando las líneas que cambian; y `mcp__antimxl__fase` dice cuánto falta para compactar, para no gastar una llamada en cada fase corta.

Cerrajero (bóveda local de datos y llaves) es una integración opcional: sin ella Antimxl funciona igual, y los datos secretos los escribe el titular.

## Lo que Antimxl nunca hace por su cuenta

Compras, pagos o cualquier gasto; escribir contraseñas, tarjetas, cuentas bancarias o identificaciones (las pega el titular desde su bóveda); resolver CAPTCHA o 2FA; aceptar términos o consentimientos OAuth nuevos; aprobar avisos de permisos de Claude Code o cambiar su modo de permisos. Enviar mensajes, publicar, crear cuentas o enviar formularios sólo cuando la petición de la sesión lo nombra. Push, PR y deploys siguen la política de publicación.

## Política de publicación

| Nivel | Qué | Quién lo autoriza |
| --- | --- | --- |
| 0 | Commits locales en una rama de trabajo | Nadie: Antimxl los hace sin preguntar |
| 1 | Push a ramas de trabajo (nunca a main), PR en borrador, deploy de preview o staging | La petición de la sesión, o tu política en `~/.claude/CLAUDE.md` |
| 2 | Merge a main, deploy a producción, repo público, lanzamientos | Tu OK en cada sesión |
| 3 | Gastos, secretos, 2FA, OAuth, términos | Siempre tú |

Sin política, todo push, PR o deploy es punto de parada. Para autorizar el nivel 1 de forma permanente, pega esto en tu CLAUDE.md personal (`~/.claude/CLAUDE.md`, no el de un repo) con tus repos y proyectos:

```markdown
# Antimxl: política de publicación
- Nivel 1 autorizado: push a ramas de trabajo (nunca a main) y PR en borrador en <dueño>/<repo>; deploy de preview o staging en <proyecto>.
```

Antimxl nunca escribe ni amplía esa política, y con ella nunca usa `--force`.

## Equipos de confianza

Para que la sesión no se detenga a preguntar por cada cambio local en un equipo tuyo:

```
antimxl confiar                         este equipo
antimxl confiar <nombre> --ssh <host>   otro equipo tuyo, por un alias de ~/.ssh/config o usuario@host
antimxl desconfiar [nombre]
antimxl dispositivos
```

La lista vive en `~/.antimxl/config.json` (`dispositivosDeConfianza`) y el mod la pone en el bloque de reglas sólo cuando la sesión corre en ese equipo o lo alcanza por SSH.

| Cubre, sin preguntar | No cubre |
| --- | --- |
| Crear, editar, mover y renombrar archivos del equipo | Borrado definitivo fuera del proyecto: se mueve a la papelera o a un respaldo |
| Instalar o actualizar herramientas gratuitas en tu usuario | Gastos, licencias de pago, secretos |
| Configurar CLIs y herramientas de desarrollo | Elevar privilegios, ajustes de seguridad del sistema, y el modo de permisos, los hooks y los ajustes de seguridad de Claude Code |
| Arrancar y parar procesos locales | Todo lo que sale del equipo: publicar, enviar, push |

Es una instrucción para la sesión, no un cambio en Claude Code: el modo de permisos sigue igual y los avisos de permisos los sigues aprobando tú. La sesión nunca añade un equipo por su cuenta.

## Copiloto

Para que la sesión sólo se detenga por lo que de verdad te toca a ti:

```
/antimxl copiloto encender      o en la terminal: antimxl copiloto encender
/antimxl copiloto apagar
/antimxl copiloto               ¿está encendido?
```

Encenderlo es tu autorización permanente (se guarda en `~/.antimxl/copiloto.json`, con fecha) para que el agente `antimxl:copiloto` estudie y responda por ti las preguntas que la sesión iba a dejarte y que no te están reservadas. Lee los archivos de los que depende cada una y, si hace falta, busca en la web. Antes de parar, la sesión le pasa las preguntas de `# Waiting on you`; lo que él resuelve se aplica como decisión de la sesión (queda en `# Steps` como `Copiloto: …`) y la sesión sigue. Si la sesión se olvida de consultarlo, una compuerta del mod (un hook `Stop`) no la deja parar hasta hacerlo, una vez por pregunta nueva. La banda dice «copiloto» mientras está encendido.

| Responde, con o sin opción recomendada | Te espera a ti |
| --- | --- |
| Lo que cabe en lo que pediste, se puede deshacer y no sale del equipo: enfoque, diseño, textos, nombres, prioridades, supuestos, decisiones de negocio dentro de un entregable, ramas y commits locales, configuración del proyecto | Publicar: push, PR, deploy, merge, envíos, crear cuentas, formularios. Comprar o contratar: gastos, suscripciones, firmas. Lo que no se puede deshacer. Lo que exige tu mano: secretos, 2FA, OAuth, términos y los permisos de Claude Code |

Un dato que no se puede suponer (un nombre legal, una cifra real) no lo inventa: queda como hueco visible en el entregable. Hasta la 0.6.0 sólo decidía preguntas con opción recomendada; si lo encendiste entonces, desde la 0.7.0 responde más: apágalo si no lo quieres así.

El copiloto es de sólo lectura: no edita, no corre órdenes, no publica. Su respuesta no es una autorización tuya ni la amplía, y sólo tú lo enciendes (el comando no vale si lo manda un plugin o un aviso). Tampoco cambia el modo de permisos de Claude Code: si quieres omitir los avisos de permisos, elige ese modo tú en la app.

## Ficha y formularios

Con Cerrajero instalado, la ficha (datos no secretos de personas y empresas) alimenta los formularios:

```
antimxl ficha                                   todas las entidades: cuánto tiene cada una y qué falta
antimxl ficha empresa:<clave> --tipo fiscal     sólo lo que pide ese formulario
antimxl ficha --preguntas                       lo que falta, como cuestionario, con la orden que guarda cada respuesta
antimxl ficha --guardar                         escribe el cuadro en ~/.antimxl/ficha-cuadro.md
antimxl documento empresa:<clave> acta_constitutiva "<ruta o enlace>" [--por-confirmar]
antimxl documento empresa:<clave> acta_constitutiva --confirmar
```

- Sólo presencia: `antimxl ficha` nunca imprime un valor de la ficha, y de las llaves sólo mira el tipo y para quién son.
- La ficha se actualiza con `cerrajero ficha poner <entidad>.<campo> "<valor>"`, sólo con datos que tú diste o confirmaste; los secretos los guardas tú con `cerrajero guardar`.
- Qué campo pide cada tipo de formulario y cómo suele llamarse está en `skills/antimxl/referencia/formularios.md`; una prueba vigila que ese cuadro y la CLI no se separen.

## Instalación

Requisitos: Claude Code reciente (con mods), Python 3.8+ y git.

Si el repositorio es privado, su propietario te invita en GitHub y necesitas GitHub configurado en tu computadora (git con tu sesión de GitHub, por ejemplo con Git Credential Manager) para que Claude Code pueda descargarlo.

En una terminal de Claude Code:

```
/plugin install antimxl --marketplace jonathan-newman-re/antimxl-publico
```

Responde `y` para agregar el marketplace y elige el alcance de usuario. Desde una terminal normal: `claude plugin install antimxl --marketplace jonathan-newman-re/antimxl-publico`.

En la app de escritorio, donde `/plugin` no corre: botón **+** junto al cuadro del prompt → **Plugins** → **Add marketplace** con `jonathan-newman-re/antimxl-publico` → **Add plugin**.

Después, para la CLI, la compactación y status-pane:

```
git clone https://github.com/jonathan-newman-re/antimxl-publico antimxl
python antimxl/herramientas/antimxl.py instalar --origen jonathan-newman-re/antimxl-publico --titular "Tu nombre" --cuenta-google tu@correo.com
```

`--titular` es cómo te llaman las reglas («Ana encendió Antimxl…») y `--cuenta-google`, la cuenta con la que la sesión entra a los sitios con «Continuar con Google»; las dos son opcionales y se quedan en tu `~/.antimxl/config.json`, nunca en el plugin.

## Uso

```
/antimxl                 estado
/antimxl apagar          apaga Antimxl en todas las sesiones
/antimxl encender
/antimxl panel           abre el panel
/antimxl compactar       compacta en el siguiente reposo
/antimxl nube [nota]     deja en la caja del prompt el pedido para continuar en la nube (el botón Nube lo manda de un clic)
/antimxl mandato [objetivo]   llena la caja del prompt con la plantilla del mandato
/antimxl copiloto [encender|apagar]   el copiloto estudia y responde por ti las preguntas que no te están reservadas

antimxl estado | encender | apagar | copiloto [encender|apagar] | sesiones | plataformas [texto] | preflight [tarea] | config [clave valor]
antimxl ficha [entidad] [--tipo T] [--preguntas] [--guardar] | documento [entidad] [tipo] [ubicación]
antimxl confiar [nombre] [--ssh host] | desconfiar [nombre] | dispositivos
```

Configuración en `~/.antimxl/config.json`: `titular`, `cuentasGoogle`, `panelEstado`, `abrirPanel`, `banda`, `compactarEntreFases`, `compactarAntesDePreguntar`, `umbralTokens` (335 000), `minimoTokensConversacion` (250 000), `ventanaCompactacion` (400 000), `porcentajeCompactacion` (sin fijar), `dispositivosDeConfianza` (la escribe `antimxl confiar`). `antimxl instalar` cambia los valores por defecto de versiones anteriores (200 000, 20 000 y 50 %) por los de ahora y quita el porcentaje de `settings.json`; un valor que elegiste distinto se respeta.

## Correos autorizados

Esta copia es abierta: `autorizados.json` dice `"abierto": true` y Antimxl funciona con cualquier cuenta de Claude. Si mantienes tu propia copia y quieres limitarla a ciertos correos, quita `"abierto"` de ese archivo y autoriza cada correo con `antimxl autorizar persona@dominio.com` (guarda el SHA-256 del correo, no el correo). Es un control de uso, no una protección criptográfica.

## Créditos

status-pane es de Nikita Orlov, licencia MIT (ver `NOTICE`). Antimxl se distribuye con licencia MIT.
