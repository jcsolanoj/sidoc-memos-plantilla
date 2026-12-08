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
  where,
} from "https://www.gstatic.com/firebasejs/11.1.0/firebase-firestore.js";

const OWNER_EMAIL = "TU_CORREO@unl.edu.ec";
const ESTADOS = ["PENDIENTE", "TRAMITAR EN SIDOC", "COMPLETADO"];
const PAGE_SIZE = 10;
const RETENCION_DIAS = 30;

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

// DOM refs
const authView = document.getElementById("auth-view");
const appView = document.getElementById("app-view");
const userControls = document.getElementById("user-controls");
const userEmailEl = document.getElementById("user-email");
const authErrorEl = document.getElementById("auth-error");
const memosListEl = document.getElementById("memos-list");
const loadingEl = document.getElementById("loading-state");
const emptyEl = document.getElementById("empty-state");
const searchInput = document.getElementById("search-input");
const toggleUnread = document.getElementById("toggle-unread");
const toggleHistorico = document.getElementById("toggle-historico");
const btnInstall = document.getElementById("btn-install");
const splitLayout = document.getElementById("split-layout");
const detailPlaceholder = document.getElementById("detail-placeholder");
const detailContent = document.getElementById("detail-content");
const resultsCountText = document.getElementById("results-count-text");
const unreadSummaryText = document.getElementById("unread-summary-text");
const paginationBar = document.getElementById("pagination-bar");
const pageIndicator = document.getElementById("page-indicator");
const btnPrevPage = document.getElementById("btn-prev-page");
const btnNextPage = document.getElementById("btn-next-page");
const confirmDialog = document.getElementById("confirm-dialog");
const confirmTitle = document.getElementById("confirm-title");
const confirmMessage = document.getElementById("confirm-message");
const confirmAcceptBtn = document.getElementById("confirm-accept-btn");

// Estado en memoria (al cerrar y reabrir la app siempre empieza todo cerrado)
let periodMemos = [];
let trashMemos = [];
let activeView = "inbox"; // "inbox" | "trash"
let activeEstado = "Todos";
let activePeriod = "MES"; // "HOY" | "SEMANA" | "MES" | "ANIO" | "TODOS"
let currentPage = 1;
let selectedId = null;
let unsubPeriod = null;
let unsubTrash = null;
let deferredInstallPrompt = null;
let pendingConfirmAction = null;

// Service Worker & PWA Install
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

