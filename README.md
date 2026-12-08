# SIDOC Automatización (Plantilla gratuita para Docentes UNL)

Sistema privado y automático para que **cada vez que llegue un memorando nuevo a tu correo institucional** (`@unl.edu.ec`):
1. Se descarguen automáticamente el memo principal y todos sus anexos desde **SIDOC**.
2. Se guarden ordenados por año/mes y número de memo en tu **Google Drive** (`SIDOC_Memos/YYYY-MM/<Nro_Memo>/`).
3. Una IA (**Gemini Flash**) lea cada memo y cada anexo y te genere un **resumen corto**, detectando si requiere acción o tiene plazo.
4. Puedas ver y gestionar todo desde tu **Bandeja Ejecutiva Web / App** (instalable en PC y celular) con:
   - Vista tipo Outlook/Gmail (listado compacto + detalle al hacer clic).
   - Control de **Leído / No leído**.
   - Estados: **`PENDIENTE`**, **`TRAMITAR EN SIDOC`**, **`COMPLETADO`** y notas de seguimiento.
   - Filtros por **`HOY` · `SEMANA` · `MES` · `AÑO` · `TODOS`**, buscador y paginación de 10 en 10.
   - **Papelera (30 días)** sincronizada con Google Drive y botón de eliminación definitiva.
5. Todo funciona en silencio en segundo plano en tu PC (sin ventanas negras) y arranca **10 minutos** después de encender/iniciar sesión en Windows.

> **¿Cuánto cuesta?**
> - **Firebase (plan Spark gratuito):** \$0.
> - **Google Drive y Gmail:** \$0.
> - **Gemini API (`gemini-3.8-flash`):** **\$0** usando la capa gratuita de Google AI Studio (y si activas facturación, cuesta alrededor de **\$0.0013 USD por memo**, es decir, menos de 30 centavos al mes para 100 memos).

---

## Opción 1 (Recomendada para personas no técnicas): Que tu Asistente de IA lo instale por ti

1. Descarga este repositorio en tu PC (botón verde **Code → Download ZIP** y descomprímelo en una carpeta como `C:\SIDOC-Memos`).
2. Abre esa carpeta con un asistente de IA con acceso a tu computadora (por ejemplo **Google Antigravity**, **Cursor**, **Claude Code** o **VS Code + GitHub Copilot**).
3. Copia y pega exactamente este mensaje al asistente:

> *"Lee el archivo `README.md` de esta carpeta y guíame paso a paso para instalar y configurar todo desde cero en mi PC Windows con mi cuenta institucional `@unl.edu.ec`. Verifica primero si tengo Python, Node.js, Git y Firebase CLI instalados (y si falta algo, indícame cómo instalarlo). Luego instala `requirements.txt` y Chromium de Playwright, explícame paso a paso cómo obtener mi `GEMINI_API_KEY` gratuita en Google AI Studio, cómo crear el filtro y etiqueta `SIDOC` en Gmail, cómo crear mi proyecto gratuito en Firebase (Firestore + Hosting + Login Google), cómo obtener `serviceAccountKey.json` y `credentials_drive.json`, actualiza mi correo y proyecto en `.env`, `.firebaserc`, `firestore.rules` y `web/app.js`, despliega Firebase, realiza las pruebas unitarias y ejecuta `instalar_automatizacion.ps1`."*

---

## Opción 2: Guía manual paso a paso (desde cero)

