"""Migración inicial única de Downloads\\histórico hacia Google Drive y Firestore."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from descargar_memos import ENV_FILE, cargar_env
from drive_client import ROOT_FOLDER_NAME, asegurar_carpeta, calcular_sha256, obtener_servicio_drive, subir_archivo_sin_duplicar
from firestore_client import guardar_memo, obtener_firestore, obtener_sha256_existentes
from summarizer import resumir_memo

DEFAULT_HISTORICO_DIR = Path.home() / "Downloads" / "histórico"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrar carpeta histórico a Drive y Firestore sin duplicar.")
    parser.add_argument("--carpeta", type=Path, default=DEFAULT_HISTORICO_DIR, help="Carpeta local con los archivos históricos.")
    parser.add_argument("--con-resumen", action="store_true", help="Generar resumen con Gemini también para los archivos históricos.")
    return parser.parse_args()


def main() -> None:
    cargar_env(ENV_FILE)
    args = parse_args()
    if not args.carpeta.exists():
        raise FileNotFoundError(f"No existe la carpeta '{args.carpeta}'.")

    archivos = sorted(p for p in args.carpeta.iterdir() if p.is_file())
    if not archivos:
        print("No hay archivos en la carpeta histórico.", flush=True)
        return

    db = obtener_firestore()
    hashes_existentes = obtener_sha256_existentes(db=db)
    drive_service = obtener_servicio_drive()
    folder_id, folder_url = asegurar_carpeta(drive_service, [ROOT_FOLDER_NAME, "Historico"])

    subidos = 0
    saltados = 0
    for ruta in archivos:
        sha = calcular_sha256(ruta)
        if sha in hashes_existentes:
            print(f"  [Saltado] Ya registrado: {ruta.name}", flush=True)
            saltados += 1
            continue

        subido = subir_archivo_sin_duplicar(drive_service, ruta, folder_id)
        if args.con_resumen:
            ia = resumir_memo(ruta)
            subido["resumen"] = ia["resumen"]
            subido["requiere_accion"] = ia["requiere_accion"]
            subido["plazo_detectado"] = ia["plazo_detectado"]
            asunto = ia["asunto_sugerido"] or ruta.stem.upper()
        else:
            subido["resumen"] = "Archivo histórico importado como base inicial."
            subido["requiere_accion"] = False
            subido["plazo_detectado"] = ""
            asunto = ruta.stem.upper()

        fecha_iso = datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%Y-%m-%d")
        doc_id = f"hist_{sha[:16]}"
        guardar_memo(
            doc_id,
            {
                "radicado": ruta.stem.upper(),
                "fecha_texto": fecha_iso,
                "fecha_iso": fecha_iso,
                "remitente": "",
                "asunto": asunto,
                "fila_sidoc": "Importado desde histórico",
                "sidoc_url": "",
                "drive_folder_url": folder_url,
                "memo_archivo": subido,
                "anexos": [],
                "estado": "COMPLETADO",
                "comentario": "Base inicial (histórico)",
                "leido": True,
                "en_papelera": False,
                "papelera_desde": None,
                "drive_en_papelera": False,
                "eliminar_definitivo": False,
                "es_historico": True,
            },
            db=db,
        )
        hashes_existentes.add(sha)
        subidos += 1
        print(f"  [Migrado] {ruta.name}", flush=True)

    print(f"Migración completada. Subidos: {subidos}, Saltados (ya existían): {saltados}.", flush=True)


if __name__ == "__main__":
    main()
