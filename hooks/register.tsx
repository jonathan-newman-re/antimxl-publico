import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Cola, EstadoSesion, MarcaPaso, TareaPendiente, TipoDeTarea, UltimaCompactacion, Vista } from '../types'
import { accesoAbierto, esAutorizado, huellasValidas, type ListaDeAutorizados } from './acceso'
import { etiquetasDeConfianza } from './confianza'
import { reglas } from './reglas'

// Antimxl: modo autónomo con interruptor. Mientras está encendido añade sus reglas al prompt de
// sistema, compacta el contexto al cerrar cada fase y antes de cada pregunta, muestra su estado
// (banda sobre el prompt, línea de estado y panel), ofrece los botones «Nube» (continuar la sesión en
// la nube) y «Terminar» (darla por terminada) y deja una ficha por sesión (la lee `antimxl sesiones`).
// El interruptor es ~/.antimxl/estado.json: lo cambian /antimxl y la CLI `antimxl`.
// La compactación la hace un temporizador que nace en session.start: el motor la rechaza mientras
// corre un turno, así que la reintenta con esperas crecientes y, al cerrar una fase, luego manda seguir.
// La cola de compactación vive en $.state: sobrevive a que el mod se recargue o la sesión se reanude.
// En una sesión headless (la app de escritorio corre sobre el SDK: session.start llega con isInteractive false)
// $.session.compact no existe: Antimxl manda `/compact <instrucciones>` con $.command.run y espera el evento
// session.compact para confirmar y mandar seguir.

const PANEL = 'antimxl'
const FASE = 'mcp__antimxl__fase'
// El agente de agents/copiloto.md: estudia y responde por el titular las preguntas que no le están reservadas.
const COPILOTO = 'antimxl:copiloto'
const QUE_HACE_EL_COPILOTO =
  'Cuando la sesión vaya a dejarte preguntas, el agente antimxl:copiloto las estudia y las responde, y la sesión sigue. A ti sólo te llegan las de publicar o enviar, comprar o contratar, lo que no se puede deshacer y lo que exige tu mano: secretos, 2FA, OAuth, términos y los permisos de Claude Code.'
const FASE_FALLIDA = 'Antimxl no pudo registrar la fase; sigue con normalidad en este turno.'

type Config = {
  titular: string
  cuentasGoogle: string[]
  panelEstado: boolean
  abrirPanel: boolean
  banda: boolean
  compactarEntreFases: boolean
  compactarAntesDePreguntar: boolean
  umbralTokens: number
  minimoTokensConversacion: number
  // Los equipos donde el titular autorizó cambios sin preguntar. Los escribe `antimxl confiar`.
  dispositivosDeConfianza: unknown
}

const CONFIG_INICIAL: Config = {
  titular: 'El titular',
  cuentasGoogle: [],
  panelEstado: true,
  abrirPanel: true,
  banda: true,
  compactarEntreFases: true,
  compactarAntesDePreguntar: true,
  // Por debajo de los ~367 000 en que compacta el motor (ventana de 400 000 sin porcentaje):
  // así el respaldo actúa en reposo antes de que el motor tenga que hacerlo a mitad de un turno.
  umbralTokens: 335000,
  // Entre fases y antes de preguntar sólo compacta una conversación que ya pesa.
  minimoTokensConversacion: 250000,
  dispositivosDeConfianza: [],
}

const VISTA_INICIAL: Vista = {
  activo: false,
  autorizado: false,
  motivo: 'cargando',
  contextoPct: null,
  tokens: null,
  ventana: null,
  compactaciones: 0,
  ultimaFase: '',
  pendiente: '',
  estado: null,
  pausa: '',
}

const vista = atom({ plugin: 'antimxl', key: 'vista' } as const, VISTA_INICIAL, { shape: 'vista-1' })

type Pendiente = TareaPendiente

// La cola de compactación vive en $.state, no en una variable del módulo: el motor recarga el mod al terminar
// el turno que lo editó y las variables vuelven a empezar; $.state se queda y, con lasts: 'transcript',
// vuelve también al reanudar la sesión.
const COLA_INICIAL: Cola = { pendiente: null, promptsDelTitular: 0, arranques: 0 }
const cola = atom({ plugin: 'antimxl', key: 'cola' } as const, COLA_INICIAL, { shape: 'cola-1' })
// Una compactación que lleva en cola más que esto (una sesión reanudada horas después) se descarta.
const VIGENCIA_MS = 15 * 60 * 1000
const TIPOS: readonly TipoDeTarea[] = ['fase', 'pregunta', 'umbral', 'manual']
const MAX_INSTRUCCIONES = 8000
type Intento = 'nada' | 'hecha' | 'fallida' | 'enviada'

// El motor rechaza compactar mientras corre un turno: tras cada rechazo espera esto antes de reintentar,
// y al agotar la lista deja la compactación (el umbral del motor sigue de respaldo).
const ESPERAS = [1500, 4000, 10000, 30000, 60000]
// En una sesión headless $.session.compact lanza un error que lo dice; desde ahí se compacta con /compact.
// La señal documentada es isInteractive: false en session.start (un `-p` o el SDK); el texto del error es el respaldo.
const HEADLESS = /headless/i
// Un /compact mandado por comando que no se confirma en este tiempo se da por perdido y se manda seguir.
const CONFIRMACION_MS = 5 * 60 * 1000
// Orígenes de prompt que son el titular o su app; los avisos isMeta no cuentan.
const DEL_TITULAR = new Set(['composer', 'bridge', 'sdk', 'channel', 'slack-ping', 'auto-continuation', 'unclassified'])

let casa = ''
let sesion = ''
let config: Config = CONFIG_INICIAL
let equiposDeConfianza: string[] = []
let autorizado = false
let motivo = 'cargando'
let pendiente: Pendiente | null = null
let compactando = false
let turnoEnCurso = false
let estadoSesion = ''
let ultimoFallo = ''
let promptsDelTitular = 0
let intentos = 0
let proximoIntento = 0
let ultimoTextoDeEstado = ''
let ultimaFichaDeSesion = ''
// Las preguntas de Waiting on you que el titular ya vio avisadas; null hasta la primera lectura tras cargar.
let preguntasVistas: string[] | null = null
let refrescos = 0
let ultimoRefresco = 0
let arranques = 0
let moduloCargado = ''
let sinCompactDirecto = false
// false en un `-p` o en el SDK (la app de escritorio): ahí no hay prompt propio ni $.session.compact.
let interactiva = true
let ultimaCompactacion: UltimaCompactacion | null = null
let comandoRechazado = 0
let estadoComando = ''
let inicioDeTurno = 0
let tokensAlEnviar = 0
// El pedido de un clic («Nube» o «Terminar») en curso: otro clic antes de que termine su turno no manda otro.
type PedidoDeClic = 'continuar en la nube' | 'terminar la sesión'
let pedidoEnCurso: PedidoDeClic | '' = ''
// Las preguntas de Waiting on you que el copiloto ya revisó o que la compuerta ya le mandó revisar.
// shortcut: vive en el módulo, así que tras recargar el mod la compuerta las manda revisar una vez más; si molesta, pasarla a $.state.
const revisadas = new Set<string>()

const CONSERVAR =
  'Conserva: el objetivo de la sesión y lo que pidió el titular; las autorizaciones explícitas del titular, textuales (qué acción, sobre qué y hasta dónde), como están en su petición o en `# Authorized` del archivo de estado; decisiones tomadas y por qué; archivos, rutas, ramas, comandos y URLs importantes; lo verificado y cómo; lo pendiente y el siguiente paso; preguntas abiertas al titular. Descarta salidas largas de herramientas y lecturas ya resumidas.'

async function leerJson<T>($: EngineInterface, ruta: string): Promise<T | undefined> {
  try {
    return JSON.parse(await $.fs.read(ruta)) as T
  } catch {
    return undefined
  }
}

