"""Descarga automática de memos y anexos desde la bandeja Recibidos de SIDOC (UNL).

Lee credenciales opcionales desde el archivo `.env` en esta misma carpeta:
    SIDOC_USER=tu_correo@unl.edu.ec
    SIDOC_PASSWORD=tu_contraseña
    SIDOC_TOTP_SECRET=tu_clave_secreta_2fa   (opcional, si usas app autenticadora TOTP)

Uso típico:
    python descargar_memos.py --n 5
    python descargar_memos.py --dias 1                  # desde ayer hasta hoy (todos)
    python descargar_memos.py --dias 7 --n 30           # última semana, máximo 30
    python descargar_memos.py --desde 2026-11-01 --hasta 2026-11-30
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import os
import re
import shutil
import struct
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from playwright.sync_api import FrameLocator, Page, sync_playwright

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
PROFILE_DIR = BASE_DIR / "sidoc_profile"
DEFAULT_DOWNLOADS = Path.home() / "Downloads"
TMP_DOWNLOADS = BASE_DIR / "tmp_descargas"

SIDOC_URL = "https://sidoc.unl.edu.ec/"
BASE_INDEX_URL = "https://sidoc.unl.edu.ec/index_frames.php"


def cargar_env(ruta: Path) -> None:
    """Carga variables KEY=VALUE desde .env sin requerir librerías externas."""
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        clave = clave.strip()
        valor = valor.strip().strip('"').strip("'")
        if clave and valor and clave not in os.environ:
            os.environ[clave] = valor


def generar_totp(secret: str) -> str:
    """Genera un código TOTP de 6 dígitos (RFC 6238) usando solo librería estándar."""
    limpio = secret.replace(" ", "").upper()
    padding = "=" * ((8 - len(limpio) % 8) % 8)
    key = base64.b32decode(limpio + padding, casefold=True)
    counter = int(time.time() // 30)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code:06d}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Descargar memos y anexos desde SIDOC.")
    parser.add_argument("--n", type=int, default=0, help="Cantidad máxima de documentos (0 = todos los del rango).")
    parser.add_argument("--dias", type=int, default=None, help="Filtrar desde hace X días hasta hoy (0 = hoy, 1 = ayer, 7 = semana).")
    parser.add_argument("--desde", type=str, default=None, help="Fecha inicial YYYY-MM-DD.")
    parser.add_argument("--hasta", type=str, default=None, help="Fecha final YYYY-MM-DD.")
    parser.add_argument("--tipo", type=str, default="Memorando", help="Tipo de documento en SIDOC (ej: Memorando, Todos).")
    parser.add_argument("--salida", type=Path, default=None, help="Carpeta local de destino (opcional en modo --sync).")
    parser.add_argument("--sync", action="store_true", help="Sincroniza solo memos nuevos hacia Google Drive, Gemini y Firestore.")
    parser.add_argument("--headless", action="store_true", help="Ejecuta el navegador en segundo plano (sin ventana visible).")
    parser.add_argument("--minimized", action="store_true", help="Inicia el navegador minimizado sin robar foco.")
    parser.add_argument("--log", action="store_true", help="Guarda la salida en logs/sync_YYYY-MM-DD.log (ideal para pythonw).")
    return parser.parse_args()


def esperar_login_y_recibidos(page: Page, timeout_sec: int = 120, traer_al_frente: bool = True) -> tuple[Page, FrameLocator]:
    """Abre SIDOC, realiza login/2FA automático si hay .env y navega a Recibidos."""
    usuario = os.getenv("SIDOC_USER", "").strip()
    clave = os.getenv("SIDOC_PASSWORD", "").strip()
    totp_secret = os.getenv("SIDOC_TOTP_SECRET", "").strip()

    page.goto(SIDOC_URL)
    print("Esperando a que cargue la bandeja de SIDOC...", flush=True)

    institucional_clickeado = False
    credenciales_enviadas = False
    otp_enviado = False
    urls_vistas: set[str] = set()
    inicio = time.monotonic()

    while True:
        if time.monotonic() - inicio > timeout_sec:
            raise TimeoutError(f"Tiempo de espera agotado ({timeout_sec}s) al iniciar sesión en SIDOC.")
        for p in list(page.context.pages):
            url = p.url
            if url and url not in urls_vistas:
                urls_vistas.add(url)
                print(f"Navegando en: {url}", flush=True)

            # 1. Ya dentro de SIDOC
            if "index_frames.php" in url:
                if traer_al_frente:
                    p.bring_to_front()
                left = p.frame_locator('frame[name="leftFrame"]')
                recibidos = left.locator('a:has-text("Recibidos")')
                if recibidos.count() > 0:
                    recibidos.first.click()
                    p.wait_for_timeout(1200)
                    main = p.frame_locator('frame[name="mainFrame"]')
                    return p, main

            # 2. Portada de SIDOC -> clic en "Usuario Institucional"
            if not institucional_clickeado and usuario and clave:
                btn_inst = p.get_by_role("link", name="Usuario Institucional")
                if btn_inst.count() > 0 and btn_inst.first.is_visible():
                    print("Abriendo acceso de Usuario Institucional...", flush=True)
                    btn_inst.first.click()
                    institucional_clickeado = True
                    p.wait_for_timeout(1000)
                    continue

            # 3. Formulario de usuario y contraseña
            if not credenciales_enviadas and usuario and clave:
                pwd_input = p.locator('input[type="password"]')
                if pwd_input.count() > 0 and pwd_input.first.is_visible():
                    user_input = p.locator('input[type="text"], input[type="email"]').first
                    if user_input.count() > 0 and user_input.first.is_visible():
                        print("Rellenando usuario y contraseña desde .env...", flush=True)
                        user_input.fill(usuario)
                        pwd_input.first.fill(clave)
                        btn_cas = p.get_by_role("button", name="INICIAR SESIÓN")
                        if btn_cas.count() > 0 and btn_cas.first.is_visible():
                            btn_cas.first.click()
                        else:
                            pwd_input.first.press("Enter")
                        credenciales_enviadas = True
                        p.wait_for_timeout(1500)
                        continue

            # 4. Pantalla de 2FA (solo cuando ya no hay campo password visible)
            if not otp_enviado and totp_secret:
                pwd_visible = p.locator('input[type="password"]:visible').count() > 0
                if not pwd_visible:
                    otp_input = p.locator(
                        'input[autocomplete="one-time-code"], input[name*="otp" i], input[name*="token" i], '
                        'input[name*="code" i], input[id*="code" i], input[maxlength="6"]'
                    )
                    if otp_input.count() == 0 or not otp_input.first.is_visible():
                        # Fallback igual que unl-2fa-suite: único input visible en pantalla de 2FA
                        vis_inputs = p.locator('input[type="text"]:visible, input[type="number"]:visible')
                        if vis_inputs.count() == 1:
                            otp_input = vis_inputs
                    if otp_input.count() > 0 and otp_input.first.is_visible():
                        codigo = generar_totp(totp_secret)
                        print("Ingresando código 2FA (TOTP)...", flush=True)
                        otp_input.first.fill(codigo)
                        btn_otp = p.locator('button[type="submit"], input[type="submit"], button:has-text("Verificar"), button:has-text("Validar"), button:has-text("Enviar")')
                        if btn_otp.count() > 0 and btn_otp.first.is_visible():
                            btn_otp.first.click()
                        else:
                            otp_input.first.press("Enter")
                        otp_enviado = True
                        p.wait_for_timeout(1500)
                        continue

            if credenciales_enviadas:
                err_auth = p.locator('text="Error de autenticación"')
                if err_auth.count() > 0 and err_auth.first.is_visible():
                    raise RuntimeError("Error de autenticación en CAS: revisa SIDOC_USER y SIDOC_PASSWORD en .env (ej. si pide usuario sin @unl.edu.ec o contraseña).")

        page.wait_for_timeout(700)


def _asignar_fecha_readonly(locator: Any, fecha_iso: str) -> None:
    """Asigna una fecha a un input de SIDOC que suele tener atributo readonly."""
    locator.evaluate(
        "(el, val) => { el.removeAttribute('readonly'); el.value = val; el.dispatchEvent(new Event('change', { bubbles: true })); }",
        fecha_iso,
    )


def aplicar_filtros(active_page: Page, main: FrameLocator, desde: str | None, hasta: str | None, tipo: str) -> None:
    """Rellena fechas, selecciona tipo de documento y presiona Buscar."""
    cambiado = False
    inputs_fecha = main.locator('input[type="text"]:visible')

    if desde and inputs_fecha.count() >= 2:
        _asignar_fecha_readonly(inputs_fecha.nth(0), desde)
        cambiado = True
    if hasta and inputs_fecha.count() >= 2:
        _asignar_fecha_readonly(inputs_fecha.nth(1), hasta)
        cambiado = True

    if tipo:
        select_tipo = main.locator('select:visible:has(option:text-is("Todos"))').first
        if select_tipo.count() > 0:
            select_tipo.select_option(label=tipo)
            cambiado = True

    if cambiado:
        main.get_by_role("button", name="Buscar").click()
        active_page.wait_for_timeout(1500)


def extraer_doc_id(url_doc: str) -> str:
    """Obtiene un ID estable y seguro para Firestore a partir de la URL de SIDOC."""
    qs = parse_qs(urlparse(url_doc).query)
    for clave in ("verrad", "radicado", "nurad"):
        vals = qs.get(clave)
        if vals and vals[0].strip():
            limpio = re.sub(r"[^A-Za-z0-9_-]", "_", vals[0].strip())
            if limpio:
                return limpio
    return "sidoc_" + hashlib.sha1(url_doc.encode("utf-8")).hexdigest()[:16]


def extraer_fecha_iso(fecha_texto: str) -> str:
    """Intenta normalizar YYYY-MM-DD desde el texto de fecha de SIDOC."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", fecha_texto)
    if m:
        return m.group(1)
    m_dmy = re.search(r"(\d{2})/(\d{2})/(\d{4})", fecha_texto)
    if m_dmy:
        return f"{m_dmy.group(3)}-{m_dmy.group(2)}-{m_dmy.group(1)}"
    return date.today().isoformat()


