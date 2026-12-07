# Formularios, altas y KYC

Cómo llenar un formulario con datos del titular o de sus empresas sin ir y venir. Necesita Cerrajero (`cerrajero`) y la CLI `antimxl`.

## Procedimiento

1. **Entidad.** `antimxl ficha` lista todas con su clave (`persona:<clave>`, `empresa:<clave>`) y cuánto tiene cada una. No vuelques `cerrajero ficha` para buscarla.
2. **Tipo.** `contacto` (cómo contactar: formulario de contacto, cuenta gratuita), `alta` (datos generales de la empresa o la persona: registro en una plataforma), `fiscal` (facturación, cuenta bancaria, constancia), `kyc` (identidad de personas, socios o beneficiarios, poderes). Un formulario de varios pasos mezcla tipos: pásalos juntos, separados por coma. Un alta de proveedor con datos fiscales y bancarios es `alta,fiscal`; abrir una cuenta de pagos, `alta,fiscal,kyc`.
3. **Cuadro.** `antimxl ficha <entidad> --tipo <tipo>[,<tipo>]` dice qué hay, qué falta, qué llaves y qué documentos, sin mostrar valores. Córrelo una vez, ya con `--preguntas`. El de `persona:<clave>` sólo si el formulario pide datos personales de quien firma o del contacto.
4. **Una sola tanda, antes de abrir el formulario.** `--preguntas` da las preguntas ya redactadas y la orden que guarda cada respuesta. Ponlas todas en `# Waiting on you`, con: las llaves que falten (el titular corre `cerrajero guardar …` ahí mismo, para que estén cuando llegues al campo), los documentos por confirmar, el enlace del formulario y la cuenta o invitación del portal si la petición no los trae, y la autorización de enviar si tampoco la trae. Mientras contesta, avanza con lo que no dependa de él.
5. **Llenar.** `cerrajero formulario <entidad>` da los valores no secretos: escríbelos tú, en todos los pasos que el formulario deje avanzar. Un campo que no esté en el cuadro: si es opcional, déjalo vacío; si es obligatorio, súmalo a la tanda.
6. **Secretos, al final y seguidos.** RFC, CURP, número de identificación, CLABE o cuenta, tarjeta, contraseña y fecha de nacimiento los pega el titular. Deja esos campos para el final, y entonces, uno tras otro: cursor en el campo y `cerrajero entregar <id> --motivo "<para qué y en qué sitio>"` (los id salen en `cerrajero formulario <entidad>`). Así el titular atiende una sola vez. Nunca leas el portapapeles.
7. **Documentos.** `antimxl documento <entidad>` lista todo el índice de esa entidad, también los tipos que el cuadro no pide. Uno «por confirmar» es una conjetura: pregunta antes de subirlo. Si el formulario pide un archivo que no está en el índice, súmalo a la tanda. Subir un archivo es enviar datos.
8. **Último clic.** Enviar, aceptar términos y crear la cuenta sólo si su petición de esta sesión lo nombra; si no, déjalo lleno y apúntalo en `# Waiting on you`. CAPTCHA y códigos de verificación son suyos.
9. **Guardar lo aprendido.** Cada dato que el titular dio o confirmó: `cerrajero ficha poner <entidad>.<campo> "<valor>"`. Cada documento: `antimxl documento <entidad> <tipo> "<ruta o enlace>"`. Al final, `antimxl ficha --guardar` deja el cuadro al día en `~/.antimxl/ficha-cuadro.md`.

## Qué pide cada formulario

Las columnas `contacto`, `alta`, `fiscal` y `kyc` son los tipos de `--tipo`. El campo es la ruta en la ficha: `cerrajero ficha <entidad>.<campo>` lo lee y `cerrajero ficha poner` lo guarda.

### Persona (`persona:<clave>`)

| Campo de la ficha | Lo piden | En el formulario suele llamarse |
| --- | --- | --- |
| `nombre_completo` | contacto, alta, fiscal, kyc | Nombre y apellidos, nombre legal |
| `correo_principal` (o un solo `correos`) | contacto, alta, fiscal, kyc | Correo, email |
| `telefono_principal` (o un solo `telefonos`) | contacto, alta, kyc | Teléfono, celular, con lada de país |
| `nacionalidad` | alta, kyc | Nacionalidad, ciudadanía |
| `pais_residencia` | alta, fiscal, kyc | País de residencia, residencia fiscal |
| `direcciones.residencia` (o `direcciones.particular`) | alta, fiscal, kyc | Domicilio, dirección particular |
| `ocupacion` | alta, kyc | Ocupación, puesto, actividad |
| `idioma_formularios` (o `idiomas`) | contacto | Idioma preferido |
| `zona_horaria` | contacto | Zona horaria |

Llaves: `identificacion` (pasaporte, INE o CURP) en kyc. Documentos: `identificacion` y `comprobante_domicilio` en kyc. La fecha de nacimiento es siempre una llave.

### Sociedad (`empresa:<clave>` con razón social y tipo de sociedad)