async function escribirJson($: EngineInterface, ruta: string, valor: unknown): Promise<void> {
  try {
    await $.fs.write(ruta, JSON.stringify(valor, null, 2) + '\n')
  } catch {
    // La carpeta ~/.antimxl la crea `antimxl instalar`; sin ella Antimxl funciona igual, sin ficha.
  }
}

async function encendido($: EngineInterface): Promise<boolean> {
  const estado = await leerJson<{ activo?: boolean }>($, `${casa}/.antimxl/estado.json`)
  return estado?.activo !== false
}

async function estaActivo($: EngineInterface): Promise<boolean> {
  return autorizado && casa !== '' && (await encendido($))
}

// Desde qué día está encendido el copiloto (AAAA-MM-DD), o '' si está apagado. Lo escriben `/antimxl copiloto` y
// `antimxl copiloto`; se lee en cada uso, como el interruptor. La fecha viaja en el prompt de sistema: sólo pasa con su forma.
async function copilotoDesde($: EngineInterface): Promise<string> {
  const c = await leerJson<{ activo?: unknown; cambiado?: unknown }>($, `${casa}/.antimxl/copiloto.json`)
  return c?.activo === true ? (/^\d{4}-\d{2}-\d{2}/.exec(String(c.cambiado ?? ''))?.[0] ?? '') : ''
}

async function cambiar($: EngineInterface, activo: boolean): Promise<void> {
  const ahora = new Date(await $.clock.now()).toISOString()
  await escribirJson($, `${casa}/.antimxl/estado.json`, { activo, cambiado: ahora, por: 'sesion' })
  await refrescar($)
}

async function correoDeSesion($: EngineInterface): Promise<string | undefined> {
  const forzado = await $.env.get('ANTIMXL_CORREO')
  if (forzado) return forzado
  const carpeta = await $.env.get('CLAUDE_CONFIG_DIR')
  const cuenta = await leerJson<{ oauthAccount?: { emailAddress?: string } }>($, `${carpeta || casa}/.claude.json`)
  return cuenta?.oauthAccount?.emailAddress
}

// Una pieza opcional que falla (registrar, abrir el panel) no impide que Antimxl arranque.
async function intentar(trabajo: () => Promise<unknown> | unknown): Promise<void> {
  try {
    await trabajo()
  } catch {
    // Sigue sin esa pieza.
  }
}

const PASO = /^(\s*)- \[([x>~ ])\] (.*)$/
// Así guarda el parser una opción (línea indentada) de una pregunta de Waiting on you.
const OPCION = '   · '

// Las preguntas al titular: las líneas de primer nivel de Waiting on you; las indentadas son sus opciones.
function preguntas(estado: EstadoSesion | null | undefined): string[] {
  return estado?.esperando.filter(linea => !linea.startsWith(OPCION)) ?? []
}

function parsearEstado(texto: string): EstadoSesion {
  const autorizaciones: string[] = []
  const estado: EstadoSesion = { meta: '', esperando: [], pasos: [], autorizaciones }
  let seccion = ''
  for (const linea of texto.split(/\r?\n/)) {
    const encabezado = /^#\s+(.*)$/.exec(linea)
    if (encabezado) {
      seccion = (encabezado[1] ?? '').trim().toLowerCase()
      continue
    }
    if (!linea.trim()) continue
    if (seccion === 'goal') {
      if (!estado.meta) estado.meta = linea.trim()
    } else if (seccion === 'waiting on you') {
      const item = /^(\s*)- (.*)$/.exec(linea)
      if (item) estado.esperando.push(`${(item[1] ?? '').length > 0 ? OPCION : ''}${item[2] ?? ''}`)
    } else if (seccion === 'steps') {
      const paso = PASO.exec(linea)
      if (paso) estado.pasos.push({ nivel: Math.floor((paso[1] ?? '').length / 2), marca: (paso[2] ?? ' ') as MarcaPaso, texto: paso[3] ?? '' })
    } else if (seccion === 'authorized') {
      // Las autorizaciones textuales del titular; una línea indentada precisa el alcance de la de arriba.
      const item = /^(\s*)- (.*)$/.exec(linea)
      if (item) autorizaciones.push(`${(item[1] ?? '').length > 0 ? OPCION : ''}${item[2] ?? ''}`)
    }
  }
  return estado
}

// El archivo de estado de status-pane de esta sesión, ya leído; null sin panel o sin archivo.
async function leerEstado($: EngineInterface): Promise<EstadoSesion | null> {
  if (!config.panelEstado || !sesion) return null
  try {
    return parsearEstado(await $.fs.read(`${casa}/.claude/status/${sesion}.md`))
  } catch {
    return null
  }
}

// Tokens de la conversación (sin prompt de sistema ni herramientas) cuando el motor da el desglose.
async function tokensDeConversacion($: EngineInterface): Promise<number> {
  try {
    const uso = await $.session.usage({ breakdown: 'summary' })
    const mensajes = uso.context.breakdown?.categories.find(categoria => categoria.id === 'messages')
    if (mensajes && typeof mensajes.tokens === 'number') return mensajes.tokens
    return uso.context.tokens ?? 0
  } catch {
    return 0
  }
}

const miles = (n: number) => String(Math.round(n)).replace(/\B(?=(\d{3})+$)/g, ' ')

async function vale($: EngineInterface): Promise<boolean> {
  return (await tokensDeConversacion($)) >= config.minimoTokensConversacion
}

async function refrescar($: EngineInterface): Promise<void> {
  const numero = ++refrescos
  const activo = await estaActivo($)
  let contextoPct: number | null = null
  let tokens: number | null = null
  let ventana: number | null = null
  try {
    const uso = await $.session.usage()
    contextoPct = uso.context.percent ?? null
    tokens = uso.context.tokens ?? null
    ventana = uso.context.window
  } catch {
    // Antes de la primera respuesta no hay cifras.
  }
  const estado = await leerEstado($)
  const copiloto = activo && (await copilotoDesde($)) !== ''
  const anterior = await read($, vista)
  avisarPreguntasNuevas($, numero, estado, anterior.estado, activo)
  // Apagado conduce el titular: un «seguir» en pausa deja de aplicar.
  await update($, vista, v => ({ ...v, activo, autorizado, motivo, contextoPct, tokens, ventana, estado, copiloto, pendiente: pendiente?.tipo ?? '', pausa: activo ? (v.pausa ?? '') : '' }))
  const texto = autorizado ? (activo ? '● Antimxl' : '○ Antimxl apagado') : ''
  if (texto !== ultimoTextoDeEstado) {
    ultimoTextoDeEstado = texto
    $.ui.status(texto || undefined)
  }
  if (anterior.activo !== activo && autorizado) $.ui.toast(activo ? 'Antimxl encendido' : 'Antimxl apagado')
  await fichaDeSesion($, activo, contextoPct, estado)
}

// Un toast por cada pregunta nueva en Waiting on you, para que el titular la vea aunque no mire el panel.
// Sólo cuenta la lectura más reciente, por si dos refrescos se cruzan; tras recargar el mod compara con
// la vista guardada, así que no repite las que ya estaban.
function avisarPreguntasNuevas($: EngineInterface, numero: number, estado: EstadoSesion | null, previo: EstadoSesion | null | undefined, activo: boolean): void {
  if (!estado || numero <= ultimoRefresco) return
  ultimoRefresco = numero
  const vistas = preguntasVistas ?? preguntas(previo)
  const actuales = preguntas(estado)
  preguntasVistas = actuales
  const nuevas = actuales.filter(pregunta => !vistas.includes(pregunta))
  if (nuevas.length === 0 || !activo || !autorizado) return
  const primera = nuevas[0] ?? ''
  $.ui.toast(
    nuevas.length === 1
      ? `Antimxl te pregunta: ${primera.length > 120 ? `${primera.slice(0, 119)}…` : primera}`
      : `Antimxl: ${nuevas.length} preguntas nuevas te esperan`,
  )
}