def recolectar_documentos(active_page: Page, main: FrameLocator, max_n: int) -> list[dict[str, str]]:
    """Recorre las páginas de resultados (20 por página) y extrae URL y metadatos básicos de la tabla."""
    docs: list[dict[str, str]] = []
    vistos: set[str] = set()
    pagina = 1

    while True:
        enlaces = main.locator('a[href*="verradicado.php"]')
        total_en_pagina = enlaces.count()

        for i in range(total_en_pagina):
            enlace = enlaces.nth(i)
            href = enlace.get_attribute("href") or ""
            fecha_texto = (enlace.inner_text() or "").strip()
            url_abs = urljoin(BASE_INDEX_URL, href)
            if url_abs in vistos:
                continue
            vistos.add(url_abs)

            fila_txt = ""
            try:
                fila = enlace.locator("xpath=ancestor::tr[1]")
                if fila.count() > 0:
                    celdas = [c.strip() for c in fila.locator("td").all_inner_texts() if c.strip()]
                    fila_txt = " | ".join(celdas[:8])
            except Exception:
                fila_txt = ""

            docs.append(
                {
                    "doc_id": extraer_doc_id(url_abs),
                    "url": url_abs,
                    "fecha_texto": fecha_texto,
                    "fecha_iso": extraer_fecha_iso(fecha_texto),
                    "fila_resumen": fila_txt,
                }
            )
            if max_n > 0 and len(docs) >= max_n:
                return docs

        btn_siguiente = main.locator('a:has(code:text-is(">>"))')
        if btn_siguiente.count() == 0:
            break

        primero_antes = enlaces.first.get_attribute("href") if total_en_pagina > 0 else ""
        btn_siguiente.first.click()
        pagina += 1
        print(f"Avanzando a página {pagina}...", flush=True)

        for _ in range(25):
            active_page.wait_for_timeout(300)
            nuevo_primero = (
                main.locator('a[href*="verradicado.php"]').first.get_attribute("href")
                if main.locator('a[href*="verradicado.php"]').count() > 0
                else ""
            )
            if nuevo_primero and nuevo_primero != primero_antes:
                break

    return docs


