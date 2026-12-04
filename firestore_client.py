"""Cliente de Cloud Firestore para registrar y deduplicar memos de SIDOC."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import firebase_admin
from firebase_admin import credentials, firestore

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SA_FILE = BASE_DIR / "serviceAccountKey.json"
COLLECTION_NAME = "memos"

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
    """Devuelve el conjunto de IDs ya registrados en Firestore (acotado por fecha si se indica)."""
    client = db or obtener_firestore()
    col = client.collection(COLLECTION_NAME)
    q = col.where("fecha_iso", ">=", desde) if desde else col
    docs = q.select([]).stream()
    return {doc.id for doc in docs}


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


def guardar_memo(doc_id: str, payload: dict[str, Any], db: Any = None) -> None:
    """Guarda un trámite nuevo en Firestore sin sobrescribir estado/comentarios si ya existía."""
    client = db or obtener_firestore()
    ref = client.collection(COLLECTION_NAME).document(doc_id)
    registro = dict(payload)
    registro.setdefault("estado", "Pendiente")
    registro.setdefault("comentario", "")
    registro["creado_en"] = firestore.SERVER_TIMESTAMP
    registro["actualizado_en"] = firestore.SERVER_TIMESTAMP
    try:
        ref.create(registro)
    except Exception:
        # Si ya existe, actualiza solo metadatos técnicos sin pisar estado/comentario/creado_en del usuario
        actualizacion = {k: v for k, v in registro.items() if k not in ("estado", "comentario", "creado_en")}
        ref.set(actualizacion, merge=True)
