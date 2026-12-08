# SIDOC Automatización (Plantilla para Docentes UNL)

Sistema automático y privado para:
1. Descargar solo **memorandos y anexos nuevos** desde la bandeja *Recibidos* de SIDOC (UNL).
2. Subirlos ordenados por año/mes y número de memo a tu **Google Drive** (`SIDOC_Memos/YYYY-MM/<Nro_Memo>/`).
3. Generar un **resumen automático** del memo y de cada anexo con Gemini (`pymupdf` local + `gemini-3.8-flash` para gastar centavos o \$0 en Free Tier).
4. Gestionar tus trámites desde una **Bandeja Ejecutiva Web / PWA privada** tipo Outlook/Gmail (instalable en PC y celular) con lectura/no leído, filtros `HOY`/`SEMANA`/`MES`/`AÑO`, paginación de 10 en 10, estados (`PENDIENTE`, `TRAMITAR EN SIDOC`, `COMPLETADO`), notas y **Papelera con retención de 30 días** sincronizada con Google Drive.
5. Reaccionar **al instante y en silencio** (sin ventana negra) mediante **IMAP IDLE** sobre tu etiqueta `SIDOC` en Gmail (marcando cada correo como leído al procesarlo), más respaldo automático en Windows y acceso directo en el Escritorio.

---

## Opción 1: Pedirle a tu Asistente de IA que lo configure por ti

Si usas **Antigravity, Gemini, Claude Code, Cursor o GitHub Copilot**, clona o descarga este repositorio, ábrelo en tu editor y dale este prompt:

> *"Lee el archivo `README.md` de este proyecto y guíame paso a paso para configurarlo con mi cuenta institucional `@unl.edu.ec`: instala las dependencias de `requirements.txt` y Chromium de Playwright, ayúdame a crear mi `.env` a partir de `.env.example`, crea/configura mi proyecto personal en Firebase (Firestore + Hosting + Auth Google), actualiza mi correo en `firestore.rules`, `web/app.js` y `.firebaserc`, despliega Firestore y Hosting, y ejecuta `instalar_automatizacion.ps1`."*

---

## Opción 2: Instalación manual paso a paso (Windows)

### 1. Requisitos previos
- Python 3.11+
- Node.js + Firebase CLI (`npm install -g firebase-tools`)
- Cuenta de Google (ej. `@unl.edu.ec`) y una API Key gratuita de [Google AI Studio](https://aistudio.google.com/) (`GEMINI_API_KEY`).

### 2. Instalar dependencias
```powershell
pip install -r requirements.txt
python -m playwright install chromium
```

### 3. Configurar `.env`
Copia `.env.example` a `.env` y completa tus datos:
```powershell
Copy-Item .env.example .env
```
- `SIDOC_USER`, `SIDOC_PASSWORD` y `SIDOC_TOTP_SECRET` (opcional, si usas app TOTP para 2FA automático).
- `OWNER_EMAIL`: tu correo Google donde estarán tu Drive y tu panel web.
- `GEMINI_API_KEY`: tu clave de Google AI Studio.

### 4. Crear tu proyecto personal en Firebase
1. Inicia sesión con tu cuenta en Firebase CLI: `firebase login`.
2. Crea un proyecto nuevo en [Firebase Console](https://console.firebase.google.com/) (ej. `sidoc-memos-tu-nombre`).
3. Activa **Cloud Firestore** (modo producción) y **Authentication → Proveedores → Google**.
4. Registra una **Web App** en Firebase y copia su `firebaseConfig` junto con tu correo en:
   - `.firebaserc` (`TU_PROJECT_ID_FIREBASE`)
   - `firestore.rules` (`TU_CORREO@unl.edu.ec`)
   - `web/app.js` (`OWNER_EMAIL` y `firebaseConfig`)
5. En *Configuración del proyecto → Cuentas de servicio → Generar nueva clave privada*, descarga el JSON y guárdalo en la raíz del proyecto como `serviceAccountKey.json`.
6. Despliega reglas, índices y la web:
   ```powershell
   firebase deploy
   ```

### 5. Habilitar Google Drive API (`credentials_drive.json`)
1. En [Google Cloud Console](https://console.cloud.google.com/) (seleccionando tu proyecto Firebase), habilita **Google Drive API**.
2. Configura la **Pantalla de consentimiento de OAuth** (elige **Interno** si tu dominio Google Workspace lo permite, para que la autorización no caduque cada 7 días).
3. En **Clientes → Crear cliente → App de escritorio**, descarga el JSON y guárdalo en la raíz del proyecto como `credentials_drive.json`.

### 6. Filtro en Gmail (opcional, para reacción instantánea)
1. En tu Gmail institucional crea un filtro: `De: sidoc.noreply@unl.edu.ec` → **Aplicar etiqueta `SIDOC`**.
2. Ejecuta una vez `python -u imap_listener.py --once` para autorizar Gmail IMAP (genera `token_imap.json`).

### 7. Migración inicial (opcional) y automatización
- Si ya tienes PDFs descargados en `Downloads\histórico`:
  ```powershell
  python migrar_historico.py
  ```
- Probar sincronización de los últimos 7 días:
  ```powershell
  python -u descargar_memos.py --dias 7 --sync
  ```
- Crear las tareas silenciosas (`SIDOC_Mail_Listener` + `SIDOC_Sync_Diario`) y el acceso directo en el Escritorio:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\instalar_automatizacion.ps1
  ```

---

## Seguridad
- Nunca subas `.env`, `serviceAccountKey.json`, `credentials_drive.json`, `token_drive.json` ni `sidoc_profile/` a un repositorio (ya están bloqueados en `.gitignore`).
- Tus memos en Google Drive son privados y `firestore.rules` bloquea cualquier usuario distinto al correo que configuraste.
