// Contrato de lo que Antimxl guarda en $.state.

export type MarcaPaso = 'x' | '>' | '~' | ' '

export type PasoEstado = { nivel: number; marca: MarcaPaso; texto: string }

// Lo que el panel muestra del archivo de estado de status-pane (~/.claude/status/<sesión>.md).
// autorizaciones: las líneas de `# Authorized`. Opcional: los valores guardados por versiones
// anteriores (forma vista-1) no lo traen.
export type EstadoSesion = { meta: string; esperando: string[]; pasos: PasoEstado[]; autorizaciones?: string[] }

export type Vista = {
  activo: boolean
  autorizado: boolean
  motivo: string
  contextoPct: number | null
  tokens: number | null
  ventana: number | null
  compactaciones: number
  ultimaFase: string
  pendiente: string
  estado: EstadoSesion | null
  // El «seguir» que el motor descartó, guardado hasta que el titular escriba. Opcional: los valores
  // guardados por versiones anteriores (forma vista-1) no lo traen.
  pausa?: string
  // El copiloto encendido (con Antimxl activo). Opcional: las versiones anteriores no lo guardaban.
  copiloto?: boolean
}

export type TipoDeTarea = 'fase' | 'pregunta' | 'umbral' | 'manual'

// Una compactación en cola. Vive en $.state (no en una variable del módulo) para sobrevivir a la recarga
// del mod y, con lasts: 'transcript', a reanudar la sesión.
export type TareaPendiente = {
  tipo: TipoDeTarea
  instrucciones: string
  // Sólo al cerrar una fase: con qué mandar seguir cuando termine (o se abandone) la compactación.
  seguir?: { resumen: string; siguiente: string }
  // Prompts del titular que había al encolarla: si escribe algo después, ya conduce él y no se manda seguir.
  promptsAlEncolar: number
  // Cuándo se encoló (ms del reloj del motor): una tarea vieja se descarta al restaurar.
  encoladaEn: number
  // Cuándo se mandó /compact por comando (sesión headless/SDK); desde entonces se espera el evento session.compact.
  enviadaEn?: number
}

// La última compactación de la conversación principal que vio el hook session.compact (cualquier trigger salvo precompute).
export type UltimaCompactacion = { en: number; trigger: string }

// La cola de compactación y los contadores que deben sobrevivir a la recarga del mod.
export type Cola = { pendiente: TareaPendiente | null; promptsDelTitular: number; arranques: number; ultimaCompactacion?: UltimaCompactacion }

declare module 'claude-code' {
  interface PluginState {
    antimxl: { vista: Shaped<Vista>; cola: Shaped<Cola> }
  }
}