def descargar_documento_y_anexos(page: Page, url_doc: str, destino: Path) -> tuple[Path | None, list[Path]]:
    """Abre un documento por URL directa, descarga el PDF principal y todos sus anexos."""
    destino.mkdir(parents=True, exist_ok=True)
    page.goto(url_doc)
    page.wait_for_load_state("domcontentloaded")

    ruta_memo: Path | None = None
    rutas_anexos: list[Path] = []

    link_ver = page.get_by_role("link", name="Ver Documento")
    if link_ver.count() > 0:
        with page.expect_download() as dl_info:
            link_ver.first.click()
        dl = dl_info.value
        ruta = destino / dl.suggested_filename
        dl.save_as(ruta)
        ruta_memo = ruta
        print(f"  [Memo] {ruta.name}", flush=True)

    tabs = page.locator("ul table a")
    if tabs.count() >= 2:
        tabs.nth(1).click()
        page.wait_for_timeout(1000)

        filas_anexo = page.locator('table:has-text("Archivos anexos al documento") tr:has(img[alt="Descargar"])')
        for i in range(filas_anexo.count()):
            icono_descarga = filas_anexo.nth(i).locator("td").first.locator('img[alt="Descargar"]')
            if icono_descarga.count() > 0:
                with page.expect_download() as dl_info:
                    icono_descarga.first.click()
                dl = dl_info.value
                ruta_anexo = destino / dl.suggested_filename
                if ruta_anexo in rutas_anexos:
                    continue
                dl.save_as(ruta_anexo)
                rutas_anexos.append(ruta_anexo)
                print(f"    [Anexo] {ruta_anexo.name}", flush=True)

    return ruta_memo, rutas_anexos