// Fallback de light-dismiss en <dialog closedby="any"> para Safari
if (!("closedBy" in HTMLDialogElement.prototype)) {
  const outside = (e, dlg) => {
    const r = dlg.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  let pressedOutside = false;
  confirmDialog.addEventListener("pointerdown", (e) => {
    pressedOutside = outside(e, confirmDialog);
  });
  confirmDialog.addEventListener("pointerup", (e) => {
    if (pressedOutside && outside(e, confirmDialog)) confirmDialog.close("");
  });
}

confirmDialog.addEventListener("close", async () => {
  const choice = confirmDialog.returnValue;
  confirmDialog.returnValue = "";
  const action = pendingConfirmAction;
  pendingConfirmAction = null;
  if (choice === "confirm" && typeof action === "function") {
    await action();
  }
});

function askConfirm({ title, message, confirmLabel = "Confirmar", onConfirm }) {
  confirmTitle.textContent = title;
  confirmMessage.textContent = message;
  confirmAcceptBtn.textContent = confirmLabel;
  pendingConfirmAction = onConfirm;
  confirmDialog.showModal();
}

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

function normalizeEstado(estado) {
  if (estado === "Pendiente") return "PENDIENTE";
  if (estado === "Trámite especial") return "TRAMITAR EN SIDOC";
  if (estado === "Completo") return "COMPLETADO";
  return ESTADOS.includes(estado) ? estado : "PENDIENTE";
}

function statusClass(estado) {
  const norm = normalizeEstado(estado);
  if (norm === "TRAMITAR EN SIDOC") return "status-TRAMITAR";
  if (norm === "COMPLETADO") return "status-COMPLETADO";
  return "status-PENDIENTE";
}

function getPeriodStartIso(period) {
  const now = new Date();
  const toIso = (d) => {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  };
  if (period === "HOY") return toIso(now);
  if (period === "SEMANA") {
    const d = new Date(now);
    d.setDate(d.getDate() - 7);
    return toIso(d);
  }
  if (period === "MES") {
    const d = new Date(now);
    d.setDate(d.getDate() - 30);
    return toIso(d);
  }
  if (period === "ANIO") {
    return `${now.getFullYear()}-01-01`;
  }
  return null;
}

function formatShortDate(fechaIso) {
  if (!fechaIso) return "";
  const parts = String(fechaIso).split("-");
  if (parts.length !== 3) return fechaIso;
  const meses = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  const m = parseInt(parts[1], 10) - 1;
  return `${parts[2]} ${meses[m] || parts[1]}`;
}

function diasRestantesPapelera(m) {
  const ts = m.papelera_desde;
  if (!ts || typeof ts.toDate !== "function") return RETENCION_DIAS;
  const diffMs = Date.now() - ts.toDate().getTime();
  const pasados = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  return Math.max(0, RETENCION_DIAS - pasados);
}

function getSourceList() {
  if (activeView === "trash") {
    return trashMemos.filter((m) => !m.eliminar_definitivo);
  }
  return periodMemos.filter((m) => !m.en_papelera && !m.eliminar_definitivo);
}

function getFilteredList() {
  const source = getSourceList();
  const term = searchInput.value.trim().toLowerCase();

  return source.filter((m) => {
    if (activeView === "inbox") {
      if (!toggleHistorico.checked && m.es_historico) return false;
      if (activeEstado !== "Todos" && normalizeEstado(m.estado) !== activeEstado) return false;
      if (toggleUnread.checked && m.leido === true) return false;
    }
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
}

function updateCounts() {
  const inboxBase = periodMemos.filter(
    (m) => !m.en_papelera && !m.eliminar_definitivo && (toggleHistorico.checked || !m.es_historico)
  );
  document.getElementById("count-todos").textContent = inboxBase.length;
  document.getElementById("count-pendiente").textContent = inboxBase.filter(
    (m) => normalizeEstado(m.estado) === "PENDIENTE"
  ).length;
  document.getElementById("count-sidoc").textContent = inboxBase.filter(
    (m) => normalizeEstado(m.estado) === "TRAMITAR EN SIDOC"
  ).length;
  document.getElementById("count-completado").textContent = inboxBase.filter(
    (m) => normalizeEstado(m.estado) === "COMPLETADO"
  ).length;
  document.getElementById("count-papelera").textContent = trashMemos.filter(
    (m) => !m.eliminar_definitivo
  ).length;
}

function renderListAndDetail() {
  updateCounts();
  const filtered = getFilteredList();
  const total = filtered.length;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (currentPage > totalPages) currentPage = totalPages;

  const startIdx = (currentPage - 1) * PAGE_SIZE;
  const pageItems = filtered.slice(startIdx, startIdx + PAGE_SIZE);

  // Resumen de resultados tras aplicar filtros
  if (total === 0) {
    resultsCountText.textContent = "0 resultados encontrados con los filtros actuales";
  } else {
    const endIdx = Math.min(startIdx + PAGE_SIZE, total);
    resultsCountText.textContent = `Mostrando ${startIdx + 1}–${endIdx} de ${total} resultado${total === 1 ? "" : "s"}`;
  }

  if (activeView === "inbox") {
    const unreadCount = filtered.filter((m) => m.leido !== true).length;
    unreadSummaryText.textContent = unreadCount > 0 ? `${unreadCount} sin leer` : "Todo leído";
  } else {
    unreadSummaryText.textContent = "Se purgan automáticamente a los 30 días";
  }

  loadingEl.classList.add("hidden");
  emptyEl.classList.toggle("hidden", total > 0);
  paginationBar.classList.toggle("hidden", total <= PAGE_SIZE);
  pageIndicator.textContent = `Página ${currentPage} de ${totalPages}`;
  btnPrevPage.disabled = currentPage <= 1;
  btnNextPage.disabled = currentPage >= totalPages;

  memosListEl.innerHTML = pageItems
    .map((m) => {
      const isSelected = m.id === selectedId;
      const isRead = m.leido === true;
      const normEstado = normalizeEstado(m.estado);
      const anexosCount = (m.anexos || []).length;
      const chipHtml =
        activeView === "trash"
          ? `<span class="status-chip status-PAPELERA">Quedan ${diasRestantesPapelera(m)} d</span>`
          : `<span class="status-chip ${statusClass(normEstado)}">${esc(normEstado)}</span>`;

      return `
        <li class="mail-row ${isRead ? "read" : "unread"} ${isSelected ? "selected" : ""}"
            role="option"
            aria-selected="${isSelected ? "true" : "false"}"
            data-id="${esc(m.id)}">
          <span class="unread-indicator" title="${isRead ? "Leído" : "Sin leer"}"></span>
          <div class="mail-row-body">
            <div class="mail-row-top">
              <span class="mail-radicado">${esc(m.radicado || m.id)}</span>
              <span class="mail-date">${esc(formatShortDate(m.fecha_iso))}</span>
            </div>
            <div class="mail-subject">${esc(m.asunto || "Sin asunto")}</div>
            <div class="mail-row-bottom">
              ${chipHtml}
              <span class="mail-extras">
                ${anexosCount > 0 ? `<span>Anexos: ${anexosCount}</span>` : ""}
                ${m.comentario ? `<span>· Nota</span>` : ""}
              </span>
            </div>
          </div>
        </li>`;
    })
    .join("");

  renderDetail(filtered);
}

function renderDetail(filteredList) {
  const currentMemo = selectedId ? filteredList.find((m) => m.id === selectedId) : null;
  if (!currentMemo) {
    selectedId = null;
    splitLayout.classList.remove("mobile-detail-open");
    detailPlaceholder.classList.remove("hidden");
    detailContent.classList.add("hidden");
    detailContent.innerHTML = "";
    return;
  }

  detailPlaceholder.classList.add("hidden");
  detailContent.classList.remove("hidden");
  splitLayout.classList.add("mobile-detail-open");

  const normEstado = normalizeEstado(currentMemo.estado);
  const memoUrl = safeHttpsUrl(currentMemo.memo_archivo?.drive_url || currentMemo.drive_folder_url);
  const isTrash = currentMemo.en_papelera === true;
  const isRead = currentMemo.leido === true;

  const tags = [
    currentMemo.memo_archivo?.requiere_accion ? `<span class="tag tag-accion">Requiere acción</span>` : "",
    currentMemo.memo_archivo?.plazo_detectado
      ? `<span class="tag tag-plazo">Plazo: ${esc(currentMemo.memo_archivo.plazo_detectado)}</span>`
      : "",
    currentMemo.es_historico ? `<span class="tag tag-hist">Histórico</span>` : "",
  ]
    .filter(Boolean)
    .join("");

  const anexosHtml =
    currentMemo.anexos && currentMemo.anexos.length > 0
      ? `<div class="detail-section-label">Anexos (${currentMemo.anexos.length})</div>
         <div class="anexos-list">
           ${currentMemo.anexos
             .map((ax) => {
               const axUrl = safeHttpsUrl(ax.drive_url);
               return `
                 <div class="anexo-card">
                   ${axUrl ? `<a href="${esc(axUrl)}" target="_blank" rel="noopener noreferrer">${esc(ax.nombre)}</a>` : `<strong>${esc(ax.nombre)}</strong>`}
                   <div class="anexo-desc">${esc(ax.resumen || "Archivo adjunto")}</div>
                 </div>`;
             })
             .join("")}
         </div>`
      : "";

  const trashBanner = isTrash
    ? `<div class="trash-banner">
         <span>En papelera · Se eliminará definitivamente de Drive y Firebase en <strong>${diasRestantesPapelera(currentMemo)} días</strong>.</span>
         <div>
           <button class="btn btn-outline btn-sm" data-action="restore" type="button">Restaurar</button>
           <button class="btn btn-danger btn-sm" data-action="purge" type="button">Eliminar ahora</button>
         </div>
       </div>`
    : "";

  detailContent.innerHTML = `
    <div class="detail-toolbar">
      <div class="detail-toolbar-left">
        <button class="btn btn-outline btn-sm btn-back-mobile" data-action="close-detail" type="button">← Volver</button>
        <button class="btn btn-outline btn-sm" data-action="toggle-read" type="button">
          ${isRead ? "Marcar como no leído" : "Marcar como leído"}
        </button>
      </div>
      <div class="detail-toolbar-right">
        ${!isTrash ? `<button class="btn btn-danger-outline btn-sm" data-action="trash" type="button">Mover a papelera</button>` : ""}
        <button class="btn btn-outline btn-sm" data-action="close-detail" type="button">Cerrar</button>
      </div>
    </div>

    ${trashBanner}

    <div>
      <span class="detail-radicado">${esc(currentMemo.radicado || currentMemo.id)}</span>
      <span class="detail-date">${esc(currentMemo.fecha_texto || currentMemo.fecha_iso || "")}</span>
    </div>
    <h2 class="detail-subject">${esc(currentMemo.asunto || "Sin asunto")}</h2>

    ${tags ? `<div class="detail-tags">${tags}</div>` : ""}

    <div class="detail-section-label">Resumen</div>
    <p class="detail-summary">${esc(currentMemo.memo_archivo?.resumen || "Sin resumen disponible.")}</p>

    <div class="detail-doc-actions">
      ${memoUrl ? `<a class="btn btn-primary" href="${esc(memoUrl)}" target="_blank" rel="noopener noreferrer">Abrir documento en Drive</a>` : ""}
    </div>

    ${anexosHtml}

    <div class="detail-section-label">Estado del trámite</div>
    <div class="estado-group">
      ${ESTADOS.map(
        (est) => `<button class="estado-btn ${normEstado === est ? "active" : ""}" data-estado="${esc(est)}" type="button">${esc(est)}</button>`
      ).join("")}
    </div>

    <div class="detail-section-label">Notas de seguimiento</div>
    <div class="notes-box">
      <textarea id="detail-notes" class="notes-textarea" maxlength="5000" placeholder="Escribe un comentario o avance...">${esc(currentMemo.comentario || "")}</textarea>
      <div class="notes-actions">
        <button class="btn btn-primary btn-sm" data-action="save-notes" type="button">Guardar nota</button>
        <span id="notes-save-status" class="save-status"></span>
      </div>
    </div>
  `;
}

// Selección de un memo en la lista
memosListEl.addEventListener("click", async (e) => {
  const row = e.target.closest(".mail-row");
  if (!row) return;
  const id = row.dataset.id;
  selectedId = id;

  const target = getSourceList().find((m) => m.id === id);
  renderListAndDetail();

  if (target && target.leido !== true) {
    try {
      await updateDoc(doc(db, "memos", id), {
        leido: true,
        actualizado_en: serverTimestamp(),
      });
    } catch (err) {
      console.error("No se pudo marcar como leído:", err);
    }
  }
});

// Acciones dentro del panel de detalle
detailContent.addEventListener("click", async (e) => {
  if (!selectedId) return;
  const id = selectedId;
  const currentMemo = getSourceList().find((m) => m.id === id);
  if (!currentMemo) return;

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

  const actionBtn = e.target.closest("[data-action]");
  if (!actionBtn) return;
  const action = actionBtn.dataset.action;

  if (action === "close-detail") {
    selectedId = null;
    renderListAndDetail();
    return;
  }

  if (action === "toggle-read") {
    const nextRead = !(currentMemo.leido === true);
    try {
      await updateDoc(doc(db, "memos", id), {
        leido: nextRead,
        actualizado_en: serverTimestamp(),
      });
    } catch (err) {
      alert(`No se pudo cambiar estado de lectura: ${err.message}`);
    }
    return;
  }

  if (action === "save-notes") {
    const textarea = document.getElementById("detail-notes");
    actionBtn.disabled = true;
    actionBtn.textContent = "Guardando...";
    try {
      await updateDoc(doc(db, "memos", id), {
        comentario: textarea.value.trim(),
        actualizado_en: serverTimestamp(),
      });
      const statusEl = document.getElementById("notes-save-status");
      if (statusEl) {
        statusEl.textContent = "Guardado ✓";
        setTimeout(() => {
          const el = document.getElementById("notes-save-status");
          if (el) el.textContent = "";
        }, 2000);
      }
    } catch (err) {
      alert(`No se pudo guardar la nota: ${err.message}`);
    } finally {
      const btnNow = detailContent.querySelector('[data-action="save-notes"]');
      if (btnNow) {
        btnNow.disabled = false;
        btnNow.textContent = "Guardar nota";
      }
    }
    return;
  }

  if (action === "trash") {
    askConfirm({
      title: "Mover a la papelera",
      message: `¿Mover "${currentMemo.radicado || id}" a la papelera? También se enviará a la papelera de Google Drive y podrás restaurarlo durante 30 días.`,
      confirmLabel: "Mover a papelera",
      onConfirm: async () => {
        try {
          await updateDoc(doc(db, "memos", id), {
            en_papelera: true,
            papelera_desde: serverTimestamp(),
            actualizado_en: serverTimestamp(),
          });
          selectedId = null;
        } catch (err) {
          alert(`No se pudo mover a papelera: ${err.message}`);
        }
      },
    });
    return;
  }

  if (action === "restore") {
    try {
      await updateDoc(doc(db, "memos", id), {
        en_papelera: false,
        papelera_desde: null,
        actualizado_en: serverTimestamp(),
      });
      selectedId = null;
    } catch (err) {
      alert(`No se pudo restaurar el memorando: ${err.message}`);
    }
    return;
  }

  if (action === "purge") {
    askConfirm({
      title: "Eliminar definitivamente",
      message: `¿Eliminar permanentemente "${currentMemo.radicado || id}" de Firebase y Google Drive? Esta acción no se puede deshacer y el memo no volverá a descargarse.`,
      confirmLabel: "Eliminar definitivamente",
      onConfirm: async () => {
        try {
          await updateDoc(doc(db, "memos", id), {
            eliminar_definitivo: true,
            actualizado_en: serverTimestamp(),
          });
          selectedId = null;
        } catch (err) {
          alert(`No se pudo solicitar la eliminación definitiva: ${err.message}`);
        }
      },
    });
  }
});

// Navegación de pestañas (Estados / Papelera)
document.querySelectorAll(".nav-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".nav-tab").forEach((t) => t.setAttribute("aria-selected", "false"));
    tab.setAttribute("aria-selected", "true");
    activeView = tab.dataset.view;
    activeEstado = tab.dataset.estado;
    currentPage = 1;
    selectedId = null;
    renderListAndDetail();
  });
});

