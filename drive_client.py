"""Cliente de Google Drive (OAuth2) para subir memos y anexos sin duplicados."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

BASE_DIR = Path(__file__).resolve().parent
CREDENTIALS_FILE = BASE_DIR / "credentials_drive.json"
TOKEN_FILE = BASE_DIR / "token_drive.json"

SCOPES = ["https://www.googleapis.com/auth/drive"]
ROOT_FOLDER_NAME = "SIDOC_Memos"


def _obtener_email_esperado() -> str:
    return (os.getenv("OWNER_EMAIL") or os.getenv("SIDOC_USER") or "").strip()


def calcular_sha256(ruta: Path) -> str:
    """Calcula el hash SHA-256 de un archivo local."""
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(65536), b""):
            h.update(bloque)
    return h.hexdigest()


def obtener_servicio_drive(verificar_cuenta: bool = True) -> Any:
    """Autentica con OAuth2 y devuelve el servicio de Google Drive API v3."""
    creds: Credentials | None = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_FILE.exists():
                raise FileNotFoundError(
                    f"No se encontró '{CREDENTIALS_FILE}'. "
                    "Descarga el cliente OAuth2 (Aplicación de escritorio) desde Google Cloud Console."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
            print("Abriendo autorización de Google Drive...", flush=True)
            email_hint = _obtener_email_esperado() or None
            creds = flow.run_local_server(port=0, prompt="consent", login_hint=email_hint)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    service = build("drive", "v3", credentials=creds, cache_discovery=False)

    expected_email = _obtener_email_esperado()
    if verificar_cuenta and expected_email:
        about = service.about().get(fields="user(emailAddress)").execute()
        email = (about.get("user") or {}).get("emailAddress", "").lower()
        if email and email != expected_email.lower():
            raise PermissionError(
                f"La sesión de Drive está autenticada como '{email}', pero se esperaba '{expected_email}'. "
                "Elimina token_drive.json y vuelve a autorizar con tu cuenta institucional."
            )

    return service


def _escapar_query(valor: str) -> str:
    return valor.replace("\\", "\\\\").replace("'", "\\'")


def asegurar_carpeta(service: Any, ruta_partes: list[str]) -> tuple[str, str]:
    """Crea o reutiliza una jerarquía de carpetas en Drive y devuelve (id, webViewLink)."""
    parent_id = "root"
    folder_link = "https://drive.google.com/drive/my-drive"

    for nombre in ruta_partes:
        nombre_limpio = nombre.strip() or "Sin_Clasificar"
        q = (
            f"name = '{_escapar_query(nombre_limpio)}' "
            f"and mimeType = 'application/vnd.google-apps.folder' "
            f"and '{parent_id}' in parents and trashed = false"
        )
        res = service.files().list(q=q, fields="files(id, webViewLink)", pageSize=1).execute()
        files = res.get("files", [])
        if files:
            parent_id = files[0]["id"]
            folder_link = files[0].get("webViewLink", f"https://drive.google.com/drive/folders/{parent_id}")
        else:
            meta = {
                "name": nombre_limpio,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [parent_id],
            }
            creada = service.files().create(body=meta, fields="id, webViewLink").execute()
            parent_id = creada["id"]
            folder_link = creada.get("webViewLink", f"https://drive.google.com/drive/folders/{parent_id}")

    return parent_id, folder_link


def subir_archivo_sin_duplicar(service: Any, ruta_local: Path, parent_id: str) -> dict[str, str]:
    """Sube un archivo a la carpeta indicada si no existe ya uno igual (por nombre o md5/sha256)."""
    sha256 = calcular_sha256(ruta_local)
    nombre = ruta_local.name

    q = f"name = '{_escapar_query(nombre)}' and '{parent_id}' in parents and trashed = false"
    res = service.files().list(q=q, fields="files(id, name, webViewLink)", pageSize=1).execute()
    existentes = res.get("files", [])
    if existentes:
        item = existentes[0]
        return {
            "nombre": nombre,
            "sha256": sha256,
            "drive_file_id": item["id"],
            "drive_url": item.get("webViewLink", f"https://drive.google.com/file/d/{item['id']}/view"),
        }

    media = MediaFileUpload(str(ruta_local), resumable=True)
    meta = {"name": nombre, "parents": [parent_id]}
    subido = service.files().create(body=meta, media_body=media, fields="id, webViewLink").execute()
    file_id = subido["id"]
    return {
        "nombre": nombre,
        "sha256": sha256,
        "drive_file_id": file_id,
        "drive_url": subido.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view"),
    }


def _es_no_encontrado(exc: HttpError) -> bool:
    return getattr(exc, "resp", None) is not None and getattr(exc.resp, "status", None) == 404


def mover_a_papelera_drive(service: Any, resource_id: str) -> None:
    """Envía un archivo o carpeta a la papelera de Google Drive (conserva 30 días)."""
    if not resource_id:
        return
    try:
        service.files().update(fileId=resource_id, body={"trashed": True}).execute()
    except HttpError as exc:
        if not _es_no_encontrado(exc):
            raise


def restaurar_de_papelera_drive(service: Any, resource_id: str) -> None:
    """Restaura un archivo o carpeta desde la papelera de Google Drive."""
    if not resource_id:
        return
    try:
        service.files().update(fileId=resource_id, body={"trashed": False}).execute()
    except HttpError as exc:
        if not _es_no_encontrado(exc):
            raise


def eliminar_definitivo_drive(service: Any, resource_id: str) -> None:
    """Elimina permanentemente un archivo o carpeta en Google Drive."""
    if not resource_id:
        return
    try:
        service.files().delete(fileId=resource_id).execute()
    except HttpError as exc:
        if not _es_no_encontrado(exc):
            raise