def filtrar_solo_nuevos(docs: list[dict[str, str]], ids_existentes: set[str]) -> list[dict[str, str]]:
    """Filtra la lista recolectada dejando únicamente los documentos que no están en Firestore."""
    return [d for d in docs if d["doc_id"] not in ids_existentes]


def _procesar_y_subir_nuevo(
    doc_meta: dict[str, str],
    ruta_memo: Path | None,
    rutas_anexos: list[Path],
    drive_service: Any,
    db: Any,
) -> None:
    """Sube memo y anexos a Drive, genera resúmenes con IA y guarda el registro en Firestore."""
    from drive_client import ROOT_FOLDER_NAME, asegurar_carpeta, subir_archivo_sin_duplicar
    from firestore_client import guardar_memo
    from summarizer import resumir_anexo, resumir_memo

    radicado_nombre = ruta_memo.stem.upper() if ruta_memo else doc_meta["doc_id"]
    radicado_carpeta = re.sub(r'[\\/:*?"<>|]+', "_", radicado_nombre)
    anio_mes = doc_meta["fecha_iso"][:7]

    folder_id, folder_url = asegurar_carpeta(
        drive_service,
        [ROOT_FOLDER_NAME, anio_mes, radicado_carpeta],
    )

    memo_info: dict[str, Any] = {}
    asunto_final = ""
    contexto_memo = doc_meta.get("fila_resumen", "")

    if ruta_memo and ruta_memo.exists():
        subido_memo = subir_archivo_sin_duplicar(drive_service, ruta_memo, folder_id)
        ia_memo = resumir_memo(ruta_memo, contexto_tabla=contexto_memo)
        subido_memo["resumen"] = ia_memo["resumen"]
        subido_memo["requiere_accion"] = ia_memo["requiere_accion"]
        subido_memo["plazo_detectado"] = ia_memo["plazo_detectado"]
        memo_info = subido_memo
        asunto_final = ia_memo["asunto_sugerido"] or radicado_nombre
        contexto_memo = f"{asunto_final} — {ia_memo['resumen']}"

    anexos_info: list[dict[str, Any]] = []
    for ruta_ax in rutas_anexos:
        if not ruta_ax.exists():
            continue
        subido_ax = subir_archivo_sin_duplicar(drive_service, ruta_ax, folder_id)
        subido_ax["resumen"] = resumir_anexo(ruta_ax, contexto_memo=contexto_memo)
        anexos_info.append(subido_ax)

    payload = {
        "radicado": radicado_nombre,
        "fecha_texto": doc_meta["fecha_texto"],
        "fecha_iso": doc_meta["fecha_iso"],
        "remitente": "",
        "asunto": asunto_final or radicado_nombre,
        "fila_sidoc": doc_meta.get("fila_resumen", ""),
        "sidoc_url": doc_meta["url"],
        "drive_folder_id": folder_id,
        "drive_folder_url": folder_url,
        "memo_archivo": memo_info,
        "anexos": anexos_info,
        "estado": "PENDIENTE",
        "comentario": "",
        "leido": False,
        "en_papelera": False,
        "papelera_desde": None,
        "drive_en_papelera": False,
        "eliminar_definitivo": False,
        "es_historico": False,
    }
    guardar_memo(doc_meta["doc_id"], payload, db=db)
    print(f"  [OK] Guardado en Drive y Firestore: {radicado_nombre}", flush=True)


