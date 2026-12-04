import { initializeApp } from "https://www.gstatic.com/firebasejs/11.1.0/firebase-app.js";
import {
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  signInWithPopup,
  signOut,
} from "https://www.gstatic.com/firebasejs/11.1.0/firebase-auth.js";
import {
  collection,
  doc,
  getFirestore,
  onSnapshot,
  orderBy,
  query,
  serverTimestamp,
  updateDoc,
} from "https://www.gstatic.com/firebasejs/11.1.0/firebase-firestore.js";

const OWNER_EMAIL = "TU_CORREO@unl.edu.ec";
const ESTADOS = ["Pendiente", "Trámite especial", "Completo"];

const firebaseConfig = {
  apiKey: "TU_FIREBASE_API_KEY",
  authDomain: "TU_PROJECT_ID.firebaseapp.com",
  projectId: "TU_PROJECT_ID",
  storageBucket: "TU_PROJECT_ID.firebasestorage.app",
  messagingSenderId: "TU_MESSAGING_SENDER_ID",
  appId: "TU_FIREBASE_APP_ID",
};

const app = initializeApp(firebaseConfig);
const auth = getAuth(app);
const db = getFirestore(app);
const provider = new GoogleAuthProvider();
provider.setCustomParameters({ login_hint: OWNER_EMAIL });

const authView = document.getElementById("auth-view");
const appView = document.getElementById("app-view");
const userControls = document.getElementById("user-controls");
const userEmailEl = document.getElementById("user-email");
const authErrorEl = document.getElementById("auth-error");
const memosListEl = document.getElementById("memos-list");
const loadingEl = document.getElementById("loading-state");
const emptyEl = document.getElementById("empty-state");
const searchInput = document.getElementById("search-input");
const toggleHistorico = document.getElementById("toggle-historico");
const btnInstall = document.getElementById("btn-install");

let allMemos = [];
let activeFilter = "Todos";
let unsubscribeMemos = null;
let deferredInstallPrompt = null;

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
  btnInstall.classList.remove("hidden");
});

window.addEventListener("appinstalled", () => {
  deferredInstallPrompt = null;
  btnInstall.classList.add("hidden");
});

btnInstall.addEventListener("click", async () => {
  if (!deferredInstallPrompt) return;
  deferredInstallPrompt.prompt();
  await deferredInstallPrompt.userChoice;
  deferredInstallPrompt = null;
  btnInstall.classList.add("hidden");
});

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function safeHttpsUrl(url) {
  const s = String(url ?? "").trim();
  return s.startsWith("https://") ? s : "";
}

function updateStats() {
  const base = toggleHistorico.checked ? allMemos : allMemos.filter((m) => !m.es_historico);
  document.getElementById("count-todos").textContent = base.length;
  document.getElementById("count-pendiente").textContent = base.filter((m) => m.estado === "Pendiente").length;
  document.getElementById("count-especial").textContent = base.filter((m) => m.estado === "Trámite especial").length;
  document.getElementById("count-completo").textContent = base.filter((m) => m.estado === "Completo").length;
}

function renderMemos() {
  updateStats();
  const term = searchInput.value.trim().toLowerCase();
  const filtered = allMemos.filter((m) => {
    if (!toggleHistorico.checked && m.es_historico) return false;
    if (activeFilter !== "Todos" && m.estado !== activeFilter) return false;
    if (!term) return true;
    const texto = [
      m.radicado,
      m.asunto,
      m.comentario,
      m.memo_archivo?.resumen,
      ...(m.anexos || []).map((a) => `${a.nombre} ${a.resumen}`),
    ]
      .join(" ")
      .toLowerCase();
    return texto.includes(term);
  });

  loadingEl.classList.add("hidden");
  emptyEl.classList.toggle("hidden", filtered.length > 0);

  memosListEl.innerHTML = filtered
    .map((m) => {
      const memoUrl = safeHttpsUrl(m.memo_archivo?.drive_url || m.drive_folder_url);
      const anexosHtml =
        m.anexos && m.anexos.length > 0
          ? `<div class="anexos-box">
               <div class="anexos-title">Anexos (${m.anexos.length})</div>
               ${m.anexos
                 .map((ax) => {
                   const axUrl = safeHttpsUrl(ax.drive_url);
                   return `
                 <div class="anexo-item">
                   ${axUrl ? `<a href="${esc(axUrl)}" target="_blank" rel="noopener noreferrer">${esc(ax.nombre)}</a>` : `<span>${esc(ax.nombre)}</span>`}
                   <div class="anexo-desc">${esc(ax.resumen || "Archivo adjunto")}</div>
                 </div>`;
                 })
                 .join("")}
             </div>`
          : "";

      const tags = [
        m.memo_archivo?.requiere_accion ? `<span class="tag tag-accion">Requiere acción</span>` : "",
        m.memo_archivo?.plazo_detectado ? `<span class="tag tag-plazo">Plazo: ${esc(m.memo_archivo.plazo_detectado)}</span>` : "",
        m.es_historico ? `<span class="tag tag-hist">Histórico</span>` : "",
      ]
        .filter(Boolean)
        .join("");

      return `
        <article class="memo-card" data-id="${esc(m.id)}">
          <div class="memo-top">
            <span class="memo-radicado">${esc(m.radicado || m.id)}</span>
            <span class="memo-fecha">${esc(m.fecha_texto || m.fecha_iso || "")}</span>
          </div>
          <h3 class="memo-asunto">${esc(m.asunto || "Sin asunto")}</h3>

          ${tags ? `<div class="memo-meta">${tags}</div>` : ""}

          <p class="memo-resumen">${esc(m.memo_archivo?.resumen || "Sin resumen disponible.")}</p>

          ${anexosHtml}

          <div class="memo-footer">
            <div>
              ${memoUrl ? `<a class="btn btn-primary" href="${esc(memoUrl)}" target="_blank" rel="noopener noreferrer">Abrir documento</a>` : ""}
            </div>
            <div class="estado-group">
              ${ESTADOS.map(
                (est) => `<button class="estado-btn ${m.estado === est ? "active" : ""}" data-estado="${esc(est)}" type="button">${esc(est)}</button>`
              ).join("")}
            </div>
          </div>

          <div class="comentario-row">
            <input class="comentario-input" type="text" maxlength="5000" value="${esc(m.comentario || "")}" placeholder="Agregar nota de seguimiento..." />
            <button class="btn btn-outline btn-save-comment" type="button">Guardar</button>
            <span class="save-hint hidden">Guardado</span>
          </div>
        </article>`;
    })
    .join("");
}

