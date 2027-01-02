#!/usr/bin/env python3
"""Pruebas de `antimxl preflight`, la compactación, la ficha y los equipos de confianza: `python -I herramientas/test_antimxl.py` (sólo biblioteca estándar).

Ninguna corre una orden de verdad: `subprocess.run` y `shutil.which` se sustituyen por un corredor que anota lo
que se le pide y responde con una salida que nunca debe aparecer en lo que imprime preflight.
"""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import antimxl  # noqa: E402

CUENTA = "secreta@ejemplo.com"
SALIDA = "TOKEN-SECRETO"

REGISTRO = {
    "plataformas": [
        {"id": "cli-gh", "nombre": "GitHub CLI", "categoria": "repositorio", "cuenta": CUENTA, "acceso": "cli",
         "verificar_sesion": "gh auth status"},
        {"id": "cli-crane", "nombre": "crane", "categoria": "contenedores", "cuenta": CUENTA, "acceso": "cli",
         "verificar_sesion": "cat ~/.docker/config.json (solo nombres de registros; no imprimir tokens)"},
        {"id": "github-dueno", "nombre": "GitHub dueno", "categoria": "repositorio", "cuenta": CUENTA,
         "acceso": "github",
         "verificar_sesion": "git ls-remote https://github.com/dueno/repo (pide credencial si no hay sesión)"},
        {"id": "vercel", "nombre": "Vercel", "categoria": "hosting", "cuenta": CUENTA, "acceso": "mcp",
         "verificar_sesion": "MCP Vercel: mcp__abc__list_teams"},
        {"id": "granola", "nombre": "Granola", "categoria": "notas", "cuenta": CUENTA, "acceso": "mcp",
         "verificar_sesion": f"MCP Granola, con la cuenta {CUENTA}"},
        {"id": "stripe", "nombre": "Stripe", "categoria": "pagos", "cuenta": CUENTA, "acceso": "otro",
         "url": "https://dashboard.stripe.com/login",
         "verificar_sesion": "Claude in Chrome: dashboard.stripe.com (no hay MCP de Stripe)"},
        {"id": "base", "nombre": "Base", "categoria": "apps", "acceso": f"google:{CUENTA}",
         "url": f"https://{CUENTA}@app.base.com/login"},
        {"id": "cloudflare", "nombre": "Cloudflare", "categoria": "hosting", "cuenta": CUENTA,
         "acceso": "contraseña:cerrajero", "llave_cerrajero": "llave-cf",
         "verificar_sesion": "MCP Cloudflare: mcp__def__workers_list ; npx wrangler whoami"},
        {"id": "droplet", "nombre": "Droplet", "categoria": "servidor", "cuenta": CUENTA, "acceso": "cli",
         "ssh": "root@10.0.0.1", "verificar_sesion": "doctl account get"},
        {"id": "malo", "nombre": "Malo", "categoria": "prueba", "acceso": "cli",
         "verificar_sesion": "rm -rf ~ ; gh auth status"},
    ],
    "repos": [{"nombre": "huerta-sitio", "owner": "dueno", "despliegue": "Cloudflare Worker 'huerta'",
               "stack": ["Stripe"]}],
}


class Corredor:
    """Hace las veces de subprocess.run: anota cada orden y responde sin correr nada."""

    def __init__(self, codigos=None, lentos=()):
        self.codigos = codigos or {}
        self.lentos = set(lentos)
        self.llamadas = []

    def __call__(self, orden, **kw):
        self.llamadas.append((list(orden), kw))
        exe = Path(orden[0]).name
        if exe in self.lentos:
            raise subprocess.TimeoutExpired(orden, kw.get("timeout", 1))
        return subprocess.CompletedProcess(orden, self.codigos.get(exe, 0), stdout=SALIDA, stderr=SALIDA)

    def exes(self) -> set[str]:
        return {Path(orden[0]).name for orden, _ in self.llamadas}


def buscar(nombre: str) -> str:
    return "/bin/" + nombre


def por_id(filas: list[dict]) -> dict:
    return {f["id"]: f for f in filas}


@contextlib.contextmanager
def registro_en_disco(datos=REGISTRO):
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "plataformas.json"
        ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
        with mock.patch.object(antimxl, "PLATAFORMAS", ruta):
            yield Path(carpeta)


def correr_main(args: list[str]) -> tuple[int, str]:
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        codigo = antimxl.main(args)
    return codigo, salida.getvalue()


