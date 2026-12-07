import { huellaDeCorreo } from './sha256'

// Quién puede usar Antimxl. La lista vive en `autorizados.json`, en la carpeta del plugin, como
// SHA-256 de cada correo (minúsculas, sin espacios), y se lee al iniciar cada sesión: así
// `antimxl autorizar` la cambia sin tocar código y las pruebas usan una lista propia.

// `abierto: true` (la copia pública que deja `antimxl exportar`): cualquier cuenta lo usa y la lista no cuenta.
export type ListaDeAutorizados = { huellas?: readonly unknown[]; abierto?: unknown }

const HUELLA = /^[0-9a-f]{64}$/

export function accesoAbierto(lista: ListaDeAutorizados | undefined): boolean {
  return lista?.abierto === true
}

export function huellasValidas(lista: ListaDeAutorizados | undefined): readonly string[] {
  return (lista?.huellas ?? []).filter((h): h is string => typeof h === 'string' && HUELLA.test(h))
}

export function esAutorizado(correo: string | undefined, huellas: readonly string[]): boolean {
  return correo !== undefined && correo.trim() !== '' && huellas.includes(huellaDeCorreo(correo))
}