### Paso 1 — Instalar los programas base en Windows
1. **Python (3.11 o superior):** descárgalo desde [python.org/downloads](https://www.python.org/downloads/).
   - **MUY IMPORTANTE:** en la primera pantalla del instalador marca la casilla **"Add Python to PATH"** antes de dar clic en *Install Now*.
2. **Node.js (LTS):** descárgalo desde [nodejs.org](https://nodejs.org/) e instálalo con las opciones por defecto.
3. **Abrir PowerShell** en la carpeta del proyecto (clic derecho dentro de la carpeta → *Abrir en Terminal*) e instalar las librerías necesarias:
   ```powershell
   pip install -r requirements.txt
   python -m playwright install chromium
   npm install -g firebase-tools
   ```

---

### Paso 2 — Obtener tu clave gratuita de Gemini (`GEMINI_API_KEY`)
Si aún no tienes una API Key de Gemini:
1. Entra a [Google AI Studio](https://aistudio.google.com/) e inicia sesión con tu cuenta Google.
2. En el menú izquierdo haz clic en **Get API key** → **Create API key**.
3. Copia esa clave (empieza por `AIza...`); la pegarás en el archivo `.env` en el Paso 6.

---

### Paso 3 — Crear la etiqueta y filtro `SIDOC` en tu Gmail
Esto hace que el sistema **solo** mire tus correos de SIDOC y nunca lea tus otros correos:
1. Abre tu Gmail institucional (`@unl.edu.ec`).
2. En la barra de búsqueda superior escribe `sidoc.noreply@unl.edu.ec` y haz clic en el ícono de **Mostrar opciones de búsqueda** (a la derecha de la barra).
3. Haz clic en **Crear filtro**.
4. Marca **Aplicar la etiqueta** → elige **Nueva etiqueta** → escríbela exactamente como **`SIDOC`** (en mayúsculas) → **Crear filtro**.

---

### Paso 4 — Crear tu proyecto privado y gratuito en Firebase
1. En PowerShell ejecuta:
   ```powershell
   firebase login
   ```
   *(Inicia sesión en el navegador con tu cuenta `@unl.edu.ec`).*
2. Entra a [Firebase Console](https://console.firebase.google.com/), haz clic en **Agregar proyecto** (ej. `sidoc-memos-tu-apellido`), desactiva Analytics si no lo necesitas y crea el proyecto.
3. Dentro de tu proyecto nuevo:
   - Ve a **Compilación → Firestore Database → Crear base de datos** → elige **Modo producción** y ubicación `us-east1` (o la más cercana).
   - Ve a **Compilación → Authentication → Comenzar → Proveedores de acceso → Google** → actívalo, pon tu correo de asistencia y guarda.
   - Ve a **Configuración del proyecto (ícono de engranaje) → Tus apps → Web (`</>`)** → registra una app (ej. `SIDOC Web`). Verás un bloque llamado `firebaseConfig` con `apiKey`, `authDomain`, `projectId`, `storageBucket`, `messagingSenderId`, `appId`.
   - En esa misma **Configuración del proyecto**, ve a la pestaña **Cuentas de servicio → Generar nueva clave privada** → descarga el archivo `.json` y guárdalo en la raíz del proyecto como **`serviceAccountKey.json`**.
4. Edita estos 3 archivos del proyecto con tus datos:
   - **`.firebaserc`:** reemplaza `TU_PROJECT_ID_FIREBASE` por el ID de tu proyecto Firebase.
   - **`firestore.rules`:** reemplaza `TU_CORREO@unl.edu.ec` por tu correo institucional exacto.
   - **`web/app.js`:** reemplaza `OWNER_EMAIL` por tu correo y pega tu `firebaseConfig`.
5. Despliega la base de datos, reglas de seguridad y tu página web:
   ```powershell
   firebase deploy
   ```
   Al terminar, te mostrará la dirección web de tu aplicación (ej. `https://tu-proyecto.web.app`).

---

### Paso 5 — Habilitar Google Drive y Gmail para tu script (`credentials_drive.json`)
1. Entra a [Google Cloud Console](https://console.cloud.google.com/) con tu cuenta `@unl.edu.ec` y selecciona arriba tu proyecto de Firebase.
2. Ve a **APIs y servicios → Biblioteca**, busca y habilita **Google Drive API**.
3. Ve a **Google Auth Platform (o Pantalla de consentimiento de OAuth)**:
   - Nombre de la app: `SIDOC Memos`.
   - Correo de asistencia: tu correo `@unl.edu.ec`.
   - Público: elige **Interno** (recomendado en cuentas `@unl.edu.ec` de Google Workspace para que no caduque cada 7 días). Si solo te aparece *Externo*, agrega tu correo en *Usuarios de prueba*.
4. Ve a **Clientes → Crear cliente → App de escritorio** → **Crear** → **Descargar JSON**.
5. Guarda ese archivo en la raíz del proyecto con el nombre **`credentials_drive.json`**.

---

### Paso 6 — Configurar tus contraseñas locales (`.env`)
1. Crea tu archivo `.env` copiando la plantilla:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Abre `.env` con el Bloc de notas y completa:
   - `SIDOC_USER`: tu correo institucional (`tu.correo@unl.edu.ec`).
   - `SIDOC_PASSWORD`: tu contraseña de SIDOC.
   - `SIDOC_TOTP_SECRET`: *(opcional, pero recomendado)* la clave secreta de tu app autenticadora (Google Authenticator / Authy) para que complete el 2FA automáticamente cuando caduque la sesión semanal. Si no la tienes, déjalo vacío y aprueba el 2FA en la ventana del navegador la primera vez.
   - `OWNER_EMAIL`: tu correo `@unl.edu.ec`.
   - `GEMINI_API_KEY`: la clave que creaste en el Paso 2.

---

### Paso 7 — Primera autorización y puesta en marcha
1. *(Opcional)* Si ya tenías PDFs descargados en `Downloads\histórico`, súbelos sin duplicar:
   ```powershell
   python -u migrar_historico.py
   ```
   *(Se abrirá el navegador una sola vez para autorizar Google Drive; acepta con tu cuenta `@unl.edu.ec`).*
2. Autoriza la escucha de Gmail (etiqueta `SIDOC`) una sola vez:
   ```powershell
   python -u imap_listener.py --once
   ```
3. Prueba la descarga de los últimos 7 días:
   ```powershell
   python -u descargar_memos.py --dias 7 --sync
   ```
4. Instala la automatización en Windows y el acceso directo en el Escritorio:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\instalar_automatizacion.ps1
   ```
   Esto deja configurado:
   - **`SIDOC_Mail_Listener`:** arranca en silencio **10 minutos** después de iniciar sesión y reacciona al instante cuando llegue un memo nuevo a tu etiqueta `SIDOC`.
   - **Acceso directo `Sincronizar Memos SIDOC`** en tu Escritorio para ejecución manual cuando quieras.
5. Abre la URL de tu app web (`https://tu-proyecto.web.app`) en Chrome o Edge, inicia sesión con tu correo y haz clic en **Instalar app** (en celular, *Agregar a pantalla de inicio*).

---

## Seguridad y Privacidad
- Los archivos `.env`, `serviceAccountKey.json`, `credentials_drive.json`, `token_drive.json`, `token_imap.json` y `sidoc_profile/` **jamás** se suben a la web ni a GitHub (están bloqueados en `.gitignore`).
- `firestore.rules` bloquea el acceso a cualquier persona que no sea tu correo institucional verificado.
- Los PDFs descargados temporalmente en tu PC se borran automáticamente tras subirse a Drive y resumirse.
