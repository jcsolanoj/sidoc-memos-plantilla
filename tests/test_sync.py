"""Pruebas unitarias para deduplicación, extracción local y Drive."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock

import fitz

from descargar_memos import extraer_doc_id, extraer_fecha_iso, filtrar_solo_nuevos
from drive_client import (
    asegurar_carpeta,
    calcular_sha256,
    eliminar_definitivo_drive,
    mover_a_papelera_drive,
    restaurar_de_papelera_drive,
)
from firestore_client import _ids_drive_de_memo
from imap_listener import extraer_radicado_correo, generar_xoauth2
from summarizer import extraer_texto_pdf, resumir_memo


class TestSidocSync(unittest.TestCase):
    def test_extraer_doc_id_desde_verrad(self) -> None:
        url = "https://sidoc.unl.edu.ec/verradicado.php?verrad=20269010012345"
        self.assertEqual(extraer_doc_id(url), "20269010012345")

    def test_extraer_fecha_iso(self) -> None:
        self.assertEqual(extraer_fecha_iso("2026-12-04 15:20:00"), "2026-12-04")
        self.assertEqual(extraer_fecha_iso("04/12/2026"), "2026-12-04")

    def test_filtrar_solo_nuevos_cortocircuito(self) -> None:
        docs = [
            {"doc_id": "1001", "url": "u1"},
            {"doc_id": "1002", "url": "u2"},
        ]
        self.assertEqual(filtrar_solo_nuevos(docs, {"1001", "1002"}), [])
        nuevos = filtrar_solo_nuevos(docs, {"1001"})
        self.assertEqual(len(nuevos), 1)
        self.assertEqual(nuevos[0]["doc_id"], "1002")

    def test_extraer_texto_pdf_local(self) -> None:
        with TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "memo_prueba.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Memorando UNL-DBU-2026-0001-M de prueba.")
            doc.save(pdf_path)
            doc.close()

            txt = extraer_texto_pdf(pdf_path)
            self.assertIn("UNL-DBU-2026-0001-M", txt)
            self.assertEqual(len(calcular_sha256(pdf_path)), 64)

    def test_asegurar_carpeta_reutiliza_y_crea(self) -> None:
        service = MagicMock()
        list_mock = service.files.return_value.list
        list_mock.return_value.execute.side_effect = [
            {"files": [{"id": "root_sidoc", "webViewLink": "https://drive.google.com/drive/folders/root_sidoc"}]},
            {"files": []},
        ]
        service.files.return_value.create.return_value.execute.return_value = {
            "id": "sub_2026",
            "webViewLink": "https://drive.google.com/drive/folders/sub_2026",
        }

        folder_id, link = asegurar_carpeta(service, ["SIDOC_Memos", "2026-12"])
        self.assertEqual(folder_id, "sub_2026")
        self.assertIn("sub_2026", link)

    def test_resumir_memo_pdf_corrupto_no_falla(self) -> None:
        with TemporaryDirectory() as tmp:
            malo = Path(tmp) / "corrupto.pdf"
            malo.write_bytes(b"NO ES UN PDF VALIDO")
            res = resumir_memo(malo)
            self.assertIn("Resumen pendiente", res["resumen"])

    def test_imap_extraer_radicado_y_xoauth2(self) -> None:
        html = "<td>Memorando Nro. UNL-FEIRNNR-CT-2026-0789-M</td>"
        self.assertEqual(extraer_radicado_correo(html), "UNL-FEIRNNR-CT-2026-0789-M")
        self.assertEqual(extraer_radicado_correo("Correo normal sin memo"), "")
        auth = generar_xoauth2("docente@unl.edu.ec", "tok123")
        self.assertIn(b"user=docente@unl.edu.ec\x01auth=Bearer tok123", auth)

    def test_drive_papelera_y_resolucion_ids(self) -> None:
        service = MagicMock()
        mover_a_papelera_drive(service, "folder_123")
        restaurar_de_papelera_drive(service, "folder_123")
        eliminar_definitivo_drive(service, "folder_123")
        self.assertEqual(service.files.return_value.update.call_count, 2)
        self.assertEqual(service.files.return_value.delete.call_count, 1)

        # Memo normal borra carpeta completa; histórico borra solo su archivo individual
        self.assertEqual(
            _ids_drive_de_memo({"es_historico": False, "drive_folder_id": "fold_1", "memo_archivo": {"drive_file_id": "f1"}}),
            ["fold_1"],
        )
        self.assertEqual(
            _ids_drive_de_memo({"es_historico": True, "drive_folder_id": "fold_hist", "memo_archivo": {"drive_file_id": "f_hist"}}),
            ["f_hist"],
        )


if __name__ == "__main__":
    unittest.main()