// Filtro de periodo (HOY / SEMANA / MES / AÑO / TODOS)
document.querySelectorAll(".period-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".period-btn").forEach((b) => {
      b.classList.remove("active");
      b.setAttribute("aria-pressed", "false");
    });
    btn.classList.add("active");
    btn.setAttribute("aria-pressed", "true");
    activePeriod = btn.dataset.period;
    currentPage = 1;
    selectedId = null;
    subscribePeriodQuery();
  });
});

searchInput.addEventListener("input", () => {
  currentPage = 1;
  renderListAndDetail();
});

toggleUnread.addEventListener("change", () => {
  currentPage = 1;
  renderListAndDetail();
});

toggleHistorico.addEventListener("change", () => {
  currentPage = 1;
  renderListAndDetail();
});

btnPrevPage.addEventListener("click", () => {
  if (currentPage > 1) {
    currentPage -= 1;
    renderListAndDetail();
  }
});

btnNextPage.addEventListener("click", () => {
  currentPage += 1;
  renderListAndDetail();
});

function subscribePeriodQuery() {
  if (unsubPeriod) {
    unsubPeriod();
    unsubPeriod = null;
  }
  loadingEl.classList.remove("hidden");
  const startIso = getPeriodStartIso(activePeriod);
  const colRef = collection(db, "memos");
  const q = startIso
    ? query(colRef, where("fecha_iso", ">=", startIso), orderBy("fecha_iso", "desc"))
    : query(colRef, orderBy("fecha_iso", "desc"));

  unsubPeriod = onSnapshot(
    q,
    (snap) => {
      periodMemos = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
      renderListAndDetail();
    },
    (err) => {
      loadingEl.textContent = `Error al cargar trámites: ${err.message}`;
      loadingEl.classList.remove("hidden");
    }
  );
}

function subscribeTrashQuery() {
  if (unsubTrash) {
    unsubTrash();
    unsubTrash = null;
  }
  const q = query(collection(db, "memos"), where("en_papelera", "==", true));
  unsubTrash = onSnapshot(
    q,
    (snap) => {
      trashMemos = snap.docs
        .map((d) => ({ id: d.id, ...d.data() }))
        .sort((a, b) => String(b.fecha_iso || "").localeCompare(String(a.fecha_iso || "")));
      renderListAndDetail();
    },
    (err) => {
      console.error("Error cargando papelera:", err);
    }
  );
}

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
  if (unsubPeriod) {
    unsubPeriod();
    unsubPeriod = null;
  }
  if (unsubTrash) {
    unsubTrash();
    unsubTrash = null;
  }
  selectedId = null;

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

  subscribePeriodQuery();
  subscribeTrashQuery();
});