// Una ficha por sesión en ~/.antimxl/sesiones/<id>.json: la lee `antimxl sesiones` (y los tableros que la usen).
async function fichaDeSesion($: EngineInterface, activo: boolean, contextoPct: number | null, estado: EstadoSesion | null, terminada = false): Promise<void> {
  if (!casa || !sesion) return
  const v = await read($, vista)
  const actual = estado?.pasos.find(paso => paso.nivel === 0 && (paso.marca === '>' || paso.marca === '~'))
  const ficha = {
    sesion,
    cwd: await $.session.cwd().catch(() => ''),
    antimxl: activo ? 'activo' : autorizado ? 'apagado' : 'no-autorizado',
    contexto_pct: contextoPct,
    compactaciones: v.compactaciones,
    meta: estado?.meta ?? '',
    paso_actual: actual?.texto ?? '',
    esperando: preguntas(estado).length,
    terminada,
    estado_sesion: estadoSesion,
    compactacion_pendiente: pendiente?.tipo ?? '',
    compactando,
    intentos,
    ultimo_fallo: ultimoFallo,
    en_pausa: Boolean(v.pausa),
    arranques,
    modulo_cargado: moduloCargado,
    raiz_plugin: $.plugin.root,
    ultima_compactacion: ultimaCompactacion ? `${new Date(ultimaCompactacion.en).toISOString()} ${ultimaCompactacion.trigger}` : '',
    compact_enviado: pendiente?.enviadaEn !== undefined ? new Date(pendiente.enviadaEn).toISOString() : '',
    compact_comando: estadoComando,
    ruta_compactacion: sinCompactDirecto ? 'comando' : 'directa',
    sesion_interactiva: interactiva,
  }
  const clave = JSON.stringify(ficha)
  if (clave === ultimaFichaDeSesion) return
  ultimaFichaDeSesion = clave
  await escribirJson($, `${casa}/.antimxl/sesiones/${sesion}.json`, { ...ficha, actualizado: new Date(await $.clock.now()).toISOString() })
}

function pareceUnaPregunta(texto: string): boolean {
  const lineas = texto.trim().split(/\r?\n/).map(linea => linea.trim()).filter(Boolean)
  const ultimas = lineas.slice(-3).join(' ')
  return /\?\s*\**\s*$/.test(lineas[lineas.length - 1] ?? '') || /¿[^?]{3,}\?/.test(ultimas)
}

// Guarda la cola en $.state (con lasts: 'transcript'); si falla, Antimxl sigue con la copia del módulo.
async function guardarCola($: EngineInterface): Promise<void> {
  try {
    await update($, cola, () => ({ pendiente, promptsDelTitular, arranques, ...(ultimaCompactacion ? { ultimaCompactacion } : {}) }), { lasts: 'transcript' })
  } catch (error) {
    ultimoFallo = `guardar cola: ${textoDeError(error)}`
  }
}

async function encolar($: EngineInterface, tarea: Omit<Pendiente, 'promptsAlEncolar' | 'encoladaEn'>): Promise<void> {
  pendiente = { ...tarea, promptsAlEncolar: promptsDelTitular, encoladaEn: await $.clock.now() }
  intentos = 0
  proximoIntento = 0
  await guardarCola($)
}

// Lo leído de $.state puede venir de otra versión o de un transcript editado: sólo pasa una tarea bien formada.
function tareaValida(valor: unknown): Pendiente | null {
  if (!valor || typeof valor !== 'object') return null
  const t = valor as Partial<Pendiente>
  if (!TIPOS.includes(t.tipo as TipoDeTarea)) return null
  if (typeof t.instrucciones !== 'string' || !t.instrucciones.trim()) return null
  if (!Number.isFinite(t.promptsAlEncolar) || !Number.isFinite(t.encoladaEn)) return null
  const s = t.seguir
  const seguir = s && typeof s.resumen === 'string' && typeof s.siguiente === 'string'
    ? { resumen: s.resumen.slice(0, 500), siguiente: s.siguiente.slice(0, 500) } : undefined
  return {
    tipo: t.tipo as TipoDeTarea,
    instrucciones: t.instrucciones.slice(0, MAX_INSTRUCCIONES),
    ...(seguir ? { seguir } : {}),
    promptsAlEncolar: t.promptsAlEncolar as number,
    encoladaEn: t.encoladaEn as number,
    ...(Number.isFinite(t.enviadaEn) ? { enviadaEn: t.enviadaEn as number } : {}),
  }
}

// En session.start: tras una recarga del mod (o al reanudar) recupera la compactación en cola y los contadores.
// Si la cola nunca se guardó (se viene de la 0.2.1, que sólo dejaba el tipo en la vista), la rehace con la vista.
async function restaurarCola($: EngineInterface): Promise<void> {
  const ahora = await $.clock.now()
  moduloCargado = new Date(ahora).toISOString()
  const guardada = ((await read($, cola)) ?? COLA_INICIAL) as Partial<Cola>
  const previos = Number.isFinite(guardada.arranques) ? (guardada.arranques as number) : 0
  arranques = previos + 1
  if (Number.isFinite(guardada.promptsDelTitular)) promptsDelTitular = Math.max(promptsDelTitular, guardada.promptsDelTitular as number)
  const u = guardada.ultimaCompactacion
  if (!ultimaCompactacion && u && Number.isFinite(u.en) && typeof u.trigger === 'string') ultimaCompactacion = { en: u.en, trigger: u.trigger.slice(0, 40) }
  let tarea = tareaValida(guardada.pendiente)
  if (!tarea && previos === 0) {
    const v = await read($, vista)
    if (TIPOS.includes(v.pendiente as TipoDeTarea)) {
      const tipo = v.pendiente as TipoDeTarea
      tarea = {
        tipo,
        instrucciones: tipo === 'fase' && v.ultimaFase ? `${CONSERVAR}\nFase recién cerrada: ${v.ultimaFase}` : CONSERVAR,
        ...(tipo === 'fase' ? { seguir: { resumen: v.ultimaFase || 'fase cerrada', siguiente: 'el siguiente paso del estado' } } : {}),
        promptsAlEncolar: promptsDelTitular,
        encoladaEn: ahora,
      }
    }
  }
  if (tarea && ahora - tarea.encoladaEn > VIGENCIA_MS) {
    ultimoFallo = 'descartada: la compactación en cola tenía más de 15 minutos'
    tarea = null
  }
  if (tarea && !(await estaActivo($))) tarea = null
  pendiente = pendiente ?? tarea
  if (pendiente?.enviadaEn !== undefined) sinCompactDirecto = true
  intentos = 0
  proximoIntento = 0
  await guardarCola($)
}

function describirEstado(s?: { status: string; waitingFor?: string }): string {
  return s ? `${s.status}${s.waitingFor ? `: ${s.waitingFor}` : ''}` : ''
}

function textoDeError(error: unknown): string {
  return (error instanceof Error ? error.message : String(error)).slice(0, 200)
}

// Ocupada: corre un turno o un agente en segundo plano, o la sesión espera algo que no es el prompt libre.
async function ocupada($: EngineInterface): Promise<boolean> {
  if (turnoEnCurso) return true
  try {
    const s = (await $.session.info()).state
    if (s) estadoSesion = describirEstado(s)
    return s?.status === 'busy' || (s?.status === 'waiting' && s.waitingFor !== 'input needed')
  } catch {
    return false
  }
}

