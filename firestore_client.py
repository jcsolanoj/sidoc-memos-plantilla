"""Cliente de Cloud Firestore para registrar y deduplicar memos de SIDOC."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import firebase_admin
from firebase_admin import credentials, firestore
from google.cloud.firestore_v1.base_query import FieldFilter

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SA_FILE = BASE_DIR / "serviceAccountKey.json"
COLLECTION_NAME = "memos"
DELETED_COLLECTION = "memos_eliminados"
USER_PROTECTED_KEYS = (
    "estado",
    "comentario",
    "leido",
    "en_papelera",
    "papelera_desde",
    "drive_en_papelera",
    "eliminar_definitivo",
    "creado_en",
)

_db_client: Any = None


def obtener_firestore() -> Any:
    """Inicializa Firebase Admin una sola vez y devuelve el cliente Firestore."""
    global _db_client
    if _db_client is not None:
        return _db_client

    sa_path_env = os.getenv("FIREBASE_SERVICE_ACCOUNT", "").strip()
    sa_path = Path(sa_path_env) if sa_path_env else DEFAULT_SA_FILE
    if not sa_path.exists():
        raise FileNotFoundError(
            f"No se encontró la llave de Firebase Admin en '{sa_path}'. "
            "Descarga serviceAccountKey.json desde Firebase Console > Configuración del proyecto > Cuentas de servicio."
        )

    if not firebase_admin._apps:
        cred = credentials.Certificate(str(sa_path))
        firebase_admin.initialize_app(cred)

    _db_client = firestore.client()
    return _db_client


def obtener_ids_existentes(db: Any = None, desde: str | None = None) -> set[str]:
    """Devuelve IDs ya registrados en memos (acotado por fecha) más los eliminados para no re-descargar."""
    client = db or obtener_firestore()
    col = client.collection(COLLECTION_NAME)
    q = col.where(filter=FieldFilter("fecha_iso", ">=", desde)) if desde else col
    ids = {doc.id for doc in q.select([]).stream()}
    eliminados = {doc.id for doc in client.collection(DELETED_COLLECTION).select([]).stream()}
    return ids | eliminados


def obtener_sha256_existentes(db: Any = None) -> set[str]:
    """Devuelve todos los hashes SHA-256 de archivos ya subidos (memo principal y anexos)."""
    client = db or obtener_firestore()
    hashes: set[str] = set()
    docs = client.collection(COLLECTION_NAME).select(["memo_archivo.sha256", "anexos"]).stream()
    for doc in docs:
        data = doc.to_dict() or {}
        memo_arch = data.get("memo_archivo") or {}
        if memo_arch.get("sha256"):
            hashes.add(memo_arch["sha256"])
        for anexo in data.get("anexos") or []:
            if isinstance(anexo, dict) and anexo.get("sha256"):
                hashes.add(anexo["sha256"])
    return hashes


def memo_existe_por_radicado(radicado: str, db: Any = None) -> bool:
    """Verifica si un radicado (ej. UNL-FEIRNNR-CT-2026-0789-M) ya existe en Firestore o fue eliminado."""
    limpio = radicado.strip().upper()
    if not limpio:
        return False
    client = db or obtener_firestore()
    docs = list(client.collection(COLLECTION_NAME).where(filter=FieldFilter("radicado", "==", limpio)).limit(1).stream())
    if docs:
        return True
    del_docs = list(client.collection(DELETED_COLLECTION).where(filter=FieldFilter("radicado", "==", limpio)).limit(1).stream())
    return len(del_docs) > 0


def guardar_memo(doc_id: str, payload: dict[str, Any], db: Any = None) -> None:
    """Guarda un trámite nuevo en Firestore sin sobrescribir campos del usuario si ya existía."""
    client = db or obtener_firestore()
    ref = client.collection(COLLECTION_NAME).document(doc_id)
    registro = dict(payload)
    registro.setdefault("estado", "PENDIENTE")
    registro.setdefault("comentario", "")
    registro.setdefault("leido", False)
    registro.setdefault("en_papelera", False)
    registro.setdefault("papelera_desde", None)
    registro.setdefault("drive_en_papelera", False)
    registro.setdefault("eliminar_definitivo", False)
    registro["creado_en"] = firestore.SERVER_TIMESTAMP
    registro["actualizado_en"] = firestore.SERVER_TIMESTAMP
    try:
        ref.create(registro)
    except Exception:
        actualizacion = {k: v for k, v in registro.items() if k not in USER_PROTECTED_KEYS}
        ref.set(actualizacion, merge=True)


def _ids_drive_de_memo(data: dict[str, Any]) -> list[str]:
    """Devuelve los IDs de Google Drive a operar (carpeta propia si no es histórico, o archivos individuales)."""
    if not data.get("es_historico") and data.get("drive_folder_id"):
        return [str(data["drive_folder_id"])]
    ids: list[str] = []
    memo_arch = data.get("memo_archivo") or {}
    if memo_arch.get("drive_file_id"):
        ids.append(str(memo_arch["drive_file_id"]))
    for ax in data.get("anexos") or []:
        if isinstance(ax, dict) and ax.get("drive_file_id"):
            ids.append(str(ax["drive_file_id"]))
    return ids


def sincronizar_papelera_y_purga(db: Any, drive_service: Any, dias_retencion: int = 30) -> dict[str, int]:
    """Refleja papelera/restauración en Google Drive y purga definitiva tras 30 días o solicitud manual."""
    from drive_client import eliminar_definitivo_drive, mover_a_papelera_drive, restaurar_de_papelera_drive

    contadores = {"a_papelera": 0, "restaurados": 0, "purgados": 0}
    ahora = datetime.now(timezone.utc)
    limite = ahora - timedelta(days=dias_retencion)

    col = db.collection(COLLECTION_NAME)
    candidatos: dict[str, Any] = {}
    for q in (
        col.where(filter=FieldFilter("en_papelera", "==", True)),
        col.where(filter=FieldFilter("drive_en_papelera", "==", True)),
        col.where(filter=FieldFilter("eliminar_definitivo", "==", True)),
    ):
        for doc in q.stream():
            candidatos[doc.id] = doc

    for doc_id, doc in candidatos.items():
        data = doc.to_dict() or {}
        en_papelera = bool(data.get("en_papelera", False))
        drive_en_papelera = bool(data.get("drive_en_papelera", False))
        eliminar_def = bool(data.get("eliminar_definitivo", False))
        papelera_desde = data.get("papelera_desde")

        vencido = False
        if en_papelera and papelera_desde is not None:
            dt = papelera_desde
            if isinstance(dt, datetime):
                dt_utc = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
                vencido = dt_utc <= limite

        ids_drive = _ids_drive_de_memo(data)

        if eliminar_def or vencido:
            for rid in ids_drive:
                eliminar_definitivo_drive(drive_service, rid)
            db.collection(DELETED_COLLECTION).document(doc_id).set(
                {
                    "radicado": str(data.get("radicado") or "").upper(),
                    "eliminado_en": firestore.SERVER_TIMESTAMP,
                }
            )
            doc.reference.delete()
            contadores["purgados"] += 1
        elif en_papelera and not drive_en_papelera:
            for rid in ids_drive:
                mover_a_papelera_drive(drive_service, rid)
            doc.reference.update({"drive_en_papelera": True})
            contadores["a_papelera"] += 1
        elif not en_papelera and drive_en_papelera:
            for rid in ids_drive:
                restaurar_de_papelera_drive(drive_service, rid)
            doc.reference.update({"drive_en_papelera": False})
            contadores["restaurados"] += 1

    return contadores
