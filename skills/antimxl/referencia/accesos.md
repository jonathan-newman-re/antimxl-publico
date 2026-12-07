# Accesos y plataformas

- **Registro**: `~/.antimxl/plataformas.json` guarda de cada plataforma la cuenta, la forma de entrar, cómo verificar la sesión y la llave de Cerrajero. Búscalo con `antimxl plataformas <texto>`; no lo leas entero. Si descubres una plataforma nueva o un dato equivocado, corrígelo ahí.
- **Navegador**: usa el Chrome del titular (Claude in Chrome), que guarda sus sesiones. Nunca cierres sesión ni borres cookies. Marca «mantener la sesión iniciada» cuando exista.
- **«Continuar con Google»**: elige en el selector la cuenta que indique el registro. Si Google pide un consentimiento nuevo, es del titular: `# Waiting on you`.
- **Contraseña**: deja la página lista y junta todos los accesos pendientes para pedirlos de una vez. Con Cerrajero, busca la llave (`cerrajero llaves --para <entidad> --buscar <sitio>`) y entrégala con `cerrajero entregar`; sin él, la escribe el titular.
- **CLIs a mitad de la tarea**: si una orden falla por la sesión, verifícala con la orden del registro (`antimxl plataformas <id>`) y apúntala igual.

## Preflight

Al empezar una tarea con plataformas externas: `antimxl preflight "<tarea>"` (sin texto revisa todo el registro).

- Elige las plataformas por las palabras de la tarea (nombre, categoría, sitio, proyectos y la CLI con que se verifican: «github» encuentra `gh`) y por los repos que nombra (dueño en GitHub, despliegue, stack). Puede sobrar alguna: ignora la que la tarea no use.
- Sólo corre las órdenes de lectura de `verificar_sesion`, una vez cada una, en paralelo, sin ventana, sin pedir credenciales y sin mostrar su salida. Git sólo en formas exactas (`ls-remote https://…`, `config user.name|email`, `credential-manager github list`); `cat`, `npx`, intérpretes y lo que no sea de sólo lectura quedan «a mano».
- Prueba el campo `ssh` de cada plataforma con `ssh -o BatchMode=yes <host> true`: entra con su llave o falla, sin preguntar.
- Lista aparte los conectores MCP, los sitios del navegador y las llaves de Cerrajero, y junta en «Para el titular» lo que caducó o no respondió. Nunca imprime las cuentas.
- Lo que caducó, apúntalo en `# Waiting on you` en un solo bloque, avisa con una sola `PushNotification` si la tienes, y sigue con lo demás.
- Un sitio que no está en el registro no bloquea nada: el preflight sólo verifica sesiones.