| Campo de la ficha | Lo piden | En el formulario suele llamarse |
| --- | --- | --- |
| `razon_social` | alta, fiscal, kyc | Razón social, nombre legal, legal entity name |
| `nombre_comercial` | contacto, alta | Nombre comercial, marca, DBA |
| `tipo_sociedad` | alta, kyc | Tipo de sociedad, entity type |
| `pais` | contacto, alta, fiscal, kyc | País de constitución |
| `fecha_constitucion` | alta, kyc | Fecha de constitución, incorporation date |
| `giro` | contacto, alta, kyc | Giro, actividad, industria |
| `sitio_web` (o `dominio`) | contacto, alta | Sitio web |
| `correo_principal` (o un solo `correos`) | contacto, alta, fiscal, kyc | Correo de contacto, de facturación |
| `telefono_principal` (o un solo `telefonos`) | contacto, alta, fiscal, kyc | Teléfono de la empresa |
| `direccion.domicilio_fiscal` (o `direccion.domicilio_registrado`) | alta, fiscal, kyc | Domicilio fiscal, registered address |
| `regimen_fiscal` | fiscal | Régimen fiscal |
| `representante_legal` | alta, fiscal, kyc | Representante legal, director |
| `quien_firma` | alta, kyc | Firmante autorizado, apoderado |
| `socios` | kyc | Socios, accionistas, beneficiarios finales (UBO) |

Llaves: `identificacion` (RFC, BN o equivalente) y `banco` (cuenta) en fiscal y kyc. Documentos: `acta_constitutiva`, `constancia_fiscal` y `comprobante_domicilio` en fiscal y kyc; `poder_representante` en kyc.

### Marca (`empresa:<clave>` sin sociedad propia)

| Campo de la ficha | Lo piden | En el formulario suele llamarse |
| --- | --- | --- |
| `nombre_comercial` | contacto, alta | Nombre, marca |
| `opera_bajo` (o `razon_social`) | alta, fiscal, kyc | Razón social: la sociedad que firma y factura |
| `giro` | contacto, alta | Giro, actividad |
| `sitio_web` (o `dominio`) | contacto, alta | Sitio web |
| `correo_principal` (o un solo `correos`) | contacto, alta, fiscal | Correo de contacto |
| `telefono_principal` (o un solo `telefonos`) | contacto, alta | Teléfono de contacto |

Lo fiscal, las llaves y los documentos de una marca son los de la sociedad de `opera_bajo`: corre también su cuadro.

## Decisiones que no necesitan pregunta

| Situación | Qué hacer |
| --- | --- |
| Hay varios correos o teléfonos y ninguno principal (el cuadro dice «elegir») | Pregunta una vez cuál y guárdalo en `correo_principal` o `telefono_principal` |
| El formulario pide el RFC, la CURP o el número fiscal | Es una llave aunque parezca dato público: lo pega el titular |
| La ficha y un documento se contradicen | No elijas: pregunta y guarda lo que confirme. Las dudas abiertas están en `cerrajero ficha _por_confirmar` |
| El dato no aplica (sin sitio web, sin nombre comercial) | Guarda «no aplica» para no volver a preguntarlo, y deja el campo vacío |
| Hay dos versiones de un documento | La que el titular confirmó; si ninguna, pregunta cuál. Si elige la anotada, `--confirmar`; si elige otra, anótala de nuevo con su ubicación |
| La ficha dice que un identificador está «en memoria» o en un archivo (`ids_en_memoria`) | No lo busques ni lo leas: es una llave. Pide al titular que la guarde con `cerrajero guardar` |
| El formulario pide una persona de contacto | El representante legal o quien firma; sus datos personales salen de `persona:<clave>` y sólo se piden los que el formulario exija |
| El sitio del formulario no está en el registro de plataformas | No importa: el preflight sólo verifica sesiones. Sigue en el navegador del titular |
| El preflight lista una plataforma que la tarea no usa | Ignórala: elige por palabras y puede sobrar alguna |
| Idioma, zona horaria, tratamiento | Lo que diga la ficha; si falta, lo que traiga el sitio. No lo preguntes |
| Un campo libre («cuéntanos de tu empresa») | Redáctalo tú con `giro`, `nombre_comercial` y `sitio_web`; el titular lo ve antes del último clic |

## Mantener la ficha al día

- `antimxl ficha` (todas) o `antimxl ficha <entidad>`: el cuadro. Con `--json`, para procesarlo.
- `antimxl ficha --preguntas [--tipo <tipo>]`: lo que falta, como cuestionario numerado para el titular, con la orden que guarda cada respuesta.
- `cerrajero ficha poner <entidad>.<campo> "<valor>"`: sólo con datos que el titular dio o confirmó en la sesión. Lo que dedujiste de un documento, un correo o una página no se guarda: va como pregunta.
- `antimxl documento <entidad> <tipo> "<ubicación>" [--nota "…"] [--por-confirmar]` anota dónde está un archivo; `--confirmar` cuando el titular valida el que estaba anotado; `--quitar` lo saca del índice (no borra el archivo). El índice vive en `~/.antimxl/documentos.json`.
- Las llaves las guarda sólo el titular: `cerrajero guardar …` le abre una ventana.