memosListEl.addEventListener("click", async (e) => {
  const card = e.target.closest(".memo-card");
  if (!card) return;
  const id = card.dataset.id;

  const estadoBtn = e.target.closest(".estado-btn");
  if (estadoBtn) {
    const nuevoEstado = estadoBtn.dataset.estado;
    try {
      await updateDoc(doc(db, "memos", id), {
        estado: nuevoEstado,
        actualizado_en: serverTimestamp(),
      });
    } catch (err) {
      alert(`No se pudo actualizar el estado: ${err.message}`);
    }
    return;
  }

  const saveBtn = e.target.closest(".btn-save-comment");
  if (saveBtn) {
    const input = card.querySelector(".comentario-input");
    saveBtn.disabled = true;
    saveBtn.textContent = "Guardando...";
    try {
      await updateDoc(doc(db, "memos", id), {
        comentario: input.value.trim(),
        actualizado_en: serverTimestamp(),
      });
    } catch (err) {
      alert(`No se pudo guardar el comentario: ${err.message}`);
    } finally {
      const currentBtn = memosListEl.querySelector(`.memo-card[data-id="${CSS.escape(id)}"] .btn-save-comment`);
      if (currentBtn) {
        currentBtn.disabled = false;
        currentBtn.textContent = "Guardado ✓";
        setTimeout(() => {
          const btnLater = memosListEl.querySelector(`.memo-card[data-id="${CSS.escape(id)}"] .btn-save-comment`);
          if (btnLater) btnLater.textContent = "Guardar";
        }, 1800);
      }
    }
  }
});

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeFilter = btn.dataset.filter;
    renderMemos();
  });
});

searchInput.addEventListener("input", renderMemos);
toggleHistorico.addEventListener("change", renderMemos);

document.getElementById("btn-login").addEventListener("click", async () => {
  authErrorEl.classList.add("hidden");
  try {
    await signInWithPopup(auth, provider);
  } catch (err) {
    authErrorEl.textContent = err.message;
    authErrorEl.classList.remove("hidden");
  }
});

document.getElementById("btn-logout").addEventListener("click", () => signOut(auth));

onAuthStateChanged(auth, async (user) => {
  if (unsubscribeMemos) {
    unsubscribeMemos();
    unsubscribeMemos = null;
  }

  if (!user) {
    authView.classList.remove("hidden");
    appView.classList.add("hidden");
    userControls.classList.add("hidden");
    return;
  }

  if ((user.email || "").toLowerCase() !== OWNER_EMAIL) {
    authErrorEl.textContent = `Acceso denegado para ${user.email}. Solo ${OWNER_EMAIL} está autorizado.`;
    authErrorEl.classList.remove("hidden");
    await signOut(auth);
    return;
  }

  userEmailEl.textContent = user.email;
  authView.classList.add("hidden");
  appView.classList.remove("hidden");
  userControls.classList.remove("hidden");

  const q = query(collection(db, "memos"), orderBy("fecha_iso", "desc"));
  unsubscribeMemos = onSnapshot(
    q,
    (snap) => {
      allMemos = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
      renderMemos();
    },
    (err) => {
      loadingEl.textContent = `Error al cargar trámites: ${err.message}`;
      loadingEl.classList.remove("hidden");
    }
  );
});
