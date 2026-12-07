// Equipos de confianza: los equipos donde el titular autorizó cambios sin preguntar (`antimxl confiar`).

const NOMBRE_DE_EQUIPO = /^[A-Za-z0-9][A-Za-z0-9._-]{0,59}$/
const HOST_SSH = /^[A-Za-z0-9._@][A-Za-z0-9._@-]{0,99}$/
const sinBarraFinal = (ruta: string) => ruta.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()

// Las etiquetas de los equipos de confianza que valen en esta sesión: este equipo, si el titular lo añadió
// (se reconoce por su nombre; si el entorno no lo da, por su carpeta personal), y los que se alcanzan por SSH.
// Lo que no tenga la forma esperada se descarta: estas etiquetas viajan en el prompt de sistema.
export function etiquetasDeConfianza(lista: unknown, nombre: string, carpeta: string): string[] {
  if (!Array.isArray(lista)) return []
  const etiquetas: string[] = []
  for (const d of lista) {
    if (!d || typeof d !== 'object') continue
    const { nombre: suNombre, casa: suCasa, ssh } = d as { nombre?: unknown; casa?: unknown; ssh?: unknown }
    if (typeof suNombre !== 'string' || !NOMBRE_DE_EQUIPO.test(suNombre)) continue
    if (ssh !== undefined) {
      if (typeof ssh === 'string' && HOST_SSH.test(ssh)) etiquetas.push(`${suNombre} (ssh ${ssh})`)
      continue
    }
    const esEste = nombre
      ? suNombre.toLowerCase() === nombre.toLowerCase()
      : carpeta !== '' && typeof suCasa === 'string' && sinBarraFinal(suCasa) === sinBarraFinal(carpeta)
    if (esEste) etiquetas.push(`este equipo (${suNombre})`)
  }
  return etiquetas.slice(0, 8)
}
