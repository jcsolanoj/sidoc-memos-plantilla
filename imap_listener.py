"""Listener instantáneo por IMAP IDLE sobre la etiqueta SIDOC en Gmail (OAuth2)."""

from __future__ import annotations

import argparse
import email
import imaplib
import os
import re
import socket
import subprocess
import sys
import threading
import time
from datetime import date
from email.header import decode_header
from pathlib import Path

from google.auth.transport.requests import Request
from google.cloud.firestore_v1.base_query import FieldFilter
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from descargar_memos import ENV_FILE, cargar_env
from drive_client import obtener_servicio_drive
from firestore_client import COLLECTION_NAME, memo_existe_por_radicado, obtener_firestore, sincronizar_papelera_y_purga

BASE_DIR = Path(__file__).resolve().parent
CREDENTIALS_FILE = BASE_DIR / "credentials_drive.json"
TOKEN_IMAP_FILE = BASE_DIR / "token_imap.json"

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
IMAP_SCOPE = ["https://mail.google.com/"]
DEFAULT_LABEL = "SIDOC"
IDLE_REFRESH_SEC = 24 * 60
RADICADO_RE = re.compile(r"(UNL-[A-Z0-9-]+-\d{4}-\d+-[A-Z]+)", re.IGNORECASE)


def _obtener_correo_propietario() -> str:
    correo = (os.getenv("OWNER_EMAIL") or os.getenv("SIDOC_USER") or "").strip()
    if not correo:
        raise ValueError("Configura OWNER_EMAIL o SIDOC_USER en tu archivo .env.")
    return correo


def obtener_credenciales_imap() -> Credentials:
    """Obtiene o refresca credenciales OAuth2 para Gmail IMAP."""
    creds: Credentials | None = None
    if TOKEN_IMAP_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_IMAP_FILE), IMAP_SCOPE)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_FILE.exists():
                raise FileNotFoundError(f"No se encontró '{CREDENTIALS_FILE}'.")
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), IMAP_SCOPE)
            print("Abriendo autorización de Gmail IMAP (solo etiqueta SIDOC)...", flush=True)
            email_hint = (os.getenv("OWNER_EMAIL") or os.getenv("SIDOC_USER") or "").strip() or None
            creds = flow.run_local_server(port=0, prompt="consent", login_hint=email_hint)
        TOKEN_IMAP_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds


def generar_xoauth2(email_addr: str, access_token: str) -> bytes:
    """Construye la cadena XOAUTH2 requerida por Gmail IMAP."""
    return f"user={email_addr}\x01auth=Bearer {access_token}\x01\x01".encode("utf-8")


def _decodificar_cabecera(valor: str | None) -> str:
    if not valor:
        return ""
    partes = []
    for texto, enc in decode_header(valor):
        if isinstance(texto, bytes):
            partes.append(texto.decode(enc or "utf-8", errors="replace"))
        else:
            partes.append(texto)
    return "".join(partes)


def extraer_radicado_correo(cuerpo_o_asunto: str) -> str:
    """Extrae el código de memorando UNL del correo de notificación de SIDOC."""
    m = RADICADO_RE.search(cuerpo_o_asunto or "")
    return m.group(1).upper() if m else ""


def _extraer_texto_mensaje(raw_bytes: bytes) -> str:
    msg = email.message_from_bytes(raw_bytes)
    partes = [_decodificar_cabecera(msg.get("Subject"))]
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype in ("text/plain", "text/html"):
                payload = part.get_payload(decode=True) or b""
                partes.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
    else:
        payload = msg.get_payload(decode=True) or b""
        partes.append(payload.decode(msg.get_content_charset() or "utf-8", errors="replace"))
    return "\n".join(partes)


def _conectar_imap(email_addr: str, label: str) -> imaplib.IMAP4_SSL:
    creds = obtener_credenciales_imap()
    conn = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    auth_bytes = generar_xoauth2(email_addr, creds.token)
    conn.authenticate("XOAUTH2", lambda _: auth_bytes)
    status, _ = conn.select(f'"{label}"')
    if status != "OK":
        raise RuntimeError(f"No se pudo seleccionar la etiqueta '{label}' en Gmail.")
    return conn


def _ejecutar_sync_sidoc() -> bool:
    """Ejecuta descargar_memos.py --dias 2 --sync --minimized sin abrir ventana de consola."""
    python_exe = sys.executable
    if python_exe.lower().endswith("pythonw.exe"):
        candidato = Path(python_exe).with_name("python.exe")
        if candidato.exists():
            python_exe = str(candidato)
    cmd = [python_exe, "-u", str(BASE_DIR / "descargar_memos.py"), "--dias", "2", "--sync", "--minimized"]
    print("Lanzando sincronización SIDOC por correo nuevo...", flush=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        stdout=sys.stdout,
        stderr=sys.stderr,
        creationflags=flags,
        check=False,
    )
    return res.returncode == 0


