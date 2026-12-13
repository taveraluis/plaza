const alertsApi = "/api/notifications";
const toggle = document.getElementById("push-toggle");
const pushStatus = document.getElementById("push-status");
const swReady = navigator.serviceWorker?.register("/sw.js").then(() => navigator.serviceWorker.ready)
  .catch(() => null);

async function unsubscribeBrowser() {
  const registration = await swReady;
  const sub = await registration?.pushManager?.getSubscription();
  if (sub) await sub.unsubscribe();
}

async function logoutDevice() {
  await api("/api/auth/logout", {method: "POST"});
  try { await unsubscribeBrowser(); } finally { location.replace("/"); }
}

async function removeDevice(id) {
  await api(alertsApi + "/devices/" + id, {method: "DELETE"});
  if (id === toggle.dataset.device) await unsubscribeBrowser();
  location.reload();
}

async function setupPush() {
  const standalone = navigator.standalone || matchMedia("(display-mode: standalone)").matches;
  const tips = document.getElementById("install-tips");
  tips.hidden = standalone;
  const apple = /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (!window.isSecureContext) {
    pushStatus.textContent = "Abre Plaza con HTTPS para activar los avisos.";
    return;
  }
  if (apple && !standalone) {
    tips.open = true;
    pushStatus.textContent = "Agrega Plaza a inicio para recibir avisos en este dispositivo.";
    return;
  }
  const registration = await swReady;
  if (!registration?.pushManager || !window.Notification) {
    pushStatus.textContent = "Este navegador no admite avisos. Consulta tu historial en Plaza.";
    return;
  }
  if (!toggle.dataset.key) {
    pushStatus.textContent = "Los avisos no están disponibles por ahora.";
    return;
  }
  if (Notification.permission === "denied") {
    pushStatus.textContent = "Los avisos están bloqueados. Permítelos en los ajustes del navegador o del dispositivo y vuelve a cargar esta página.";
    return;
  }
  const existing = await registration.pushManager.getSubscription();
  const active = existing && toggle.dataset.device && Notification.permission === "granted";
  if (active) {
    await api(alertsApi + "/renew", {method:"PUT", body:JSON.stringify({
      ...existing.toJSON(), previous:existing.endpoint
    })});
  }
  toggle.hidden = false;
  toggle.textContent = active ? "Desactivar avisos" : "Activar avisos";
  pushStatus.textContent = active ? "Avisos activados." : "Recibe avisos incluso con Plaza cerrada.";
  toggle.onclick = async () => {
    toggle.disabled = true;
    try {
      if (active) return await removeDevice(toggle.dataset.device);
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        pushStatus.textContent = permission === "denied" ?
          "Permite los avisos en los ajustes de tu dispositivo y vuelve a cargar esta página." :
          "No se activaron los avisos.";
        return;
      }
      if (existing) await existing.unsubscribe();
      const sub = await registration.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(toggle.dataset.key)
      });
      await api(alertsApi + "/subscription", {method:"PUT", body:JSON.stringify(sub)});
      location.reload();
    } catch (err) {
      pushStatus.textContent = "No se pudieron activar o actualizar los avisos. " + err.message;
    } finally { toggle.disabled = false; }
  };
}

if (toggle) setupPush().catch(() => { pushStatus.textContent = "No se pudo comprobar el permiso. Vuelve a cargar la página."; });

document.querySelectorAll("[data-revoke]").forEach(button => {
  button.onclick = () => {
    if (confirm("¿Dejar de enviar avisos a este dispositivo?")) {
      removeDevice(button.dataset.revoke).catch(err => alert(err.message));
    }
  };
});

document.querySelectorAll("[data-pref]").forEach(input => {
  input.onchange = async () => {
    const status = document.getElementById("pref-result");
    input.disabled = true;
    try {
      await api(alertsApi + "/preferences/" + input.dataset.pref + "?enabled=" + input.checked, {method:"PUT"});
      status.textContent = "Preferencias guardadas.";
    } catch (err) {
      input.checked = !input.checked;
      status.textContent = err.message;
    } finally { input.disabled = false; }
  };
});

document.querySelectorAll("[data-open-cart]").forEach(link => {
  link.hidden = !cart(link.dataset.openCart).length;
});
document.querySelectorAll("[data-profile]").forEach(form => {
  form.onsubmit = async event => {
    event.preventDefault();
    const status = form.querySelector("[role=status]");
    const contact = form.action.endsWith("/contact");
    try {
      await api(form.action, {method:contact ? "PATCH" : "POST", body:JSON.stringify(formToJson(form))});
      if (!contact) form.reset();
      status.textContent = contact ? "Contacto guardado." : "Contraseña actualizada.";
    } catch (err) { status.textContent = err.message; }
  };
});

document.querySelector("[data-read-all]")?.addEventListener("click", async () => {
  try {
    await api(alertsApi + "/read", {method:"POST"});
    location.reload();
  } catch (err) { alert(err.message); }
});
document.querySelectorAll("[data-alert]").forEach(link => {
  link.onclick = () => {
    api(alertsApi + "/read?alert_id=" + link.dataset.alert, {method:"POST", keepalive:true}).catch(() => {});
  };
});
const badge = document.querySelector("[data-count]");
if (badge) {
  async function updateCount() {
    if (document.hidden) return;
    const {count} = await api(alertsApi + "/unread");
    badge.hidden = !count;
    badge.textContent = count;
    badge.parentElement.setAttribute("aria-label", "Notificaciones sin leer: " + count);
  }
  setInterval(() => updateCount().catch(() => {}), 45000);
  window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
  navigator.serviceWorker?.addEventListener("message", () => updateCount().catch(() => {}));
}