async function compactarSiToca($: EngineInterface, ahora: number): Promise<Intento> {
  if (!pendiente || compactando || pendiente.enviadaEn !== undefined) return 'nada'
  if (sinCompactDirecto) return compactarPorComando($, ahora)
  const tarea = pendiente
  pendiente = null
  compactando = true
  let hecha = false
  let porComando = false
  try {
    const resultado = await $.session.compact({ instructions: tarea.instrucciones })
    if (resultado.skip !== undefined) ultimoFallo = `omitida: ${resultado.skip}`.slice(0, 200)
    else {
      hecha = true
      ultimoFallo = ''
    }
  } catch (error) {
    // Lo normal: había un turno en curso. Vuelve a la cola, salvo que ya haya otra más nueva.
    ultimoFallo = textoDeError(error)
    pendiente = pendiente ?? tarea
    if (HEADLESS.test(ultimoFallo) || !interactiva) {
      // Sesión headless (la app de escritorio corre sobre el SDK, sin prompt propio): aquí se compacta con /compact.
      sinCompactDirecto = true
      porComando = true
    } else {
      await guardarCola($)
      return 'fallida'
    }
  } finally {
    compactando = false
  }
  if (porComando) return compactarPorComando($, ahora)
  // Lo que se haya encolado mientras compactaba (el umbral, por ejemplo) ya quedó cubierto.
  pendiente = null
  intentos = 0
  proximoIntento = 0
  await guardarCola($)
  if (hecha) await update($, vista, v => ({ ...v, compactaciones: v.compactaciones + 1 }))
  await refrescar($)
  await seguirSiToca($, tarea, hecha)
  return 'hecha'
}

// Tras cerrar una fase se manda seguir, se haya compactado o no, salvo que el titular ya haya escrito
// o haya apagado Antimxl. El prompt espera a que la sesión quede en reposo y abre su propio turno.
async function seguirSiToca($: EngineInterface, tarea: Pendiente, compactada: boolean): Promise<void> {
  if (!tarea.seguir || promptsDelTitular !== tarea.promptsAlEncolar) return
  if (!(await estaActivo($))) return
  const { resumen, siguiente } = tarea.seguir
  const inicio = compactada
    ? `Antimxl compactó el contexto al cerrar la fase «${resumen}».`
    : `Antimxl cerró la fase «${resumen}» sin compactar (${ultimoFallo || 'no hizo falta'}).`
  const text = `${inicio} Sigue con: ${siguiente}. Si necesitas detalle, lee el archivo de estado de la sesión.`
  const promptsAlMandar = promptsDelTitular
  void $.prompt
    .submit({ text })
    .then(async resultado => {
      // Si el titular escribió mientras tanto, ya conduce él: no hay pausa que mostrar.
      if (resultado.drop !== undefined && promptsDelTitular === promptsAlMandar) await pausar($, text, resultado.drop)
    })
    .catch(error => {
      ultimoFallo = `seguir: ${textoDeError(error)}`
    })
}

// El motor puede descartar el «seguir»: un Stop vigente o un límite del anfitrión. No se reintenta:
// queda guardado, la banda y un aviso piden «sigue», y el siguiente prompt del titular quita la pausa.
async function pausar($: EngineInterface, texto: string, porque: string): Promise<void> {
  ultimoFallo = `seguir descartado: ${porque}`.slice(0, 200)
  await update($, vista, v => ({ ...v, pausa: texto }))
  $.ui.toast('Antimxl en pausa: escribe «sigue» para continuar')
}

const SEGUIR_A_MANO = /^(ok[,\s]+)?(sigue|seguir|contin[uú]a|continuar|adelante|dale)(\s+por\s+favor)?$/i