def procesar_no_leidos(conn: imaplib.IMAP4_SSL, db: object) -> None:
    """Revisa correos UNSEEN de la etiqueta SIDOC, sincroniza si hay memos nuevos y marca como leídos."""
    status, data = conn.search(None, "UNSEEN")
    if status != "OK" or not data or not data[0]:
        return

    ids_correo = data[0].split()
    print(f"Correos no leídos en etiqueta SIDOC: {len(ids_correo)}", flush=True)

    necesita_sync = False
    para_marcar_leidos: list[bytes] = []

    for msg_id in ids_correo:
        st, msg_data = conn.fetch(msg_id, "(BODY.PEEK[])")
        if st != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
            continue
        texto = _extraer_texto_mensaje(msg_data[0][1])
        radicado = extraer_radicado_correo(texto)

        if radicado and memo_existe_por_radicado(radicado, db=db):
            print(f"  [Ya procesado] {radicado} ya está en Firestore; marcando correo como leído.", flush=True)
            para_marcar_leidos.append(msg_id)
        else:
            print(f"  [Nuevo] {radicado or 'Memo sin código legible'} pendiente de sincronización.", flush=True)
            necesita_sync = True
            para_marcar_leidos.append(msg_id)

    if necesita_sync:
        ok = _ejecutar_sync_sidoc()
        if not ok:
            print("  [Aviso] La sincronización falló; se mantienen los correos sin leer para reintentar.", flush=True)
            return

    for msg_id in para_marcar_leidos:
        conn.store(msg_id, "+FLAGS", "\\Seen")
        print(f"  [Leído] Correo {msg_id.decode(errors='ignore')} marcado como leído.", flush=True)


def esperar_evento_idle(conn: imaplib.IMAP4_SSL, timeout_sec: int = IDLE_REFRESH_SEC) -> None:
    """Entra en modo IMAP IDLE hasta que llegue un correo nuevo o venza el refresco de sesión."""
    tag = conn._new_tag()
    conn.send(tag + b" IDLE\r\n")
    ack = conn.readline()
    if not ack.startswith(b"+"):
        raise RuntimeError(f"El servidor IMAP rechazó IDLE: {ack!r}")

    sock = conn.socket()
    prev_timeout = sock.gettimeout()
    sock.settimeout(timeout_sec)
    try:
        while True:
            try:
                linea = conn.readline()
            except socket.timeout:
                break
            if not linea:
                raise ConnectionError("Conexión IMAP cerrada por el servidor.")
            if b"EXISTS" in linea or b"RECENT" in linea:
                print("Notificación instantánea recibida desde Gmail.", flush=True)
                break
    finally:
        sock.settimeout(prev_timeout)
        conn.send(b"DONE\r\n")
        while True:
            resp = conn.readline()
            if not resp or resp.startswith(tag):
                break


_trash_lock = threading.Lock()


def _procesar_papelera_seguro(db: object) -> None:
    """Ejecuta la sincronización de papelera/restauración/purga 30d con Google Drive sin solaparse."""
    if not _trash_lock.acquire(blocking=False):
        return
    try:
        drive_service = obtener_servicio_drive(verificar_cuenta=False)
        res = sincronizar_papelera_y_purga(db, drive_service, dias_retencion=30)
        if any(res.values()):
            print(
                f"[Papelera Drive] A papelera: {res['a_papelera']}, "
                f"Restaurados: {res['restaurados']}, Purgados: {res['purgados']}.",
                flush=True,
            )
    except Exception as exc:
        print(f"[Aviso Papelera] No se pudo sincronizar papelera en Drive: {exc}", flush=True)
    finally:
        _trash_lock.release()


def _iniciar_watchers_papelera(db: object) -> list[object]:
    """Suscribe listeners de Firestore para reflejar borrados/restauraciones en Drive al instante."""
    def _on_change(_docs: object, _changes: object, _read_time: object) -> None:
        threading.Thread(target=_procesar_papelera_seguro, args=(db,), daemon=True).start()

    col = db.collection(COLLECTION_NAME)
    w1 = col.where(filter=FieldFilter("en_papelera", "==", True)).on_snapshot(_on_change)
    w2 = col.where(filter=FieldFilter("drive_en_papelera", "==", True)).on_snapshot(_on_change)
    return [w1, w2]


def main() -> None:
    cargar_env(ENV_FILE)
    parser = argparse.ArgumentParser(description="Escucha instantánea IMAP IDLE para correos de SIDOC.")
    parser.add_argument("--once", action="store_true", help="Revisa una sola vez los no leídos y termina.")
    parser.add_argument("--label", default=DEFAULT_LABEL, help="Etiqueta de Gmail a monitorear (default: SIDOC).")
    parser.add_argument("--log", action="store_true", help="Redirige salida a logs/listener_YYYY-MM-DD.log.")
    args = parser.parse_args()

    if args.log or sys.stdout is None:
        log_dir = BASE_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"listener_{date.today().isoformat()}.log"
        fh = log_file.open("a", encoding="utf-8", buffering=1)
        sys.stdout = fh
        sys.stderr = fh

    email_addr = _obtener_correo_propietario()
    db = obtener_firestore()

    if args.once:
        _procesar_papelera_seguro(db)
        conn = _conectar_imap(email_addr, args.label)
        try:
            procesar_no_leidos(conn, db)
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return

    watchers = _iniciar_watchers_papelera(db)
    espera_reconexion = 5
    try:
        while True:
            conn: imaplib.IMAP4_SSL | None = None
            try:
                conn = _conectar_imap(email_addr, args.label)
                print(f"Escuchando etiqueta '{args.label}' en {email_addr} (IMAP IDLE + Papelera Drive)...", flush=True)
                espera_reconexion = 5
                while True:
                    _procesar_papelera_seguro(db)
                    procesar_no_leidos(conn, db)
                    esperar_evento_idle(conn)
            except KeyboardInterrupt:
                print("Listener detenido por el usuario.", flush=True)
                break
            except Exception as exc:
                print(f"[Reconexión] Error IMAP: {exc}. Reintentando en {espera_reconexion}s...", flush=True)
                time.sleep(espera_reconexion)
                espera_reconexion = min(espera_reconexion * 2, 120)
            finally:
                if conn is not None:
                    try:
                        conn.logout()
                    except Exception:
                        pass
    finally:
        for w in watchers:
            try:
                w.unsubscribe()
            except Exception:
                pass


if __name__ == "__main__":
    main()