def main() -> None:
    cargar_env(ENV_FILE)
    args = parse_args()

    if args.log or sys.stdout is None:
        log_dir = BASE_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"sync_{date.today().isoformat()}.log"
        fh = log_file.open("a", encoding="utf-8", buffering=1)
        sys.stdout = fh
        sys.stderr = fh

    desde = args.desde
    hasta = args.hasta
    if args.dias is not None:
        hoy = date.today()
        desde = (hoy - timedelta(days=args.dias)).isoformat()
        hasta = hoy.isoformat()

    max_n = args.n if (args.n > 0 or desde or hasta) else 3

    ids_existentes: set[str] = set()
    db: Any = None
    if args.sync:
        from firestore_client import obtener_firestore, obtener_ids_existentes

        db = obtener_firestore()
        ids_existentes = obtener_ids_existentes(db=db, desde=desde)
        print(f"Registros existentes en Firestore: {len(ids_existentes)}", flush=True)

    with sync_playwright() as p:
        launch_args = ["--start-minimized"] if args.minimized else []
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=args.headless,
            args=launch_args,
            accept_downloads=True,
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()

            active_page, main_frame = esperar_login_y_recibidos(page, traer_al_frente=not args.minimized)
            aplicar_filtros(active_page, main_frame, desde=desde, hasta=hasta, tipo=args.tipo)

            docs = recolectar_documentos(active_page, main_frame, max_n=max_n)
            print(f"Documentos encontrados en SIDOC: {len(docs)}", flush=True)

            if args.sync:
                nuevos = filtrar_solo_nuevos(docs, ids_existentes)
                if not nuevos:
                    print("No hay memos nuevos. Sin cambios.", flush=True)
                    return

                print(f"Memos nuevos por sincronizar: {len(nuevos)}", flush=True)
                from drive_client import obtener_servicio_drive

                drive_service = obtener_servicio_drive()

                errores = 0
                for idx, doc_meta in enumerate(nuevos, start=1):
                    print(f"[{idx}/{len(nuevos)}] Procesando {doc_meta['doc_id']} ({doc_meta['fecha_texto']})...", flush=True)
                    carpeta_trabajo = (args.salida / doc_meta["doc_id"]) if args.salida else (TMP_DOWNLOADS / doc_meta["doc_id"])
                    try:
                        ruta_memo, rutas_anexos = descargar_documento_y_anexos(active_page, doc_meta["url"], carpeta_trabajo)
                        _procesar_y_subir_nuevo(doc_meta, ruta_memo, rutas_anexos, drive_service, db)
                    except Exception as exc:
                        errores += 1
                        print(f"  [Error] Falló {doc_meta['doc_id']}: {exc}", flush=True)
                    finally:
                        if not args.salida and carpeta_trabajo.exists():
                            shutil.rmtree(carpeta_trabajo, ignore_errors=True)
                if errores:
                    print(f"Finalizado con {errores} error(es).", flush=True)
            else:
                destino = args.salida or DEFAULT_DOWNLOADS
                destino.mkdir(parents=True, exist_ok=True)
                for idx, doc_meta in enumerate(docs, start=1):
                    print(f"[{idx}/{len(docs)}] Procesando ({doc_meta['fecha_texto']})...", flush=True)
                    descargar_documento_y_anexos(active_page, doc_meta["url"], destino)
        finally:
            context.close()

    print("Sincronización finalizada correctamente.", flush=True)


if __name__ == "__main__":
    main()