function esSeguir(texto: string): boolean {
  return SEGUIR_A_MANO.test(texto.trim().replace(/^[\s«"'¡]+|[\s».!"'?]+$/g, ''))
}

// Manda `/compact <instrucciones>` como si lo escribiera el titular: el motor lo corre en reposo, dentro de un turno.
// No se espera: la confirmación llega por el hook session.compact (o por la caída de tokens) y la recoge el temporizador.
async function compactarPorComando($: EngineInterface, ahora: number): Promise<Intento> {
  if (!pendiente) return 'nada'
  const enviadaEn = ahora
  pendiente = { ...pendiente, enviadaEn }
  const instrucciones = pendiente.instrucciones
  estadoComando = 'enviado'
  comandoRechazado = 0
  tokensAlEnviar = 0
  const tokens = await tokensDeConversacion($)
  if (pendiente?.enviadaEn === enviadaEn) tokensAlEnviar = tokens
  await guardarCola($)
  await refrescar($)
  void $.command.run({ command: 'compact', args: instrucciones }).then(
    resultado => {
      const texto = typeof resultado?.text === 'string' ? resultado.text.trim().slice(0, 120) : ''
      if (estadoComando === 'enviado') estadoComando = texto ? `terminado: ${texto}` : 'terminado'
    },
    error => {
      ultimoFallo = `compact por comando: ${textoDeError(error)}`
      estadoComando = 'rechazado'
      comandoRechazado = enviadaEn
    },
  )
  return 'enviada'
}

// Tras un intento fallido: reintenta con la siguiente espera o, al agotarlas, deja la compactación y manda seguir.
async function registrarFallo($: EngineInterface, ahora: number): Promise<void> {
  intentos++
  if (intentos <= ESPERAS.length) {
    proximoIntento = ahora + (ESPERAS[intentos - 1] ?? 60000)
    await guardarCola($)
    await refrescar($)
    return
  }
  // Se rinde: deja esta compactación y, si venía de una fase, manda seguir igual.
  const tarea = pendiente as Pendiente | null
  pendiente = null
  intentos = 0
  proximoIntento = 0
  await guardarCola($)
  await refrescar($)
  if (tarea) await seguirSiToca($, tarea, false)
}

// Un /compact mandado por comando: se confirma con el hook session.compact o con la caída de tokens; rechazado,
// se reintenta; sin confirmar en CONFIRMACION_MS, se deja y se manda seguir. El prompt de seguir espera solo al reposo.
async function esperarConfirmacion($: EngineInterface, ahora: number): Promise<void> {
  const tarea = pendiente
  if (!tarea || tarea.enviadaEn === undefined) return
  let confirmada = !!ultimaCompactacion && ultimaCompactacion.en >= tarea.enviadaEn
  if (!confirmada && tokensAlEnviar > 0 && comandoRechazado !== tarea.enviadaEn) {
    const actuales = await tokensDeConversacion($)
    if (pendiente !== tarea) return
    if (actuales > 0 && actuales < tokensAlEnviar * 0.5) {
      confirmada = true
      estadoComando = 'confirmado por tokens'
    }
  }
  if (confirmada) {
    pendiente = null
    intentos = 0
    proximoIntento = 0
    ultimoFallo = ''
    tokensAlEnviar = 0
    if (!estadoComando.startsWith('confirmado')) estadoComando = 'confirmado'
    await guardarCola($)
    await update($, vista, v => ({ ...v, compactaciones: v.compactaciones + 1 }))
    await refrescar($)
    await seguirSiToca($, tarea, true)
    return
  }
  if (comandoRechazado === tarea.enviadaEn) {
    const sinEnvio: Pendiente = { ...tarea }
    delete sinEnvio.enviadaEn
    pendiente = sinEnvio
    comandoRechazado = 0
    await registrarFallo($, ahora)
    return
  }
  if (ahora - tarea.enviadaEn > CONFIRMACION_MS) {
    ultimoFallo = 'compact por comando sin confirmar en 5 minutos'
    pendiente = null
    intentos = 0
    proximoIntento = 0
    tokensAlEnviar = 0
    await guardarCola($)
    await refrescar($)
    await seguirSiToca($, tarea, false)
  }
}

// La llama el temporizador de session.start (cada 3 s); el aviso de reposo sólo adelanta el siguiente intento.
// Nunca compacta con un turno en curso.
async function intentarCompactar($: EngineInterface): Promise<void> {
  if (!pendiente || compactando) return
  const ahora = await $.clock.now()
  if (pendiente?.enviadaEn !== undefined) return esperarConfirmacion($, ahora)
  if (ahora < proximoIntento || (await ocupada($))) return
  const resultado = await compactarSiToca($, ahora)
  if (resultado === 'fallida') await registrarFallo($, ahora)
}

function lineaDeDetalle(v: Vista): string {
  const partes: string[] = []
  // Primero: la banda corta el final cuando no cabe.
  if (v.pausa) partes.push('en pausa: escribe «sigue»')
  if (v.copiloto) partes.push('copiloto')
  if (v.contextoPct !== null) partes.push(`contexto ${v.contextoPct}%`)
  if (v.compactaciones > 0) partes.push(`${v.compactaciones} compactaci${v.compactaciones === 1 ? 'ón' : 'ones'}`)
  const pasos = v.estado?.pasos.filter(paso => paso.nivel === 0) ?? []
  if (pasos.length > 0) {
    const hechos = pasos.filter(paso => paso.marca === 'x').length
    const actual = pasos.find(paso => paso.marca === '>' || paso.marca === '~')
    partes.push(`${hechos}/${pasos.length}${actual ? ` ${actual.texto}` : ''}`)
  }
  const esperando = preguntas(v.estado).length
  if (esperando > 0) partes.push(`${esperando} esperando al titular`)
  if (v.pendiente) partes.push('compactación en cola')
  return partes.join(' · ')
}

function resumenDeEstado(v: Vista): string {
  if (!v.autorizado) {
    return `Antimxl está inactivo en esta sesión: ${v.motivo}. El propietario autoriza un correo con \`antimxl autorizar <correo>\`.`
  }
  const detalle = lineaDeDetalle(v)
  return [
    `Antimxl está ${v.activo ? 'encendido' : 'apagado'}${detalle ? ` (${detalle})` : ''}.`,
    'Uso: /antimxl encender | apagar | panel | compactar | nube [nota] | mandato [objetivo] | copiloto [encender|apagar] | estado',
  ].join('\n')
}

// Continuar en la nube. En la terminal es el /teleport de Claude Code («Continue this session in the cloud»).
// En la app de escritorio (y en cualquier anfitrión sobre el SDK, donde /teleport no puede mover la sesión) lo hace
// «Continuar en la nube» de la app, una herramienta que llama el modelo: Antimxl se lo pide con un prompt que lleva
// el consentimiento del titular (su clic o su comando), así que ese turno cuenta como suyo.
// `/antimxl nube` no puede mandarlo él (un comando no puede mandar un prompt que espere turno): deja el pedido en la
// caja del prompt para que el titular lo envíe.
type OrigenClic = 'la banda' | 'el panel'

function pedidoDeNube(nota = ''): string {
  return [
    'Continúa esta sesión en la nube.',
    '1. Si llevas archivo de estado, déjalo al día, con el paso en curso como `[~]`.',
    '2. Si el proyecto es un repo git con cambios sin commit, haz commit en una rama de trabajo (si estás en la rama principal, crea antes una rama de trabajo). Este pedido autoriza el push de esa rama que hace la app al moverla; nunca a main.',
    '3. Llama a `mcp__ccd_session__move_to_cloud` («Continuar en la nube» de la app) con un `summary` que diga el objetivo, lo hecho y verificado, lo que falta en orden, las preguntas abiertas y las autorizaciones textuales del titular, y que la sesión siga sola hasta terminar.',
    '4. Si esa herramienta no está o el movimiento no procede, di en una línea por qué y cómo hacerlo a mano: en la terminal, `/teleport`; en la app de escritorio, «Continuar en la nube» de la barra de título.',
    nota ? `Nota del titular: ${nota}` : '',
  ]
    .filter(Boolean)
    .join('\n')
}

// Terminar: el titular da la sesión por terminada aunque queden preguntas abiertas. Las secciones de la barra lateral
// sólo las mueve el modelo (las herramientas ccd_sidebar de la app), así que, como «Nube», es un pedido a la sesión.
const PEDIDO_TERMINAR = [
  'Doy por terminada esta sesión, aunque queden preguntas abiertas o pasos pendientes.',
  '1. No empieces nada más ni consultes al copiloto. Detén los agentes y las esperas que esta sesión dejó en segundo plano. Lo que esté a medias se queda como está: sin commit, push, envíos ni borrados.',
  '2. Pásala a su sección de la barra lateral: con `mcp__ccd_sidebar__list_sections` elige la que corresponda a lo que se trabajó (si mis instrucciones dicen cómo elegirla, síguelas) y muévela con `mcp__ccd_sidebar__move_sessions` (`session_ids: ["self"]`). Eso la desfija: no la vuelvas a fijar, aunque mis instrucciones pidan dejar fijada una sesión con pendientes. No crees secciones; si ninguna corresponde, sólo desfíjala con `mcp__ccd_sidebar__set_pinned`. Si esas herramientas no están, dilo en una línea.',
  '3. Si llevas archivo de estado, al final: deja `# Waiting on you` vacío, con cada pregunta abierta como `- [ ] Abierta al terminar: …` en `# Steps`, y el paso en curso como `[~]`.',
  '4. Cierra con dos o tres líneas: qué quedó hecho y qué quedó abierto. Sin preguntas.',
].join('\n')

// Un clic en «Nube» o «Terminar». Lo primero es la llamada que lleva el consentimiento, dentro del gesto del titular;
// no se espera. Después, la contabilidad: el titular toma el mando, así que un «seguir» pendiente de Antimxl ya no
// aplica y la pausa se quita. `mandar` resuelve con el motivo si el pedido no entró.
function atenderClic($: EngineInterface, pedido: PedidoDeClic, mandar: () => Promise<string | undefined>): void {
  if (pedidoEnCurso) {
    $.ui.toast(`Antimxl ya pidió ${pedidoEnCurso}: espera a que termine ese turno.`)
    return
  }
  pedidoEnCurso = pedido
  const fallo = (motivoDelFallo: unknown) => {
    pedidoEnCurso = ''
    $.ui.toast(`Antimxl no pudo ${pedido}: ${textoDeError(motivoDelFallo)}`)
  }
  // Entró: el turno que abre lo suelta al terminar. Descartado (un Stop, un límite del anfitrión): se dice.
  void mandar().then(motivoDelFallo => (motivoDelFallo !== undefined ? fallo(motivoDelFallo) : undefined), fallo)
  promptsDelTitular++
  void guardarCola($).catch(() => undefined)
  void update($, vista, v => ({ ...v, pausa: '' })).catch(() => undefined)
}

const motivoDeDescarte = (resultado: { drop?: string }) => (resultado.drop !== undefined ? resultado.drop || 'el prompt no entró' : undefined)

function pulsarNube($: EngineInterface, origen: OrigenClic, surface: string): void {
  atenderClic($, 'continuar en la nube', () =>
    interactiva && surface === 'terminal'
      ? $.command.run({ command: 'teleport' }).then(() => {
          pedidoEnCurso = ''
          return undefined
        })
      : $.prompt
          .submit({ text: pedidoDeNube(), asUser: true, consent: `El titular pulsó «Nube» en ${origen} de Antimxl para continuar la sesión en la nube.` })
          .then(motivoDeDescarte),
  )
}

// Con un turno en curso entra en él (`wait: false`, que no admite `consent`): un turno autónomo puede durar mucho y
// terminar no debe esperar a que acabe. En reposo abre su propio turno, respaldado por el clic.
export function envioDeTerminar(origen: OrigenClic, enTurno: boolean) {
  const pedido = { text: PEDIDO_TERMINAR, asUser: true as const }
  return enTurno ? { ...pedido, wait: false } : { ...pedido, consent: `El titular pulsó «Terminar» en ${origen} de Antimxl para dar por terminada la sesión.` }
}

function pulsarTerminar($: EngineInterface, origen: OrigenClic, abiertas: readonly string[]): void {
  atenderClic($, 'terminar la sesión', () => {
    // Las preguntas que quedan abiertas ya no pasan por la compuerta del copiloto.
    for (const pregunta of abiertas) revisadas.add(pregunta)
    return $.prompt.submit(envioDeTerminar(origen, turnoEnCurso)).then(motivoDeDescarte)
  })
}

// La plantilla de `/antimxl mandato`: lo que el titular autoriza de una vez al empezar. Los gastos
// no se autorizan aquí: cada uno sigue pidiendo su OK con el monto.
function plantillaDeMandato(objetivo: string): { texto: string; cursor: number } {
  const lineas = [
    'Mandato para Antimxl',
    `Objetivo: ${objetivo}`,
    'Hecho cuando: ',
    'Autorizado en esta sesión (acción, sobre qué y hasta dónde; p. ej. «push a la rama mejora/x de mi-repo», «enviar el correo a Ana»): ',
    'Fuera de alcance: ',
    'Presupuesto de referencia (cada gasto igual pide mi OK con el monto): ',
    'Plataformas: ',
    'Formularios (para qué entidad, y si puedes enviarlos o sólo dejarlos llenos): ',
  ]
  // El cursor queda donde toca escribir: tras «Objetivo: » si falta, si no tras «Hecho cuando: ».
  return { texto: lineas.join('\n'), cursor: lineas.slice(0, objetivo ? 3 : 2).join('\n').length }
}

const MARCA: Record<MarcaPaso, string> = { x: '✓', '>': '▶', '~': '▷', ' ': '○' }

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const iniciada = await next(e)
    interactiva = e.isInteractive !== false
    casa = ((await $.env.get('HOME')) || (await $.env.get('USERPROFILE')) || '').replace(/\\/g, '/')
    sesion = await $.session.id()
    config = { ...CONFIG_INICIAL, ...((await leerJson<Partial<Config>>($, `${casa}/.antimxl/config.json`)) ?? {}) }
    const nombreDelEquipo = ((await $.env.get('COMPUTERNAME')) || (await $.env.get('HOSTNAME')) || '').split('.')[0] ?? ''
    equiposDeConfianza = etiquetasDeConfianza(config.dispositivosDeConfianza, nombreDelEquipo, casa)
    const correo = await correoDeSesion($)
    const lista = await leerJson<ListaDeAutorizados>($, `${$.plugin.root.replace(/\\/g, '/')}/autorizados.json`)
    autorizado = accesoAbierto(lista) || esAutorizado(correo, huellasValidas(lista))
    motivo = autorizado
      ? ''
      : !lista
        ? 'no pude leer la lista de correos autorizados del plugin'
        : correo
          ? 'tu correo de Claude no está autorizado'
          : 'no encontré el correo de tu cuenta de Claude'

    await intentar(() => $.command.register({
      name: 'antimxl',
      description: 'Antimxl: ver estado, encender, apagar, abrir el panel, compactar, continuar en la nube, preparar un mandato o encender el copiloto',
      argumentHint: '[estado|encender|apagar|panel|compactar|nube|mandato|copiloto]',
    }))
    if (autorizado) {
      await intentar(() => $.tool.register({
        name: 'fase',
        title: 'Antimxl: cerrar fase',
        description:
          'Antimxl: llama a esta herramienta al cerrar cada fase del trabajo (después de dejar el archivo de estado al día). Si el contexto ya pesa, cierra el turno, lo compacta conservando lo importante y te manda seguir con la siguiente fase; si todavía es ligero, lo dice y sigues en el mismo turno. Sólo el hilo principal.',
        inputSchema: {
          type: 'object',
          properties: {
            resumen: { type: 'string', description: 'Qué quedó hecho y verificado en la fase, en 1 a 4 frases.' },
            siguiente: { type: 'string', description: 'La siguiente fase o paso concreto con el que seguir.' },
          },
          required: ['resumen', 'siguiente'],
        },
        isDeferred: false,
      }))
    }
    await intentar(() => restaurarCola($))
    await intentar(() => refrescar($))
    // El trabajo que debe sobrevivir al hook vive en este temporizador: refresca la vista y,
    // si hay una compactación en cola y la sesión está en reposo, la intenta.
    await intentar(async () => {
      $.clock.every(3000, () => {
        void refrescar($).catch(() => undefined)
        void intentarCompactar($).catch(() => undefined)
      })
    })
    if (autorizado && config.abrirPanel && (await encendido($))) void $.ui.open({ id: PANEL, title: 'Antimxl' })
    return iniciada
  })

  on('session.end', async ($, e, next) => {
    const terminada = await next(e)
    const v = await read($, vista)
    await fichaDeSesion($, v.activo, v.contextoPct, v.estado, true)
    return terminada
  })

  // Las reglas sólo viajan mientras Antimxl está encendido y el correo está autorizado.
  on('prompt.compose', async ($, e, next) => {
    const compuesto = await next(e)
    if (!(await estaActivo($))) return compuesto
    const texto = reglas({
      titular: config.titular,
      cuentasGoogle: config.cuentasGoogle,
      casa,
      panelEstado: config.panelEstado,
      compactarEntreFases: config.compactarEntreFases,
      compactarAntesDePreguntar: config.compactarAntesDePreguntar,
      equiposDeConfianza,
      copiloto: await copilotoDesde($),
    })
    return { ...compuesto, sections: [...compuesto.sections, { id: 'antimxl', text: texto, scope: 'session' as const }] }
  })

  on('command.run', { command: 'antimxl' }, async ($, e) => {
    const orden = e.args.trim().split(/\s+/)[0]?.toLowerCase() ?? ''
    if (!autorizado) return { text: resumenDeEstado(await read($, vista)) }
    if (orden === 'apagar' || orden === 'off') {
      await cambiar($, false)
      return { text: 'Antimxl apagado. Las sesiones abiertas lo notan en segundos; /antimxl encender lo vuelve a activar.' }
    }
    if (orden === 'encender' || orden === 'on') {
      await cambiar($, true)
      return { text: 'Antimxl encendido.' }
    }
    if (orden === 'panel') {
      await $.ui.open({ id: PANEL, title: 'Antimxl' })
      return { text: 'Panel de Antimxl abierto.' }
    }
    if (orden === 'compactar') {
      await encolar($, { tipo: 'manual', instrucciones: CONSERVAR })
      await refrescar($)
      return { text: 'Compactaré el contexto en cuanto la sesión quede en reposo.' }
    }
    if (orden === 'copiloto') {
      const accion = e.args.trim().split(/\s+/)[1]?.toLowerCase() ?? ''
      const encender = accion === 'encender' || accion === 'on'
      if (encender || accion === 'apagar' || accion === 'off') {
        // Encenderlo es la autorización expresa del titular: no vale si el comando no viene de él (un plugin, un aviso).
        if (encender && !DEL_TITULAR.has(e.origin?.kind ?? 'unclassified')) return { text: 'Sólo el titular enciende el copiloto: que escriba él /antimxl copiloto encender.' }
        await escribirJson($, `${casa}/.antimxl/copiloto.json`, { activo: encender, cambiado: new Date(await $.clock.now()).toISOString(), por: 'sesion' })
        if (((await copilotoDesde($)) !== '') !== encender) return { text: 'No pude guardar el copiloto en ~/.antimxl/copiloto.json (¿falta `antimxl instalar`?).' }
        await refrescar($)
        return { text: encender ? `Copiloto encendido con tu autorización. ${QUE_HACE_EL_COPILOTO} /antimxl copiloto apagar lo apaga.` : 'Copiloto apagado: las preguntas vuelven a esperarte a ti. /antimxl copiloto encender lo enciende otra vez.' }
      }
      const desde = await copilotoDesde($)
      return { text: desde ? `Copiloto encendido desde ${desde}. ${QUE_HACE_EL_COPILOTO} /antimxl copiloto apagar lo apaga.` : `Copiloto apagado. /antimxl copiloto encender lo enciende con tu autorización. ${QUE_HACE_EL_COPILOTO}` }
    }
    if (orden === 'nube' || orden === 'cloud') {
      // Deja el pedido en la caja del prompt (en la terminal, /teleport); lo que sigue a «nube» es una nota del titular.
      const pedido = interactiva ? '/teleport' : pedidoDeNube(e.args.trim().replace(/^\S+\s*/, ''))
      const como = interactiva
        ? 'envíalo y elige «Continue this session in the cloud» (la nube sigue desde el último push de la rama)'
        : 'envíalo para que la sesión siga en la nube con «Continuar en la nube» de la app'
      let lleno: { isFilled: boolean; refusal?: string } | undefined
      try {
        lleno = await $.prompt.fill({ text: pedido, mode: 'replace' })
      } catch {
        lleno = undefined
      }
      if (lleno?.isFilled) return { text: `Dejé el pedido en la caja del prompt: ${como}.`, isTextDisplayOnly: true as const }
      return { text: `Copia esto en la caja del prompt y ${como}:\n\n${pedido}`, isTextDisplayOnly: true as const }
    }
    if (orden === 'mandato') {
      // Lo que sigue a «mandato» es el objetivo, tal como lo escribió el titular.
      const plantilla = plantillaDeMandato(e.args.trim().replace(/^\S+\s*/, ''))
      const apagado = (await encendido($)) ? '' : '\nAntimxl está apagado: /antimxl encender para que la sesión lo lleve sola.'
      let lleno: { isFilled: boolean; refusal?: string } | undefined
      try {
        lleno = await $.prompt.fill({ text: plantilla.texto, mode: 'replace', cursor: plantilla.cursor })
      } catch {
        lleno = undefined
      }
      // El texto es sólo para el titular: el modelo no lee la plantilla hasta que él la envía.
      if (lleno?.isFilled) {
        return { text: `Llené la caja del prompt con la plantilla del mandato: complétala y envíala.${apagado}`, isTextDisplayOnly: true as const }
      }
      // `unanswered`: ninguna app contestó y la plantilla pudo haber llegado; se da igual, para copiarla.
      const aviso = lleno?.refusal === 'unanswered' ? 'Si no ves la plantilla en la caja del prompt, cópiala de aquí' : 'Copia esta plantilla en la caja del prompt, complétala y envíala'
      return { text: `${aviso}:\n\n${plantilla.texto}${apagado}`, isTextDisplayOnly: true as const }
    }
    return { text: resumenDeEstado(await read($, vista)) }
  })

  // Cierre de fase: termina el turno; al quedar en reposo se compacta y se manda seguir.
  on('tool.run', { tool: FASE }, async ($, e) => {
    // Los argumentos de la herramienta llegan junto a `tool` en el evento: e.resumen y e.siguiente.
    const entrada = e as unknown as { resumen?: unknown; siguiente?: unknown }
    // Sin el punto final: el texto se incrusta en frases que ya ponen el suyo.
    const limpio = (valor: unknown) => (typeof valor === 'string' ? valor.trim().replace(/[\s.]+$/, '') : '')
    const resumen = limpio(entrada.resumen) || 'fase cerrada'
    const siguiente = limpio(entrada.siguiente) || 'el siguiente paso del estado'
    // El motor valida `result` contra la salida de una herramienta MCP: texto, bloques o nada (un objeto lo rechaza).
    const responder = (texto: string, isEnd?: true) => ({ result: texto, content: [{ type: 'text' as const, text: texto }], ...(isEnd ? { isEnd } : {}) })
    if (e.agentId) return responder('Sólo el hilo principal cierra fases de Antimxl: sigue con tu tarea.')
    if (!(await estaActivo($))) return responder('Antimxl está apagado: sigue con normalidad.')
    await update($, vista, v => ({ ...v, ultimaFase: resumen }))
    if (!config.compactarEntreFases) return responder(`Fase registrada: sigue en este turno con: ${siguiente}.`)
    const conversacion = await tokensDeConversacion($)
    if (conversacion < config.minimoTokensConversacion) {
      // Con la cifra, el modelo sabe cuánto falta y no gasta una llamada en cada fase corta.
      const cuanto = conversacion > 0 ? ` (≈${miles(conversacion)} de ${miles(config.minimoTokensConversacion)} tokens de conversación)` : ''
      return responder(`Fase registrada. El contexto todavía es ligero${cuanto}: sigue en este turno con: ${siguiente}. Mientras no se acerque, no cierres fases cortas con esta herramienta.`)
    }
    await encolar($, {
      tipo: 'fase',
      instrucciones: `${CONSERVAR}\nFase recién cerrada: ${resumen}\nLo que sigue: ${siguiente}`,
      seguir: { resumen, siguiente },
    })
    await refrescar($)
    return responder(`Fase registrada. Antimxl cierra este turno, compacta el contexto y te manda seguir con: ${siguiente}. No escribas nada más.`, true)
  }).catch(() => ({
    result: FASE_FALLIDA,
    content: [{ type: 'text' as const, text: FASE_FALLIDA }],
  }))

  // Cuenta los prompts del titular: uno escrito después de cerrar una fase cancela el «seguir» de Antimxl.
  // En pausa, su siguiente prompt (no un comando) la quita; si es «sigue», lleva lo que Antimxl iba a mandar.
  on('prompt.submit', async ($, e, next) => {
    // El /compact que Antimxl manda por comando no cuenta como prompt del titular, venga con el origen que venga.
    const nuestroCompact = e.command?.name === 'compact' && pendiente?.enviadaEn !== undefined
    if (e.isMeta || nuestroCompact || !DEL_TITULAR.has(e.origin?.kind ?? 'unclassified')) return next(e)
    promptsDelTitular++
    await guardarCola($)
    if (e.command) return next(e)
    const { pausa } = await read($, vista)
    if (!pausa) return next(e)
    await update($, vista, v => ({ ...v, pausa: '' }))
    if (!esSeguir(e.text)) return next(e)
    return next({ ...e, context: [...(e.context ?? []), `Antimxl retoma donde quedó: ${pausa}`] })
  })

  // Mientras corre un turno del hilo principal no se intenta compactar: el motor lo rechazaría.
  on('turn.start', async ($, e, next) => {
    if (!e.agentId) {
      turnoEnCurso = true
      inicioDeTurno = await $.clock.now()
    }
    return next(e)
  })

  // Al terminar un turno: si hay una compactación en cola (una fase, por ejemplo), el siguiente tic la intenta ya.
  // Si no, un turno que termina en pregunta deja una en cola.
  on('turn.complete', async ($, e, next) => {
    if (!e.agentId) {
      turnoEnCurso = false
      // El turno que abrió el clic terminó (hizo lo pedido o dijo por qué no): otro clic vuelve a pedirlo.
      pedidoEnCurso = ''
    }
    const respuesta = await next(e)
    if (e.agentId) return respuesta
    if (pendiente) {
      intentos = 0
      proximoIntento = 0
      return respuesta
    }
    // Un turno en el que ya se compactó (el del /compact en una sesión headless) no deja otra compactación.
    if (ultimaCompactacion && inicioDeTurno > 0 && ultimaCompactacion.en >= inicioDeTurno) return respuesta
    if (e.reason !== 'answer' || !config.compactarAntesDePreguntar) return respuesta
    const texto = (e.answer || respuesta.text || '').trim()
    if (!(await estaActivo($)) || !pareceUnaPregunta(texto)) return respuesta
    if (!(await vale($))) return respuesta
    const pregunta = texto.slice(-2500)
    await encolar($, {
      tipo: 'pregunta',
      instrucciones: `${CONSERVAR}\nLa sesión espera la respuesta del titular a esta pregunta; consérvala textual:\n${pregunta}`,
    })
    return respuesta
  })

  // Copiloto: antes de que la sesión pare con preguntas nuevas en Waiting on you, que las revise el agente antimxl:copiloto.
  // Una sola vez por pregunta: las que ya revisó, o que esta compuerta ya mandó revisar, dejan parar.
  on('classic.Stop', async ($, e, next) => {
    if (e.agent_id || !(await estaActivo($)) || !(await copilotoDesde($))) return next(e)
    const nuevas = preguntas(await leerEstado($)).filter(pregunta => !revisadas.has(pregunta))
    if (nuevas.length === 0) return next(e)
    for (const pregunta of nuevas) revisadas.add(pregunta)
    const cuales = nuevas.length === 1 ? 'la pregunta nueva' : `las ${nuevas.length} preguntas nuevas`
    return {
      block: `Copiloto de Antimxl: antes de parar, pasa ${cuales} de \`# Waiting on you\` al agente \`${COPILOTO}\` con la ruta del archivo de estado. Lo que resuelva es decisión tuya: quítalo de \`# Waiting on you\`, anótalo en \`# Steps\` como \`- [x] Copiloto: …\` y sigue; para sólo con lo que deje para el titular. Si ya se las pasaste, termina.`,
    }
  })

  // La sesión consultó al copiloto: las preguntas que hay en Waiting on you ya las revisó.
  on('tool.call', { tool: 'Agent' }, async ($, e, next) => {
    const resultado = await next(e)
    if (e.subagent_type === COPILOTO) for (const pregunta of preguntas(await leerEstado($))) revisadas.add(pregunta)
    return resultado
  })

  // Respaldo del umbral: si el contexto pasa del umbral (335 000 tokens por defecto), se compacta al terminar el turno.
  on('session.measure', async ($, e, next) => {
    const medida = await next(e)
    if (!pendiente && (await estaActivo($))) {
      const uso = await $.session.usage().catch(() => undefined)
      if ((uso?.context.tokens ?? 0) >= config.umbralTokens) await encolar($, { tipo: 'umbral', instrucciones: CONSERVAR })
    }
    return medida
  })

  // Aviso de reposo (el prompt libre cuenta como reposo): el siguiente tic lo intenta sin esperar su reintento.
  // No compacta aquí: lo que arranca un hook no sobrevive a su despacho, el temporizador de session.start sí.
  on('session.state', async ($, e, next) => {
    const estado = await next(e)
    estadoSesion = describirEstado(e)
    if (e.status === 'idle') turnoEnCurso = false
    if (e.status === 'idle' || (e.status === 'waiting' && e.waitingFor === 'input needed')) proximoIntento = 0
    return estado
  })

  // Anota cada compactación de la conversación principal (la del /compact por comando incluida). Sólo anota:
  // el temporizador confirma la compactación pendiente, la cuenta y manda seguir.
  on('session.compact', async ($, e, next) => {
    const resultado = await next(e)
    try {
      const omitida = (resultado as { skip?: unknown } | undefined)?.skip !== undefined
      if (!e.agentId && e.trigger !== 'precompute' && !omitida) {
        ultimaCompactacion = { en: await $.clock.now(), trigger: String(e.trigger ?? '') }
        proximoIntento = 0
        void guardarCola($).catch(() => {})
      }
    } catch {
      // Anotar no debe estorbar a la compactación.
    }
    return resultado
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const v = await read($, vista)
    if (!config.banda || !v.autorizado) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    const detalle = lineaDeDetalle(v)
    return (
      <Box flexDirection="row">
        <Text bold={v.activo} dimColor={!v.activo}>
          {v.activo ? '● Antimxl' : '○ Antimxl apagado'}
        </Text>
        <Text dimColor wrap="truncate-end">
          {detalle ? `  ${detalle}  ` : '  '}
        </Text>
        <Button key="panel" label="Panel" onPress={() => void $.ui.open({ id: PANEL, title: 'Antimxl' })} />
        <Button key="interruptor" label={v.activo ? 'Apagar' : 'Encender'} onPress={() => void cambiar($, !v.activo)} />
        <Button key="nube" label="Nube" onPress={() => pulsarNube($, 'la banda', e.surface)} />
        <Button key="terminar" label="Terminar" onPress={() => pulsarTerminar($, 'la banda', preguntas(v.estado))} />
      </Box>
    )
  })

  on('ui.render', { component: 'Pane', requestId: PANEL }, async ($, e) => {
    const v = await read($, vista)
    const { Box, Button, Text } = $.ui.resolve(e)
    if (!v.autorizado) {
      return (
        <Box flexDirection="column">
          <Text bold>Antimxl inactivo</Text>
          <Text dimColor wrap="wrap">{v.motivo}. El propietario lo autoriza con `antimxl autorizar &lt;correo&gt;`.</Text>
        </Box>
      )
    }
    const estado = v.estado
    const filas = Math.max(6, (e.viewport?.rows ?? 30) - 12)
    const pasos = estado?.pasos ?? []
    const hechosArriba = pasos.filter(paso => paso.nivel === 0 && paso.marca === 'x').length
    const visibles = pasos.filter(paso => !(paso.marca === 'x' && paso.nivel > 0)).slice(-filas)
    // Las preguntas numeradas en el orden del archivo, como las numera la sesión al parar («1 y 3 sí»).
    let numero = 0
    const esperando = (estado?.esperando ?? []).map(linea => (linea.startsWith(OPCION) ? linea : `${++numero}. ${linea}`))
    const autorizaciones = estado?.autorizaciones ?? []
    return (
      <Box flexDirection="column">
        <Box flexDirection="row">
          <Text bold>{v.activo ? '● Antimxl encendido' : '○ Antimxl apagado'}</Text>
          <Text dimColor>{'  '}</Text>
          <Button key="interruptor" label={v.activo ? 'Apagar' : 'Encender'} onPress={() => void cambiar($, !v.activo)} />
          <Button
            key="compactar"
            label="Compactar"
            onPress={() => void encolar($, { tipo: 'manual', instrucciones: CONSERVAR }).then(() => refrescar($)).catch(() => undefined)}
          />
          <Button key="nube" label="Nube" onPress={() => pulsarNube($, 'el panel', e.surface)} />
          <Button key="terminar" label="Terminar" onPress={() => pulsarTerminar($, 'el panel', preguntas(v.estado))} />
        </Box>
        <Text dimColor wrap="wrap">
          {[
            v.contextoPct !== null ? `Contexto ${v.contextoPct}%${v.tokens !== null ? ` (${Math.round(v.tokens / 1000)}k de ${Math.round((v.ventana ?? 0) / 1000)}k)` : ''}` : 'Contexto: sin cifras todavía',
            `umbral ${Math.round(config.umbralTokens / 1000)}k`,
            `${v.compactaciones} compactaciones`,
            v.pendiente ? 'compactación en cola' : '',
          ]
            .filter(Boolean)
            .join(' · ')}
        </Text>
        {v.pausa ? <Text bold wrap="wrap">En pausa: el motor descartó el «seguir». Escribe «sigue» para continuar.</Text> : null}
        {v.ultimaFase ? <Text dimColor wrap="wrap">Última fase: {v.ultimaFase}</Text> : null}
        <Text> </Text>
        {estado === null ? (
          <Text dimColor wrap="wrap">
            Sin archivo de estado todavía. La sesión lo escribe en ~/.claude/status/{sesion}.md al empezar a trabajar.
          </Text>
        ) : (
          <Box flexDirection="column">
            <Text bold wrap="wrap">{estado.meta || 'Sin objetivo escrito'}</Text>
            {esperando.length > 0 ? (
              <Box flexDirection="column">
                <Text> </Text>
                <Text bold>Esperando al titular</Text>
                {esperando.map((linea, i) => (
                  <Text key={`e${i}`} wrap="wrap">
                    {linea}
                  </Text>
                ))}
              </Box>
            ) : null}
            {autorizaciones.length > 0 ? (
              <Box flexDirection="column">
                <Text> </Text>
                <Text bold>Autorizado en esta sesión</Text>
                {autorizaciones.map((linea, i) => (
                  <Text key={`a${i}`} wrap="wrap">
                    {linea.startsWith(OPCION) ? linea : `• ${linea}`}
                  </Text>
                ))}
              </Box>
            ) : null}
            <Text> </Text>
            <Text bold>
              Pasos {hechosArriba}/{pasos.filter(paso => paso.nivel === 0).length}
            </Text>
            {visibles.map((paso, i) => (
              <Text key={`p${i}`} dimColor={paso.marca === 'x'} bold={paso.marca === '>'} wrap="truncate-end">
                {'  '.repeat(paso.nivel)}
                {MARCA[paso.marca]} {paso.texto}
              </Text>
            ))}
          </Box>
        )}
      </Box>
    )
  })
}
