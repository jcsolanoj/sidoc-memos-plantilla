"""Extracción local de texto con PyMuPDF y resumen estructurado con Gemini Flash."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import fitz
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
MAX_TEXT_CHARS = 18_000
MIN_TEXT_THRESHOLD = 80
MAX_PDF_BYTES_MULTIMODAL = 15 * 1024 * 1024


class ResumenMemo(BaseModel):
    resumen: str = Field(description="Resumen claro en español de 2 a 3 líneas sobre el contenido y objetivo del memo.")
    requiere_accion: bool = Field(description="True si exige respuesta, trámite, firma, asistencia o entrega.")
    plazo_detectado: str = Field(description="Fecha límite o plazo mencionado, o cadena vacía si no hay.")
    asunto_sugerido: str = Field(description="Título breve del trámite en máximo 12 palabras.")


class ResumenAnexo(BaseModel):
    resumen: str = Field(description="Explicación breve en español (1-2 líneas) de qué es este anexo y para qué sirve respecto al memo.")


def extraer_texto_pdf(ruta_pdf: Path, max_chars: int = MAX_TEXT_CHARS) -> str:
    """Extrae texto localmente con PyMuPDF sin costo de API."""
    if ruta_pdf.suffix.lower() != ".pdf" or not ruta_pdf.exists():
        return ""
    partes: list[str] = []
    acumulado = 0
    with fitz.open(ruta_pdf) as doc:
        for page in doc:
            txt = (page.get_text("text") or "").strip()
            if txt:
                partes.append(txt)
                acumulado += len(txt)
                if acumulado >= max_chars:
                    break
    return "\n\n".join(partes)[:max_chars]


def _obtener_cliente() -> genai.Client | None:
    if not os.getenv("GEMINI_API_KEY", "").strip():
        return None
    return genai.Client()


def _obtener_modelo() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL


def _extraer_paginas_escaneadas(ruta_pdf: Path, max_paginas: int) -> bytes:
    """Crea un PDF temporal en memoria con solo las primeras N páginas para acotar costo multimodal."""
    with fitz.open(ruta_pdf) as src:
        total = len(src)
        if total <= max_paginas:
            return ruta_pdf.read_bytes()
        recortado = fitz.open()
        recortado.insert_pdf(src, from_page=0, to_page=max_paginas - 1)
        return recortado.tobytes()


def resumir_memo(ruta_pdf: Path, contexto_tabla: str = "") -> dict[str, Any]:
    """Genera resumen estructurado del memo principal usando texto local o PDF multimodal si está escaneado."""
    fallback = {
        "resumen": "Resumen pendiente (no se pudo procesar automáticamente).",
        "requiere_accion": False,
        "plazo_detectado": "",
        "asunto_sugerido": "",
    }
    client = _obtener_cliente()
    if client is None or not ruta_pdf.exists():
        return fallback

    try:
        texto = extraer_texto_pdf(ruta_pdf)
        instruccion = (
            "Analiza este memorando institucional de la Universidad Nacional de Loja (UNL). "
            "Responde en español de forma concisa y precisa, sin inventar fechas ni datos."
        )
        if contexto_tabla:
            instruccion += f"\nMetadatos de SIDOC: {contexto_tabla}"

        contents: list[Any]
        if len(texto) >= MIN_TEXT_THRESHOLD:
            contents = [f"{instruccion}\n\nTexto del memorando:\n{texto}"]
        elif ruta_pdf.suffix.lower() == ".pdf" and ruta_pdf.stat().st_size <= MAX_PDF_BYTES_MULTIMODAL:
            pdf_bytes = _extraer_paginas_escaneadas(ruta_pdf, max_paginas=5)
            contents = [
                types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
                instruccion,
            ]
        else:
            return fallback

        resp = client.models.generate_content(
            model=_obtener_modelo(),
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ResumenMemo,
                temperature=0.1,
                thinking_config=types.ThinkingConfig(thinking_level="low"),
            ),
        )
        data = json.loads(resp.text)
        return {
            "resumen": str(data.get("resumen", "")).strip() or fallback["resumen"],
            "requiere_accion": bool(data.get("requiere_accion", False)),
            "plazo_detectado": str(data.get("plazo_detectado", "")).strip(),
            "asunto_sugerido": str(data.get("asunto_sugerido", "")).strip(),
        }
    except Exception as exc:
        print(f"  [Aviso IA] No se pudo resumir {ruta_pdf.name}: {exc}", flush=True)
        return fallback


def resumir_anexo(ruta_archivo: Path, contexto_memo: str = "") -> str:
    """Resume qué contiene un anexo y para qué sirve en relación con el memo principal."""
    fallback = f"Archivo adjunto ({ruta_archivo.suffix.upper().lstrip('.') or 'DOC'})."
    client = _obtener_cliente()
    if client is None or not ruta_archivo.exists():
        return fallback

    try:
        instruccion = (
            "Explica en 1 o 2 líneas en español de qué se trata este archivo anexo y para qué sirve "
            "en relación con el memorando principal."
        )
        if contexto_memo:
            instruccion += f"\nContexto del memo principal: {contexto_memo}"

        texto = extraer_texto_pdf(ruta_archivo) if ruta_archivo.suffix.lower() == ".pdf" else ""
        contents: list[Any]
        if len(texto) >= MIN_TEXT_THRESHOLD:
            contents = [f"{instruccion}\nNombre del archivo: {ruta_archivo.name}\n\nTexto extraído:\n{texto}"]
        elif ruta_archivo.suffix.lower() == ".pdf" and ruta_archivo.stat().st_size <= MAX_PDF_BYTES_MULTIMODAL:
            pdf_bytes = _extraer_paginas_escaneadas(ruta_archivo, max_paginas=3)
            contents = [
                types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
                f"{instruccion}\nNombre del archivo: {ruta_archivo.name}",
            ]
        else:
            return f"Archivo adjunto '{ruta_archivo.name}' (formato no PDF o demasiado grande para análisis directo)."

        resp = client.models.generate_content(
            model=_obtener_modelo(),
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ResumenAnexo,
                temperature=0.1,
                thinking_config=types.ThinkingConfig(thinking_level="low"),
            ),
        )
        data = json.loads(resp.text)
        return str(data.get("resumen", "")).strip() or fallback
    except Exception as exc:
        print(f"  [Aviso IA] No se pudo resumir anexo {ruta_archivo.name}: {exc}", flush=True)
        return fallback
