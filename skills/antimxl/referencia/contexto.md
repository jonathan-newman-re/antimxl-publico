# Contexto y compactación

- **Umbral del motor**: con `CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000`, que pone `antimxl instalar` sin porcentaje, el motor compacta solo a unos 367 000 tokens y reusa el resumen que precalcula desde unos 304 000, así que no detiene el turno. De respaldo, el mod compacta al terminar un turno si el contexto pasa de 335 000 (`umbralTokens`).
- **Entre fases y antes de preguntar**: el mod sólo compacta si la conversación pasa de 250 000 tokens (`minimoTokensConversacion`). Si no, `mcp__antimxl__fase` responde con la cifra actual y el mínimo, y sigues en el mismo turno: no vuelvas a llamarla en fases cortas hasta que se acerque.
- **Al cerrar una fase con el contexto pesado**: el mod cierra el turno, compacta y te manda seguir. Si el motor está ocupado, reintenta cada pocos segundos; si en unos dos minutos no lo logra, te manda seguir sin compactar. Si nada te llega, el titular puede escribir «sigue».
- **Antes de preguntar**: deja el estado al día y termina el turno con la pregunta; el mod compacta al quedar en reposo y conserva la pregunta textual.
- **En la app de escritorio** (corre sobre el SDK: `session.start` llega con `isInteractive: false`) no existe `$.session.compact`: el mod manda `/compact <instrucciones>` con `$.command.run`, lo confirma con el evento `session.compact` (o con la caída de tokens) y, si no se confirma en 5 minutos, manda seguir sin compactar; el umbral del motor queda de respaldo.
- **A mano**: `/antimxl compactar` compacta en el siguiente reposo.
- **La cola** se guarda en el estado del plugin: sobrevive a que el mod se recargue o la sesión se reanude; si lleva más de 15 minutos en cola, se descarta.
- **Qué se conserva**: toda compactación del mod guarda textuales las autorizaciones explícitas del titular, las de su petición y las de `# Authorized`: qué acción, sobre qué y hasta dónde. Una autorización resumida («puede publicar») no vale; si no la encuentras textual, vuelve a pedirla.
- **Tras compactar**: lee el archivo de estado una vez antes de editarlo, y no releas lo que el resumen ya trae.