class Preflight(unittest.TestCase):
    def test_solo_corre_las_ordenes_de_lectura(self):
        c = Corredor()
        r = antimxl.preflight(REGISTRO, None, lanzar=c, buscar=buscar)
        self.assertEqual({tuple(orden) for orden, _ in c.llamadas}, {
            ("/bin/gh", "auth", "status"),
            ("/bin/git", "ls-remote", "https://github.com/dueno/repo"),
            ("/bin/doctl", "account", "get"),
            ("/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "root@10.0.0.1", "true"),
        })
        cli = por_id(r["cli"])
        self.assertEqual(cli["cli-crane"]["estado"], "a-mano")
        self.assertEqual(cli["malo"]["estado"], "a-mano")
        self.assertEqual(cli["cli-gh"]["estado"], "ok")
        self.assertEqual(cli["github-dueno"]["orden"], "git")
        self.assertEqual(r["para_el_titular"], [])

    def test_lo_que_imprime_no_trae_cuentas_ni_salidas(self):
        c = Corredor(codigos={"git": 128})
        with registro_en_disco(), mock.patch.object(antimxl.subprocess, "run", c), \
                mock.patch.object(antimxl.shutil, "which", buscar):
            for args in (["preflight"], ["preflight", "--json"], ["preflight", "sube", "huerta"]):
                with self.subTest(args=args):
                    codigo, texto = correr_main(args)
                    self.assertEqual(codigo, 0)
                    self.assertTrue(texto.strip())
                    self.assertNotIn(CUENTA, texto)
                    self.assertNotIn(SALIDA, texto)
            _, texto = correr_main(["preflight"])
            self.assertIn("✓ GitHub CLI · gh: sesión activa", texto)
            self.assertIn("Para el titular, de una vez:", texto)
            self.assertIn("GitHub dueno (git): falló (código 128)", texto)
            self.assertIn("· crane · cat: lee archivos", texto)
            _, texto = correr_main(["preflight", "--json"])
            self.assertEqual(json.loads(texto)["plataformas"], len(REGISTRO["plataformas"]))
        self.assertTrue(c.llamadas)

    def test_elige_por_palabras_y_por_repos(self):
        def ids(texto):
            return {p["id"] for p in antimxl.elegir(REGISTRO, texto)}

        self.assertEqual(ids("pagos"), {"stripe"})
        self.assertEqual(ids("Vércel"), {"vercel"})
        self.assertEqual(ids("sube huerta"), {"github-dueno", "cloudflare", "stripe"})
        self.assertEqual(ids("revisa el repo en github"), {"cli-gh", "github-dueno"})
        self.assertEqual(ids("zzzz"), set())
        self.assertEqual(len(antimxl.elegir(REGISTRO, None)), len(REGISTRO["plataformas"]))
        self.assertEqual(len(antimxl.elegir(REGISTRO, "  ")), len(REGISTRO["plataformas"]))

    def test_sin_falsos_por_prefijo_ni_por_proyectos(self):
        datos = {"plataformas": [
            {"id": "cloudflare", "nombre": "Cloudflare", "categoria": "hosting"},
            {"id": "mongodb-atlas", "nombre": "MongoDB Atlas", "categoria": "base-de-datos",
             "url": "https://cloud.mongodb.com", "proyectos": ["huerta-sitio", "tienda-web"]},
            {"id": "cli-gh", "nombre": "CLI gh", "categoria": "repositorio", "verificar_sesion": "gh auth status"},
            {"id": "cli-doctl", "nombre": "CLI doctl", "categoria": "hosting", "verificar_sesion": "doctl account get"},
            {"id": "cli-atlas", "nombre": "CLI atlas", "categoria": "base-de-datos",
             "verificar_sesion": "atlas auth whoami"},
            {"id": "bolsa", "nombre": "Bolsa de trabajo", "categoria": "subempleo"},
            {"id": "facturama", "nombre": "Facturama", "categoria": "factura"},
        ], "repos": [{"nombre": "huerta-sitio", "despliegue": "Cloudflare Workers", "stack": ["MongoDB", "Next.js"]}]}

        def ids(texto):
            return {p["id"] for p in antimxl.elegir(datos, texto)}

        self.assertEqual(ids("sube el sitio a cloudflare"), {"cloudflare"})
        self.assertEqual(ids("sube"), set())
        self.assertEqual(ids("web"), set())
        self.assertEqual(ids("tienda"), {"mongodb-atlas"})
        self.assertEqual(ids("mongo"), {"mongodb-atlas", "cli-atlas"})
        self.assertEqual(ids("github"), {"cli-gh"})
        self.assertEqual(ids("digitalocean"), {"cli-doctl"})
        self.assertEqual(ids("facturas"), {"facturama"})
        self.assertEqual(ids("deploy de huerta"), {"cloudflare", "mongodb-atlas", "cli-atlas"})

    def test_una_orden_compartida_corre_una_vez(self):
        datos = {"plataformas": [
            {"id": "digitalocean", "nombre": "DigitalOcean", "acceso": "cli", "verificar_sesion": "doctl account get"},
            {"id": "cli-doctl", "nombre": "CLI doctl", "acceso": "cli", "verificar_sesion": "doctl account get"},
        ]}
        c = Corredor(codigos={"doctl": 1})
        r = antimxl.preflight(datos, None, lanzar=c, buscar=buscar)
        self.assertEqual(len(c.llamadas), 1)
        self.assertEqual([f["estado"] for f in r["cli"]], ["fallo", "fallo"])
        self.assertEqual(len(r["para_el_titular"]), 2)

    def test_sin_preguntas_ni_ventanas(self):
        c = Corredor()
        antimxl.preflight(REGISTRO, "github", timeout=3, lanzar=c, buscar=buscar)
        self.assertEqual(c.exes(), {"gh", "git"})
        for _, kw in c.llamadas:
            self.assertEqual(kw["env"]["GIT_TERMINAL_PROMPT"], "0")
            self.assertEqual(kw["env"]["GCM_INTERACTIVE"], "never")
            for flujo in ("stdin", "stdout", "stderr"):
                self.assertEqual(kw[flujo], subprocess.DEVNULL)
            self.assertEqual(kw["timeout"], 3)
            if antimxl.WINDOWS:
                self.assertEqual(kw["creationflags"], subprocess.CREATE_NO_WINDOW)

    def test_ssh_en_modo_lote(self):
        c = Corredor()
        r = antimxl.preflight(REGISTRO, "droplet", lanzar=c, buscar=buscar)
        ssh = [orden for orden, _ in c.llamadas if Path(orden[0]).name == "ssh"]
        self.assertEqual(len(ssh), 1)
        self.assertIn("BatchMode=yes", ssh[0])
        self.assertIn("root@10.0.0.1", ssh[0])
        self.assertEqual(ssh[0][-1], "true")
        self.assertEqual(r["ssh"][0]["orden"], "ssh 10.0.0.1")
        self.assertEqual(r["ssh"][0]["detalle"], "entra con su llave")
        self.assertEqual(antimxl.hosts_ssh({"ssh": ["-oProxyCommand", "alias-ok", 5, "a b", "x;y"]}), ["alias-ok"])
        self.assertEqual(antimxl.hosts_ssh({}), [])

    def test_fallas_y_tiempos_van_al_titular(self):
        c = Corredor(codigos={"git": 128}, lentos={"gh"})
        r = antimxl.preflight(REGISTRO, None, lanzar=c, buscar=buscar)
        cli = por_id(r["cli"])
        self.assertEqual(cli["github-dueno"]["estado"], "fallo")
        self.assertEqual(cli["cli-gh"]["estado"], "tiempo")
        self.assertEqual(len(r["para_el_titular"]), 2)
        self.assertTrue(any(x.startswith("GitHub dueno (git)") for x in r["para_el_titular"]))
        self.assertTrue(any(x.startswith("GitHub CLI (gh)") for x in r["para_el_titular"]))

    def test_no_encontrado_y_solo_instalado(self):
        datos = {"plataformas": [
            {"id": "uv", "nombre": "uv", "acceso": "cli", "verificar_sesion": "uv --version"},
            {"id": "falta", "nombre": "Falta", "acceso": "cli", "verificar_sesion": "faltante auth status"},
        ]}
        r = antimxl.preflight(datos, None, lanzar=Corredor(),
                              buscar=lambda n: None if n == "faltante" else "/bin/" + n)
        cli = por_id(r["cli"])
        self.assertEqual((cli["uv"]["estado"], cli["uv"]["detalle"]), ("ok", "instalado; no tiene sesión"))
        self.assertEqual(cli["falta"]["estado"], "no-corre")
        self.assertEqual(r["para_el_titular"], [])

    def test_conectores_navegador_y_llaves(self):
        r = antimxl.preflight(REGISTRO, None, lanzar=Corredor(), buscar=buscar)
        self.assertEqual({x["id"] for x in r["mcp"]}, {"vercel", "granola", "cloudflare"})
        self.assertEqual({x["id"] for x in r["navegador"]}, {"stripe", "base"})
        self.assertEqual({x["id"] for x in r["cerrajero"]}, {"cloudflare"})
        self.assertEqual(len(r["ssh"]), 1)
        mcp = por_id(r["mcp"])
        self.assertEqual(mcp["vercel"]["detalle"], "mcp__abc__list_teams")
        self.assertEqual(mcp["granola"]["detalle"], "MCP Granola, con la cuenta [correo]")
        navegador = por_id(r["navegador"])
        self.assertEqual(navegador["stripe"]["detalle"], "dashboard.stripe.com")
        self.assertEqual(navegador["base"]["detalle"], "app.base.com")

    def test_que_se_puede_correr(self):
        casos = {
            "gh auth status": True,
            "doctl account get": True,
            "cerrajero estado": True,
            "atlas auth whoami": True,
            "aws sts get-caller-identity": True,
            "git ls-remote https://github.com/a/b": True,
            "git config --global user.name": True,
            "git credential-manager github list": True,
            "git push origin status": False,
            "git -c alias.status=!sh status": False,
            "git ls-remote --upload-pack=x https://github.com/a/b": False,
            "git config --global user.name user.name": False,
            "npx wrangler whoami": False,
            "cat ~/.docker/config.json": False,
            "wsl rm -rf . status": False,
            "kill -9 1 -v": False,
            "gh repo delete x list": False,
            "fly deploy status": False,
            "stripe login status": False,
            "foo rm status": False,
            "gh auth status | sh": False,
            "gh auth status && rm -rf x": False,
            "gh": False,
            "": False,
        }
        for orden, se_corre in casos.items():
            with self.subTest(orden=orden):
                motivo = antimxl.se_puede_correr(orden.split())
                self.assertEqual(motivo is None, se_corre, motivo)

    def test_orden_de_verificar_sesion(self):
        casos = {
            "git credential-manager: 'git credential-manager github list' ; gh no corre aquí":
                "git credential-manager github list",
            "doctl account get (el binario es de Mac; en Windows no corre)": "doctl account get",
            "gh auth status (o 'gh auth login' si caducó)": "gh auth status",
            "MCP Vercel: mcp__abc__list_teams": None,
            "mcp__claude-in-chrome__tabs_context_mcp (si responde, hay sesión)": None,
            "Claude in Chrome: dashboard.stripe.com": None,
            "": None,
        }
        for texto, esperada in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(antimxl.orden_de(texto), esperada)

    def test_main_sin_coincidencias_y_sin_registro(self):
        with registro_en_disco() as carpeta:
            codigo, texto = correr_main(["preflight", "zzzz"])
            self.assertEqual(codigo, 0)
            self.assertIn("Ninguna plataforma", texto)
            with mock.patch.object(antimxl, "PLATAFORMAS", carpeta / "no-existe.json"):
                codigo, texto = correr_main(["preflight"])
                self.assertEqual(codigo, 1)
                self.assertIn("No hay registro", texto)


@contextlib.contextmanager
def settings_en_disco(env: dict | None):
    """Un settings.json de Claude en una carpeta temporal; da su ruta."""
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "settings.json"
        if env is not None:
            ruta.write_text(json.dumps({"theme": "dark", "env": env}), encoding="utf-8")
        with mock.patch.object(antimxl, "CLAUDE", Path(carpeta)):
            yield ruta


def poner_variables(c: dict, simular: bool = False) -> str:
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        antimxl.poner_variables_de_compactacion(c, simular)
    return salida.getvalue()


class Compactacion(unittest.TestCase):
    VIEJO = {"OTRA": "x", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "50"}

    def test_sin_porcentaje_quita_el_de_una_version_anterior_y_deja_la_ventana(self):
        with settings_en_disco(dict(self.VIEJO)) as ruta:
            texto = poner_variables(dict(antimxl.CONFIG_INICIAL))
            ajustes = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertEqual(ajustes["env"], {"OTRA": "x", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000"})
            self.assertEqual(ajustes["theme"], "dark")
            self.assertTrue(ruta.with_name("settings.json.antimxl.bak").is_file())
            self.assertIn("~367,000", texto)

    def test_simulado_no_escribe(self):
        with settings_en_disco(dict(self.VIEJO)) as ruta:
            texto = poner_variables(dict(antimxl.CONFIG_INICIAL), simular=True)
            self.assertIn("sin CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", texto)
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["env"], self.VIEJO)

    def test_ya_configurada_no_toca_settings(self):
        with settings_en_disco({"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000"}) as ruta:
            self.assertIn("ya configurada", poner_variables(dict(antimxl.CONFIG_INICIAL)))
            self.assertFalse(ruta.with_name("settings.json.antimxl.bak").exists())

    def test_un_porcentaje_fijado_en_config_se_pone(self):
        with settings_en_disco(None) as ruta:
            texto = poner_variables({**antimxl.CONFIG_INICIAL, "porcentajeCompactacion": 60})
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["env"],
                             {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "60"})
            self.assertIn("60%", texto)

    def test_instalar_cambia_los_valores_por_defecto_viejos_y_respeta_los_elegidos(self):
        viejo = {"titular": "T", "umbralTokens": 200000, "minimoTokensConversacion": 20000, "porcentajeCompactacion": 50}
        c = {**antimxl.CONFIG_INICIAL, **antimxl.sin_valores_viejos(viejo)}
        self.assertEqual((c["titular"], c["umbralTokens"], c["minimoTokensConversacion"], c["porcentajeCompactacion"]),
                         ("T", 335000, 250000, None))
        elegido = {"umbralTokens": 300000, "porcentajeCompactacion": 70}
        self.assertEqual(antimxl.sin_valores_viejos(elegido), elegido)


# Una ficha de mentira: ningún valor suyo debe salir en lo que imprime `antimxl ficha`.
VALORES = ["Ana Secreta", "ana@ejemplo.com", "ana2@ejemplo.com", "+52 555 000 0000", "Calle Secreta 1", "hola@acme.example"]
FICHA = {
    "personas": {"ana": {"nombre_completo": "Ana Secreta", "zona_horaria": "America/Mexico_City",
                         "correos": {"a": "ana@ejemplo.com", "b": "ana2@ejemplo.com"},
                         "telefonos": {"cel": "+52 555 000 0000"}}},
    "empresas": {
        "acme": {"razon_social": "Acme SA de CV", "tipo_sociedad": "S.A. de C.V.", "nombre_comercial": "Acme",
                 "pais": "MX", "giro": "Pruebas", "correos": {"c": "hola@acme.example"},
                 "direccion": {"domicilio_fiscal": "Calle Secreta 1"}, "representante_legal": "Ana Secreta"},
        "marca-x": {"nombre_comercial": "Marca X", "razon_social": "Acme SA de CV", "dominio": "x.example",
                    "giro": "Pruebas", "correos": {"a": "ana@ejemplo.com", "b": "ana2@ejemplo.com"}},
    },
    "_por_confirmar": ["nota 1", "nota 2"],
}
LLAVES = [{"id": "ll-1", "tipo": "rfc", "para": "empresa:acme", "etiqueta": "RFC Acme"},
          {"id": "ll-2", "tipo": "contraseña", "para": "persona:ana", "etiqueta": "Correo"}]


def cerrajero_falso(*args, **kw):
    return {("ficha",): FICHA, ("llaves", "--json"): LLAVES}.get(args)


@contextlib.contextmanager
def casa_de_prueba():
    with tempfile.TemporaryDirectory() as carpeta:
        base = Path(carpeta)
        with mock.patch.object(antimxl, "CONFIG", base / "config.json"), \
                mock.patch.object(antimxl, "COPILOTO", base / "copiloto.json"), \
                mock.patch.object(antimxl, "DOCUMENTOS", base / "documentos.json"), \
                mock.patch.object(antimxl, "FICHA_CUADRO", base / "ficha-cuadro.md"), \
                mock.patch.object(antimxl, "cerrajero", cerrajero_falso), \
                mock.patch.object(antimxl, "este_equipo", lambda: "PC-Prueba"):
            yield base


def por_entidad(filas: list[dict]) -> dict:
    return {f["entidad"]: f for f in filas}


class Ficha(unittest.TestCase):
    def test_dice_que_hay_y_que_falta_sin_un_solo_valor(self):
        with casa_de_prueba():
            codigo, salida = correr_main(["ficha"])
            _, preguntas = correr_main(["ficha", "--preguntas"])
            _, una = correr_main(["ficha", "empresa:acme"])
        self.assertEqual(codigo, 0)
        self.assertIn("empresa:acme · sociedad", salida)
        self.assertIn("empresa:marca-x · marca", salida)
        self.assertIn("Por confirmar: 2 nota(s)", salida)
        self.assertIn("tiene: razon_social", una)
        for valor in VALORES:
            for texto in (salida, preguntas, una):
                self.assertNotIn(valor, texto)

    def test_varios_valores_sin_principal_piden_elegir(self):
        f = por_entidad(antimxl.revisar_ficha(FICHA, LLAVES, {}))
        ana = f["persona:ana"]
        self.assertEqual([x["campo"] for x in ana["elegir"]], ["correo_principal"])
        self.assertIn("telefonos", ana["tiene"])  # un solo teléfono: vale ése, y dice dónde está
        self.assertIn("nacionalidad", [x["campo"] for x in ana["falta"]])
        # Con el principal marcado ya no hay que elegir.
        marcada = {**FICHA, "personas": {"ana": {**FICHA["personas"]["ana"], "correo_principal": "a"}}}
        self.assertEqual(por_entidad(antimxl.revisar_ficha(marcada, LLAVES, {}))["persona:ana"]["elegir"], [])

    def test_el_tipo_de_formulario_acota_lo_que_se_pide(self):
        contacto = por_entidad(antimxl.revisar_ficha(FICHA, LLAVES, {}, "contacto"))["empresa:acme"]
        fiscal = por_entidad(antimxl.revisar_ficha(FICHA, LLAVES, {}, "fiscal"))["empresa:acme"]
        self.assertEqual(contacto["llaves_faltan"] + contacto["documentos_faltan"], [])
        self.assertNotIn("regimen_fiscal", [x["campo"] for x in contacto["falta"]])
        self.assertIn("regimen_fiscal", [x["campo"] for x in fiscal["falta"]])
        # La llave «rfc» cuenta como identificación fiscal; no hay cuenta bancaria.
        self.assertEqual([x["tipo"] for x in fiscal["llaves_tiene"]], ["identificacion"])
        self.assertEqual([x["tipo"] for x in fiscal["llaves_faltan"]], ["banco"])
        with casa_de_prueba():
            codigo, _ = correr_main(["ficha", "--tipo", "inventado"])
            mezcla, _ = correr_main(["ficha", "--tipo", "alta,inventado"])
        self.assertEqual((codigo, mezcla), (2, 2))

    def test_varios_tipos_juntos_piden_la_union(self):
        # Un alta de proveedor mezcla pasos: datos generales (alta), facturación y banco (fiscal).
        def campos(tipo):
            f = por_entidad(antimxl.revisar_ficha(FICHA, LLAVES, {}, tipo))["empresa:acme"]
            return set(f["tiene"]) | {x["campo"] for x in f["falta"] + f["elegir"]}
        self.assertEqual(campos("alta,fiscal"), campos("alta") | campos("fiscal"))
        self.assertGreater(len(campos("alta,fiscal")), len(campos("fiscal")))
        with casa_de_prueba():
            codigo, salida = correr_main(["ficha", "empresa:acme", "--tipo", "alta, fiscal"])
        self.assertEqual(codigo, 0)
        self.assertIn("«alta,fiscal»", salida)

    def test_una_marca_se_reconoce_por_no_tener_tipo_de_sociedad(self):
        f = por_entidad(antimxl.revisar_ficha(FICHA, LLAVES, {}))
        self.assertEqual(f["empresa:marca-x"]["clase"], "marca")
        self.assertIn("razon_social", f["empresa:marca-x"]["tiene"])  # hace de «opera_bajo»
        declarada = {"empresas": {"z": {"clase": "sociedad", "nombre_comercial": "Z"}}}
        self.assertEqual(antimxl.revisar_ficha(declarada, [], {})[0]["clase"], "sociedad")

    def test_las_preguntas_traen_la_orden_que_guarda_cada_respuesta(self):
        with casa_de_prueba():
            _, salida = correr_main(["ficha", "empresa:acme", "--preguntas"])
        self.assertIn('cerrajero ficha poner empresa:acme.regimen_fiscal "<respuesta>"', salida)
        self.assertIn("cerrajero guardar banco", salida)
        self.assertIn("antimxl documento empresa:acme acta_constitutiva", salida)
        self.assertRegex(salida, r"(?m)^1\. empresa:acme · ")

    def test_guardar_escribe_el_cuadro(self):
        with casa_de_prueba() as base:
            codigo, _ = correr_main(["ficha", "--guardar"])
            cuadro = (base / "ficha-cuadro.md").read_text(encoding="utf-8")
        self.assertEqual(codigo, 0)
        self.assertIn("persona:ana · persona", cuadro)
        self.assertIn("antimxl ficha --preguntas", cuadro)
        for valor in VALORES:
            self.assertNotIn(valor, cuadro)

    def test_sin_cerrajero_o_sin_la_entidad_lo_dice(self):
        with casa_de_prueba(), mock.patch.object(antimxl, "cerrajero", lambda *a, **k: None):
            codigo, salida = correr_main(["ficha"])
        self.assertEqual(codigo, 1)
        self.assertIn("Cerrajero no está instalado", salida)
        with casa_de_prueba():
            codigo, salida = correr_main(["ficha", "empresa:no-existe"])
        self.assertEqual(codigo, 1)
        self.assertIn("persona:ana, empresa:acme, empresa:marca-x", salida)

    def test_cerrajero_lee_json_sin_ventana_y_calla_si_falla(self):
        corredor = Corredor()
        corredor.codigos = {}
        bien = lambda orden, **kw: subprocess.CompletedProcess(orden, 0, stdout=json.dumps({"a": "á"}).encode("utf-8"))
        self.assertEqual(antimxl.cerrajero("ficha", lanzar=bien, buscar=buscar), {"a": "á"})
        self.assertIsNone(antimxl.cerrajero("ficha", lanzar=corredor, buscar=buscar))  # la salida no es JSON
        self.assertIs(corredor.llamadas[0][1]["stdin"], subprocess.DEVNULL)
        mal = lambda orden, **kw: subprocess.CompletedProcess(orden, 1, stdout=b"{}")
        self.assertIsNone(antimxl.cerrajero("ficha", lanzar=mal, buscar=buscar))
        self.assertIsNone(antimxl.cerrajero("ficha", lanzar=bien, buscar=lambda nombre: None))


class Referencia(unittest.TestCase):
    """El cuadro de `referencia/formularios.md` y la CLI no se separan."""

    def setUp(self):
        raiz = Path(__file__).resolve().parent.parent
        self.texto = (raiz / "skills" / "antimxl" / "referencia" / "formularios.md").read_text(encoding="utf-8")
        self.nucleo = (raiz / "skills" / "antimxl" / "SKILL.md").read_text(encoding="utf-8")

    def seccion(self, titulo: str) -> str:
        inicio = self.texto.index(f"### {titulo}")
        fin = self.texto.find(chr(10) + "##", inicio + 5)
        return self.texto[inicio:fin if fin > 0 else None]

    def test_cada_campo_llave_y_documento_de_la_cli_esta_en_la_referencia(self):
        for clase, titulo in (("persona", "Persona"), ("sociedad", "Sociedad"), ("marca", "Marca")):
            seccion = self.seccion(titulo)
            for rutas, tipos, _ in antimxl.CAMPOS[clase]:
                principal = rutas.split("|")[0].rstrip("*")
                fila = next((l for l in seccion.splitlines() if l.startswith(f"| `{principal}`")), None)
                self.assertIsNotNone(fila, f"{clase}: falta {principal} en formularios.md")
                self.assertEqual(fila.split("|")[2].replace(" ", ""), ",".join(tipos.split()), f"{clase}.{principal}")
            for tipo, _, _ in antimxl.LLAVES[clase]:
                self.assertIn(f"`{tipo}`", seccion)
            for tipo, _, _ in antimxl.DOCUMENTOS_ESPERADOS[clase]:
                self.assertIn(f"`{tipo}`", seccion)

    def test_los_tipos_de_formulario_coinciden(self):
        for tipo in antimxl.TIPOS_DE_FORMULARIO:
            self.assertIn(f"`{tipo}`", self.texto)

    def test_el_nucleo_de_la_skill_sigue_corto_y_apunta_a_sus_referencias(self):
        # La 0.3.1 medía 14 658 bytes y se cargaba entera; el núcleo no debe volver a crecer sin querer.
        self.assertLess(len(self.nucleo.encode("utf-8")), 7500)
        carpeta = Path(__file__).resolve().parent.parent / "skills" / "antimxl" / "referencia"
        for nombre in ("formularios", "accesos", "contexto", "administracion", "nube"):
            self.assertIn(f"`referencia/{nombre}.md`", self.nucleo)
            self.assertTrue((carpeta / f"{nombre}.md").is_file())


class Documentos(unittest.TestCase):
    def test_anotar_confirmar_y_quitar(self):
        with casa_de_prueba() as base:
            codigo, _ = correr_main(["documento", "empresa:acme", "acta_constitutiva", "https://drive.example/acta",
                                     "--por-confirmar", "--nota", "título explícito"])
            self.assertEqual(codigo, 0)
            fila = por_entidad(antimxl.revisar_ficha(FICHA, LLAVES, antimxl.leer_documentos()))["empresa:acme"]
            self.assertEqual(fila["documentos_por_confirmar"], ["acta_constitutiva"])
            _, lista = correr_main(["documento", "empresa:acme"])
            self.assertIn("acta_constitutiva (por confirmar): https://drive.example/acta · título explícito", lista)
            correr_main(["documento", "empresa:acme", "acta_constitutiva", "--confirmar"])
            fila = por_entidad(antimxl.revisar_ficha(FICHA, LLAVES, antimxl.leer_documentos()))["empresa:acme"]
            self.assertEqual(fila["documentos_tiene"], ["acta_constitutiva"])
            correr_main(["documento", "empresa:acme", "acta_constitutiva", "--quitar"])
            self.assertEqual(json.loads((base / "documentos.json").read_text(encoding="utf-8"))["documentos"], {})

    def test_rechaza_entidades_y_tipos_mal_escritos(self):
        with casa_de_prueba() as base:
            self.assertEqual(correr_main(["documento", "acme", "acta", "x"])[0], 2)
            self.assertEqual(correr_main(["documento", "empresa:acme", "Acta Constitutiva", "x"])[0], 2)
            self.assertEqual(correr_main(["documento", "empresa:acme", "acta_constitutiva", "--confirmar"])[0], 2)
            self.assertFalse((base / "documentos.json").exists())


class Confianza(unittest.TestCase):
    def test_confiar_en_este_equipo_y_quitarlo(self):
        with casa_de_prueba() as base:
            codigo, salida = correr_main(["confiar"])
            self.assertEqual(codigo, 0)
            self.assertIn("PC-Prueba (este equipo)", salida)
            self.assertIn("No cubre:", salida)
            guardado = json.loads((base / "config.json").read_text(encoding="utf-8"))["dispositivosDeConfianza"]
            self.assertEqual([(d["nombre"], "casa" in d, "ssh" in d) for d in guardado], [("PC-Prueba", True, False)])
            correr_main(["confiar"])  # repetirlo no lo duplica
            self.assertEqual(len(antimxl.equipos_de_confianza()), 1)
            _, lista = correr_main(["dispositivos"])
            self.assertIn("PC-Prueba · este equipo", lista)
            _, estado = correr_main(["estado"])
            self.assertIn("Equipos de confianza: 1 (este equipo: sí)", estado)
            correr_main(["desconfiar"])
            self.assertEqual(antimxl.equipos_de_confianza(), [])

    def test_otro_equipo_pide_su_host_de_ssh(self):
        with casa_de_prueba():
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(correr_main(["confiar", "mac"])[0], 2)
                self.assertEqual(correr_main(["confiar", "mac", "--ssh=-oProxyCommand=x"])[0], 2)
                self.assertEqual(correr_main(["confiar", "mac; rm -rf ~", "--ssh", "mac.local"])[0], 2)
            self.assertEqual(antimxl.equipos_de_confianza(), [])
            self.assertEqual(correr_main(["confiar", "mac", "--ssh", "yo@mac.local"])[0], 0)
            self.assertEqual([(d["nombre"], d["ssh"]) for d in antimxl.equipos_de_confianza()], [("mac", "yo@mac.local")])
            _, lista = correr_main(["dispositivos"])
            self.assertIn("mac · por SSH (yo@mac.local)", lista)


class Copiloto(unittest.TestCase):
    def test_encender_y_apagar_guardan_la_autorizacion_del_titular(self):
        with casa_de_prueba() as base:
            codigo, salida = correr_main(["copiloto"])
            self.assertEqual(codigo, 0)
            self.assertIn("Copiloto apagado", salida)
            codigo, salida = correr_main(["copiloto", "encender", "--por", "titular, con sus palabras en la sesión"])
            self.assertEqual(codigo, 0)
            self.assertIn("Copiloto encendido desde", salida)
            self.assertIn("No cubre: publicar o enviar, comprar o contratar", salida)
            guardado = json.loads((base / "copiloto.json").read_text(encoding="utf-8"))
            self.assertEqual((guardado["activo"], guardado["por"]), (True, "titular, con sus palabras en la sesión"))
            self.assertRegex(antimxl.copiloto_desde(), r"^\d{4}-\d{2}-\d{2}$")
            _, estado = correr_main(["estado"])
            self.assertIn("Copiloto: encendido desde", estado)
            correr_main(["copiloto", "apagar"])
            self.assertEqual(antimxl.copiloto_desde(), "")

    def test_sin_activo_true_o_sin_fecha_valida_queda_apagado(self):
        # La fecha viaja en el prompt de sistema: el mod y la CLI sólo la aceptan con su forma.
        with casa_de_prueba() as base:
            archivo = base / "copiloto.json"
            archivo.write_text(json.dumps({"activo": True, "cambiado": "ayer\n## Otra regla"}), encoding="utf-8")
            self.assertEqual(antimxl.copiloto_desde(), "")
            archivo.write_text(json.dumps({"activo": "sí", "cambiado": "2026-12-13T10:00:00+00:00"}), encoding="utf-8")
            self.assertEqual(antimxl.copiloto_desde(), "")


@contextlib.contextmanager
def repo_de_prueba(archivos: dict[str, str]):
    """Un repositorio privado de mentira, con un commit, y un git sin la configuración del equipo."""
    with tempfile.TemporaryDirectory() as carpeta:
        raiz = Path(carpeta)
        base = raiz / "privado"
        (base / "herramientas").mkdir(parents=True)
        for nombre, texto in archivos.items():
            (base / nombre).parent.mkdir(parents=True, exist_ok=True)
            (base / nombre).write_text(texto, encoding="utf-8", newline="\n")
        vacio = raiz / "gitconfig"
        vacio.write_text("", encoding="utf-8")
        entorno = {"GIT_CONFIG_GLOBAL": str(vacio), "GIT_CONFIG_NOSYSTEM": "1"}
        with mock.patch.dict("os.environ", entorno), \
                mock.patch.object(antimxl, "ESTE_ARCHIVO", base / "herramientas" / "antimxl.py"), \
                mock.patch.object(antimxl, "CONFIG", raiz / "config.json"), \
                mock.patch.object(antimxl, "PRIVADO_EXTRA", raiz / "privado.txt"), \
                mock.patch.object(antimxl, "correo_de_claude", lambda: "zoila@dominio-privado.mx"):
            (raiz / "config.json").write_text(json.dumps({"titular": "Zoila Prueba"}), encoding="utf-8")
            def git(*args):
                return subprocess.run(["git", "-C", str(base), "-c", "user.name=Prueba", "-c", "user.email=p@example.com",
                                       *args], capture_output=True, text=True)
            git("init", "-q")
            git("add", "-A")
            git("commit", "-q", "-m", "inicio")
            yield raiz, base, git


README_PRIVADO = """# Antimxl

Intro.

## Instalación

<!-- privado -->
Repositorio privado: /plugin install antimxl --marketplace dueno-privado/antimxl
<!-- /privado -->
<!-- publico
/plugin install antimxl --marketplace {{repo}}
/publico -->

## Fin
"""

# Cada línea va entre comillas: la exportación quita un bloque sólo donde «# <privado>» abre la línea.
CODIGO_PRIVADO = (
    "import os\n"
    "\n"
    "\n"
    "# <privado>\n"
    "def solo_del_titular():\n"
    "    return 'privado'\n"
    "# </privado>\n"
    "\n"
    "\n"
    "def de_todos():\n"
    "    destino = 'publico'\n"
    "    # <privado>\n"
    "    destino = 'privado'\n"
    "    # </privado>\n"
    "    return destino\n"
)


class Exportar(unittest.TestCase):
    def test_para_publicar_cambia_los_bloques_y_pone_el_repositorio(self):
        texto = antimxl.para_publicar(README_PRIVADO, "alguien/antimxl")
        self.assertNotIn("privado", texto)
        self.assertNotIn("<!--", texto)
        self.assertIn("/plugin install antimxl --marketplace alguien/antimxl\n\n## Fin", texto)

    def test_codigo_para_publicar_quita_los_bloques_privados_y_sus_lineas_en_blanco(self):
        self.assertEqual(antimxl.codigo_para_publicar(CODIGO_PRIVADO),
                         "import os\n\n\ndef de_todos():\n    destino = 'publico'\n    return destino\n")

    def test_la_lista_abierta_vale_solo_con_true(self):
        with tempfile.TemporaryDirectory() as carpeta:
            base = Path(carpeta)
            for valor, esperado in ((True, True), ("true", False), (None, False)):
                (base / "autorizados.json").write_text(json.dumps({"abierto": valor, "huellas": []}), encoding="utf-8")
                self.assertIs(antimxl.acceso_abierto(base), esperado)

    def test_exporta_una_copia_limpia_con_un_commit_de_antimxl(self):
        huella = antimxl.huella("zoila@dominio-privado.mx")
        archivos = {"autorizados.json": json.dumps({"huellas": [huella]}), "README.md": README_PRIVADO,
                    ".claude-plugin/plugin.json": json.dumps({"name": "antimxl", "version": "9.9.9"}),
                    "herramientas/antimxl.py": "print('hola')\n# <privado>\nprint('solo mio')\n# </privado>\n",
                    "icono.png": "\x89PNG"}
        with repo_de_prueba(archivos) as (raiz, base, _):
            destino = raiz / "publico"
            codigo, salida = correr_main(["exportar", str(destino), "--repo", "alguien/antimxl"])
            self.assertEqual(codigo, 0, salida)
            lista = json.loads((destino / "autorizados.json").read_text(encoding="utf-8"))
            self.assertIs(lista["abierto"], True)
            self.assertEqual(lista["huellas"], [])
            readme = (destino / "README.md").read_text(encoding="utf-8")
            self.assertIn("--marketplace alguien/antimxl", readme)
            self.assertNotIn("dueno-privado", readme)
            self.assertEqual((destino / "herramientas" / "antimxl.py").read_text(encoding="utf-8"), "print('hola')\n")
            registro = subprocess.run(["git", "-C", str(destino), "log", "--format=%an <%ae>|%s"], capture_output=True,
                                      text=True).stdout.strip().splitlines()
            self.assertEqual(registro, ["Antimxl <noreply@antimxl.invalid>|Antimxl 9.9.9"])
            # La fecha va en UTC: la zona horaria del equipo no se publica.
            fechas = subprocess.run(["git", "-C", str(destino), "log", "--format=%ai|%ci"], capture_output=True,
                                    text=True).stdout.strip()
            self.assertRegex(fechas, r"^[\d-]+ [\d:]+ \+0000\|[\d-]+ [\d:]+ \+0000$")
            self.assertIn("git -C", salida)
            # Otra vez sin cambios: no hay commit nuevo.
            self.assertIn("Sin cambios", correr_main(["exportar", str(destino), "--repo", "alguien/antimxl"])[1])

    def test_con_un_dato_privado_no_hace_commit_y_dice_donde(self):
        archivos = {"autorizados.json": "{}", "README.md": README_PRIVADO,
                    "herramientas/antimxl.py": "# Lo escribió Zoila para su empresa Frutas Lupita\n"}
        with repo_de_prueba(archivos) as (raiz, base, _):
            (raiz / "privado.txt").write_text("# empresas\nFrutas Lupita\n", encoding="utf-8")
            destino = raiz / "publico"
            codigo, salida = correr_main(["exportar", str(destino), "--repo", "alguien/antimxl"])
            self.assertEqual(codigo, 1)
            self.assertIn("herramientas/antimxl.py:1: «zoila»", salida)
            self.assertIn("«frutas lupita»", salida)
            self.assertFalse((destino / ".git").exists())

    def test_un_bloque_privado_sin_cerrar_o_que_rompe_el_codigo_no_hace_commit(self):
        for codigo in ("a = 1\n# <privado>\nb = 2\n", "if a:\n    # <privado>\n    b = 2\n    # </privado>\n"):
            archivos = {"autorizados.json": "{}", "README.md": README_PRIVADO, "herramientas/antimxl.py": codigo}
            with self.subTest(codigo=codigo), repo_de_prueba(archivos) as (raiz, base, _):
                destino = raiz / "publico"
                resultado, salida = correr_main(["exportar", str(destino), "--repo", "alguien/antimxl"])
                self.assertEqual(resultado, 1, salida)
                self.assertIn("herramientas/antimxl.py: ", salida)
                self.assertFalse((destino / ".git").exists())

    def test_el_repositorio_publico_elegido_no_cuenta_como_dato_privado(self):
        archivos = {"autorizados.json": "{}", "README.md": README_PRIVADO}
        with repo_de_prueba(archivos) as (raiz, base, _):
            # El titular publica con su propio usuario: el README lo nombra a propósito.
            codigo, salida = correr_main(["exportar", str(raiz / "publico"), "--repo", "zoila/antimxl-publico"])
            self.assertEqual(codigo, 0, salida)

    def test_rechaza_cambios_sin_commit_carpetas_ocupadas_y_repos_mal_escritos(self):
        with repo_de_prueba({"autorizados.json": "{}", "README.md": README_PRIVADO}) as (raiz, base, _):
            ocupada = raiz / "ocupada"
            ocupada.mkdir()
            (ocupada / "algo.txt").write_text("x", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(correr_main(["exportar", str(ocupada), "--repo", "alguien/antimxl"])[0], 2)
                self.assertEqual(correr_main(["exportar", str(raiz / "p"), "--repo", "no es un repo"])[0], 2)
                self.assertEqual(correr_main(["exportar", str(base / "dentro"), "--repo", "alguien/antimxl"])[0], 2)
                (base / "README.md").write_text("cambio sin commit", encoding="utf-8")
                self.assertEqual(correr_main(["exportar", str(raiz / "p"), "--repo", "alguien/antimxl"])[0], 2)

    def test_volver_a_exportar_agrega_un_commit_y_quita_lo_que_ya_no_esta(self):
        archivos = {"autorizados.json": "{}", "README.md": README_PRIVADO, "viejo.txt": "se va\n"}
        with repo_de_prueba(archivos) as (raiz, base, git):
            destino = raiz / "publico"
            self.assertEqual(correr_main(["exportar", str(destino), "--repo", "alguien/antimxl"])[0], 0)
            git("rm", "-q", "viejo.txt")
            (base / "nuevo.txt").write_text("llega\n", encoding="utf-8")
            git("add", "-A")
            git("commit", "-q", "-m", "cambio")
            self.assertEqual(correr_main(["exportar", str(destino), "--repo", "alguien/antimxl"])[0], 0)
            self.assertFalse((destino / "viejo.txt").exists())
            self.assertTrue((destino / "nuevo.txt").exists())
            cuantos = subprocess.run(["git", "-C", str(destino), "rev-list", "--count", "HEAD"], capture_output=True,
                                     text=True).stdout.strip()
            self.assertEqual(cuantos, "2")


if __name__ == "__main__":
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    unittest.main(verbosity=2)
