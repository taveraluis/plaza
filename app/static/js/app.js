function cartKey(shopId) {
  return `plaza-cart-${shopId}`;
}
function cart(shopId) {
  try { return JSON.parse(localStorage.getItem(cartKey(shopId)) || "[]"); }
  catch { return []; }
}
function saveCart(shopId, items) {
  localStorage.setItem(cartKey(shopId), JSON.stringify(items));
  const n = items.reduce((s, i) => s + i.quantity, 0);
  document.querySelectorAll(`[data-cart-count][data-shop-id="${shopId}"]`).forEach((el) => {
    el.textContent = n ? `(${n})` : "";
  });
}
function addToCart(shopId, listingId, quantity, variantId) {
  const items = cart(shopId);
  const found = items.find((i) => i.listing_id === listingId && (i.variant_id || null) === (variantId || null));
  if (found) found.quantity += quantity;
  else items.push({ listing_id: listingId, quantity, variant_id: variantId || null });
  saveCart(shopId, items);
}
function detail(payload) {
  if (!payload) return "Algo salió mal.";
  if (typeof payload === "string") return payload;
  if (payload.message) {
    const extras = (payload.conflicts || []).map((c) => `${c.name}: ${c.error}`).join(" ");
    return `${payload.message} ${extras}`.trim();
  }
  if (Array.isArray(payload)) return payload.map((e) => e.msg || JSON.stringify(e)).join(" ");
  return JSON.stringify(payload);
}
async function api(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(url, {
    credentials: "same-origin",
    ...options,
    headers,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(detail(data.detail));
  return data;
}
function formToJson(form) {
  const data = {};
  const numeric = [
    "unit_price", "min_order_qty", "shipping_flat_cost", "preferential_after_qty",
    "preferential_unit_price", "catalog_id", "weekday", "business_id", "category_id",
    "selling_business_id", "quoted_price", "stock", "duration_minutes", "lead_time_hours",
  ];
  for (const el of form.elements) {
    if (!el.name || el.disabled) continue;
    if (el.type === "checkbox") {
      data[el.name] = el.checked;
      continue;
    }
    if (el.name === "restricted_buyer_ids") {
      data.restricted_buyer_ids = String(el.value).split(",").map((s) => Number(s.trim())).filter(Boolean);
      continue;
    }
    if (el.name === "lines") {
      data.items = String(el.value).split(",").map((part) => {
        const [listing_id, quantity] = part.split(":").map((s) => Number(s.trim()));
        return { listing_id, quantity };
      }).filter((row) => row.listing_id && row.quantity);
      continue;
    }
    if (el.value === "" && (el.name === "password" || el.name === "slug" || el.name === "description" || el.name === "business_role")) {
      continue;
    }
    if (el.name === "business_id" && el.value === "") {
      data.business_id = null;
      continue;
    }
    if (numeric.includes(el.name)) {
      data[el.name] = el.value === "" ? null : Number(el.value);
      continue;
    }
    data[el.name] = el.value;
  }
  return data;
}

document.querySelectorAll("[data-cart-count][data-shop-id]").forEach((el) => {
  saveCart(Number(el.dataset.shopId), cart(Number(el.dataset.shopId)));
});

document.addEventListener("click", (event) => {
  const add = event.target.closest("[data-add]");
  if (add) {
    const shopId = Number(add.dataset.shop);
    const id = Number(add.dataset.id);
    const min = Number(add.dataset.min || 1);
    let qty = min;
    if (add.dataset.qtyFrom) {
      qty = Number(document.getElementById(add.dataset.qtyFrom).value || min);
    }
    let variantId = null;
    if (add.dataset.variantFrom) {
      const sel = document.getElementById(add.dataset.variantFrom);
      if (sel && sel.value) variantId = Number(sel.value);
    }
    if (!Number.isInteger(qty) || qty < min) {
      document.getElementById(add.dataset.qtyFrom)?.reportValidity();
      return;
    }
    addToCart(shopId, id, qty, variantId);
    const original = add.textContent;
    add.textContent = "Agregado";
    setTimeout(() => { add.textContent = original; }, 900);
  }
  if (event.target.closest("[data-logout]")) {
    api("/api/auth/logout", { method: "POST" }).finally(() => { window.location = "/"; });
  }
  const del = event.target.closest("[data-delete]");
  if (del && confirm("¿Borrar este registro?")) {
    api(del.dataset.delete, { method: "DELETE" }).then(() => location.reload()).catch((err) => alert(err.message));
  }
  const cancel = event.target.closest("[data-cancel-order]");
  if (cancel) {
    api(`/api/orders/${cancel.dataset.cancelOrder}`, { method: "PATCH", body: JSON.stringify({ status: "cancelled" }) })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
  const delOrder = event.target.closest("[data-delete-order]");
  if (delOrder && confirm("¿Borrar este pedido pendiente?")) {
    api(`/api/orders/${delOrder.dataset.deleteOrder}`, { method: "DELETE" })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
  const skip = event.target.closest("[data-skip-recurring]");
  if (skip) {
    api(`/api/recurring/${skip.dataset.skipRecurring}`, { method: "PATCH", body: JSON.stringify({ skip_next: true }) })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
  const delRec = event.target.closest("[data-delete-recurring]");
  if (delRec && confirm("¿Borrar este pedido semanal?")) {
    api(`/api/recurring/${delRec.dataset.deleteRecurring}`, { method: "DELETE" })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
  const promote = event.target.closest("[data-promote]");
  if (promote) {
    api(`/api/business/users/${promote.dataset.promote}`, { method: "PATCH", body: JSON.stringify({ business_role: "admin" }) })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
  const demote = event.target.closest("[data-demote-self]");
  if (demote && confirm("¿Bajarte a encargado? Debe quedar otro administrador.")) {
    api(`/api/business/users/${demote.dataset.demoteSelf}`, { method: "PATCH", body: JSON.stringify({ business_role: "manager" }) })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
  const dismiss = event.target.closest("[data-dismiss-notice]");
  if (dismiss) {
    api(`/api/notifications/notices/${dismiss.dataset.dismissNotice}/dismiss`, { method: "POST" })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
  const accept = event.target.closest("[data-accept-commission]");
  if (accept) {
    api(`/api/commissions/${accept.dataset.acceptCommission}/accept`, { method: "POST" })
      .then(() => location.reload()).catch((err) => alert(err.message));
  }
});

document.querySelectorAll("[data-auth-form]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const err = form.querySelector("[data-error]");
    try {
      await api(form.getAttribute("action"), { method: "POST", body: JSON.stringify(formToJson(form)) });
      const shop = new URLSearchParams(location.search).get("cart");
      window.location = shop && /^[a-z0-9-]+$/.test(shop) ? `/shops/${shop}/cart` : "/account";
    } catch (e) {
      err.hidden = false;
      err.textContent = e.message;
    }
  });
});

document.querySelectorAll("[data-json-form]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await api(form.getAttribute("action"), {
        method: (form.getAttribute("method") || "POST").toUpperCase(),
        body: JSON.stringify(formToJson(form)),
      });
      location.reload();
    } catch (e) {
      alert(e.message);
    }
  });
});

document.querySelectorAll("[data-upload]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = new FormData(form);
    try {
      await api(form.getAttribute("action"), { method: "POST", body });
      location.reload();
    } catch (e) {
      alert(e.message);
    }
  });
});

let quoteVersion = 0;

async function renderCart() {
  const root = document.getElementById("cart-root");
  if (!root) return;
  const version = ++quoteVersion;
  const shopId = Number(root.dataset.shopId);
  const items = cart(shopId);
  const form = document.getElementById("checkout-form");
  if (form) {
    form.hidden = !items.length;
    form.querySelector("button").disabled = true;
  }
  if (!items.length) {
    root.textContent = "El carrito está vacío.";
    return;
  }
  const scheduled = form?.scheduled_at?.value;
  try {
    const quote = await api("/api/orders/quote", {
      method: "POST",
      body: JSON.stringify({
        selling_business_id: shopId,
        items,
        wants_shipping: Boolean(form?.wants_shipping?.checked),
        scheduled_at: scheduled ? new Date(scheduled).toISOString() : null,
      }),
    });
    if (version !== quoteVersion) return;
    root.replaceChildren();
    for (const [index, item] of items.entries()) {
      const line = quote.items.find(row => row.listing_id === item.listing_id &&
        (row.variant_id || null) === (item.variant_id || null));
      const card = document.createElement("article");
      card.className = "order-card";
      const title = document.createElement("strong");
      title.textContent = line
        ? `${line.name} × ${line.quantity} · $${Number(line.line_total).toFixed(2)} MXN`
        : "Artículo no disponible";
      card.append(title);
      const actions = document.createElement("div");
      for (const [label, delta] of [["Menos", -1], ["Más", 1], ["Quitar", 0]]) {
        const button = document.createElement("button");
        button.className = "text-btn";
        button.textContent = label;
        button.disabled = delta !== 0 && (!line || (delta < 0 && item.quantity <= line.min_order_qty));
        button.onclick = () => {
          if (delta) item.quantity += delta;
          else items.splice(index, 1);
          saveCart(shopId, items);
          renderCart();
        };
        actions.append(button);
      }
      card.append(actions);
      root.append(card);
    }
    const summary = document.createElement("p");
    summary.textContent = quote.ok
      ? `Subtotal $${quote.subtotal} · Envío $${quote.shipping_cost} · Total $${quote.total} MXN`
      : quote.conflicts.map(c => c.listing_id ? c.error : "Elige un horario para tu cita.").join(" ");
    root.append(summary);
    if (form) form.querySelector("button").disabled = !quote.ok;
  } catch (error) {
    if (version === quoteVersion) root.textContent = error.message;
  }
}
document.querySelector('[name="wants_shipping"]')?.addEventListener("change", renderCart);
document.querySelector('[name="scheduled_at"]')?.addEventListener("change", renderCart);
renderCart();

document.getElementById("checkout-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const err = form.querySelector("[data-error]");
  const shopId = Number(form.dataset.shopId);
  const items = cart(shopId);
  try {
    const payload = {
      selling_business_id: shopId,
      items,
      wants_shipping: Boolean(form.wants_shipping?.checked),
      pay_later: Boolean(form.pay_later?.checked),
      notes: form.notes.value,
    };
    if (form.contact_type) {
      payload.contact_type = form.contact_type.value;
      payload.contact_value = form.contact_value.value;
    }
    if (form.scheduled_at?.value) {
      payload.scheduled_at = new Date(form.scheduled_at.value).toISOString();
    }
    form.querySelector("button").disabled = true;
    await api("/api/orders", { method: "POST", body: JSON.stringify(payload) });
    saveCart(shopId, []);
    window.location = "/orders?role=placed";
  } catch (e) {
    form.querySelector("button").disabled = false;
    err.hidden = false;
    err.textContent = e.message;
  }
});

(() => {
  const form = document.getElementById("recurring-form");
  if (!form) return;
  const vendorSelect = document.getElementById("recurring-vendor");
  const listingSelect = document.getElementById("recurring-listing");
  const qtyInput = document.getElementById("recurring-qty");
  const addBtn = document.getElementById("recurring-add-item");
  const listEl = document.getElementById("recurring-items");
  const estimateEl = document.getElementById("recurring-estimate");
  const err = form.querySelector("[data-error]");
  const payloadEl = document.getElementById("recurring-vendors");
  const vendors = payloadEl ? JSON.parse(payloadEl.textContent || "[]") : [];
  let added = [];

  function money(value) {
    return `$${Number(value).toFixed(2)}`;
  }

  function vendorFor(vendorId) {
    return vendors.find((v) => String(v.id) === String(vendorId));
  }

  function listingsForVendor(vendorId) {
    const vendor = vendorFor(vendorId);
    return vendor ? vendor.listings : [];
  }

  function linePrice(listing, qty) {
    const unit = Number(listing.unit_price);
    const after = listing.preferential_after_qty;
    const pref = listing.preferential_unit_price;
    if (after == null || pref == null) return qty * unit;
    const full = Math.min(qty, after);
    const extra = Math.max(0, qty - after);
    return full * unit + extra * Number(pref);
  }

  function listingLabel(listing) {
    let label = `${listing.name} — ${money(listing.unit_price)} c/u`;
    if (listing.preferential_unit_price != null && listing.preferential_after_qty != null) {
      label += ` (${money(listing.preferential_unit_price)} después de ${listing.preferential_after_qty})`;
    }
    if (listing.catalog) label += ` · ${listing.catalog}`;
    return label;
  }

  function fillListings() {
    const listings = listingsForVendor(vendorSelect.value);
    listingSelect.innerHTML = "";
    const placeholder = document.createElement("option");
    placeholder.value = "";
    if (!vendorSelect.value) placeholder.textContent = "Elige un negocio primero…";
    else if (!listings.length) placeholder.textContent = "Este negocio no tiene artículos";
    else placeholder.textContent = "Elige un artículo…";
    listingSelect.appendChild(placeholder);
    listings.forEach((listing) => {
      const opt = document.createElement("option");
      opt.value = listing.id;
      opt.textContent = listingLabel(listing);
      opt.dataset.min = listing.min_order_qty || 1;
      listingSelect.appendChild(opt);
    });
    listingSelect.disabled = !listings.length;
    qtyInput.min = 1;
    qtyInput.value = 1;
  }

  function renderEstimate() {
    if (!estimateEl) return;
    if (!added.length) {
      estimateEl.textContent = "Elige artículos para ver el precio estimado.";
      return;
    }
    const vendor = vendorFor(vendorSelect.value);
    const subtotal = added.reduce((sum, item) => sum + item.line_total, 0);
    const shipping = form.wants_shipping.checked && vendor ? Number(vendor.shipping_flat_cost || 0) : 0;
    const total = subtotal + shipping;
    let text = `Subtotal ${money(subtotal)}`;
    if (form.wants_shipping.checked) text += ` · envío ${money(shipping)}`;
    text += ` · precio estimado ${money(total)} (tarifas actuales)`;
    estimateEl.textContent = text;
  }

  function renderItems() {
    listEl.innerHTML = "";
    if (!added.length) {
      const empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "Todavía no hay artículos.";
      listEl.appendChild(empty);
      renderEstimate();
      return;
    }
    added.forEach((item, index) => {
      const li = document.createElement("li");
      li.textContent = `${item.name} × ${item.quantity} · ${money(item.unit_price)} c/u · ${money(item.line_total)} `;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "text-btn";
      remove.textContent = "Quitar";
      remove.addEventListener("click", () => {
        added.splice(index, 1);
        renderItems();
      });
      li.appendChild(remove);
      listEl.appendChild(li);
    });
    renderEstimate();
  }

  vendorSelect.addEventListener("change", () => {
    added = [];
    renderItems();
    fillListings();
  });
  form.wants_shipping.addEventListener("change", renderEstimate);

  listingSelect.addEventListener("change", () => {
    const opt = listingSelect.selectedOptions[0];
    const min = Number(opt?.dataset.min || 1);
    qtyInput.min = min;
    if (Number(qtyInput.value) < min) qtyInput.value = min;
  });

  addBtn.addEventListener("click", () => {
    if (err) {
      err.hidden = true;
      err.textContent = "";
    }
    const listingId = Number(listingSelect.value);
    const listing = listingsForVendor(vendorSelect.value).find((l) => l.id === listingId);
    const quantity = Number(qtyInput.value);
    if (!listing) {
      if (err) {
        err.hidden = false;
        err.textContent = "Elige un artículo.";
      }
      return;
    }
    const min = listing.min_order_qty || 1;
    if (!Number.isFinite(quantity) || quantity < min) {
      if (err) {
        err.hidden = false;
        err.textContent = `La cantidad mínima de ${listing.name} es ${min}.`;
      }
      return;
    }
    const existing = added.find((item) => item.listing_id === listing.id);
    if (existing) existing.quantity += quantity;
    else added.push({ listing_id: listing.id, name: listing.name, quantity, unit_price: Number(listing.unit_price) });
    const row = existing || added[added.length - 1];
    row.line_total = linePrice(listing, row.quantity);
    renderItems();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (err) {
      err.hidden = true;
      err.textContent = "";
    }
    if (!added.length) {
      if (err) {
        err.hidden = false;
        err.textContent = "Agrega al menos un artículo.";
      }
      return;
    }
    try {
      await api("/api/recurring", {
        method: "POST",
        body: JSON.stringify({
          name: form.name.value,
          selling_business_id: Number(form.selling_business_id.value),
          weekday: Number(form.weekday.value),
          wants_shipping: Boolean(form.wants_shipping?.checked),
          pay_later: Boolean(form.pay_later?.checked),
          items: added.map((item) => ({ listing_id: item.listing_id, quantity: item.quantity })),
        }),
      });
      location.reload();
    } catch (e) {
      if (err) {
        err.hidden = false;
        err.textContent = e.message;
      } else {
        alert(e.message);
      }
    }
  });

  fillListings();
  renderItems();
})();

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const output = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) output[i] = raw.charCodeAt(i);
  return output;
}

async function reportPushProblem() {
  try {
    await api("/api/notifications/unavailable", { method: "POST", body: "{}" });
  } catch (_err) {
    /* The orders page still lists the order. */
  }
}

async function registerPush() {
  if (!document.body.dataset.user) return;
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    await reportPushProblem();
    return;
  }
  let publicKey = "";
  try {
    const response = await fetch("/api/notifications/vapid-public-key");
    publicKey = (await response.json()).public_key || "";
  } catch (_err) {
    return;
  }
  if (!publicKey) return;
  let permission = Notification.permission;
  if (permission === "default") permission = await Notification.requestPermission();
  if (permission !== "granted") {
    await reportPushProblem();
    return;
  }
  try {
    const registration = await navigator.serviceWorker.register("/sw.js");
    const existing = await registration.pushManager.getSubscription();
    const subscription = existing || await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(publicKey),
    });
    await api("/api/notifications/subscription", { method: "PUT", body: JSON.stringify(subscription) });
  } catch (_err) {
    await reportPushProblem();
  }
}

registerPush();

document.getElementById("commission-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const err = form.querySelector("[data-error]");
    try {
      await api("/api/commissions", {
        method: "POST",
        body: JSON.stringify({
          listing_id: Number(form.dataset.listing),
          brief: form.brief.value,
          pay_later: Boolean(form.pay_later?.checked),
        }),
      });
      const shop = new URLSearchParams(location.search).get("cart");
      window.location = shop && /^[a-z0-9-]+$/.test(shop) ? `/shops/${shop}/cart` : "/account";
    } catch (e) {
      err.hidden = false;
      err.textContent = e.message;
    }
  });

// Order items editor: replace raw ID input with dropdowns
(function() {
  const ordersData = JSON.parse(
    document.getElementById("order-items-data")?.textContent || "[]"
  );

  document.querySelectorAll("[data-order-items-form]").forEach((container) => {
    const shopId = container.dataset.shopId;
    const orderId = container.dataset.orderId;
    const listingsData = JSON.parse(
      document.querySelector(`#shop-listings-${shopId}`)?.textContent || "[]"
    );

    const editor = container.querySelector(".order-items-editor");
    const hiddenInput = container.querySelector(".order-lines-input");
    const addBtn = container.querySelector(".order-item-add");

    function syncHiddenInput() {
      const rows = editor.querySelectorAll(".order-item-row");
      const lines = [];
      rows.forEach((row) => {
        const listingId = row.querySelector(".item-select").value;
        const qty = row.querySelector(".item-qty").value;
        if (listingId && qty) {
          lines.push(`${listingId}:${qty}`);
        }
      });
      hiddenInput.value = lines.join(",");
    }

    function buildRow(listingId = "", quantity = 1) {
      const row = document.createElement("div");
      row.className = "order-item-row";

      const select = document.createElement("select");
      select.className = "item-select";
      select.required = true;
      const placeholder = document.createElement("option");
      placeholder.value = "";
      placeholder.textContent = "Elige un artículo…";
      select.appendChild(placeholder);
      listingsData.forEach((l) => {
        const opt = document.createElement("option");
        opt.value = l.id;
        opt.textContent = `${l.name} (mín. ${l.min_order_qty})`;
        if (String(l.id) === String(listingId)) opt.selected = true;
        select.appendChild(opt);
      });

      const qtyInput = document.createElement("input");
      qtyInput.type = "number";
      qtyInput.className = "item-qty";
      qtyInput.min = 1;
      qtyInput.value = quantity;
      qtyInput.placeholder = "cant.";
      qtyInput.required = true;

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "text-btn order-item-remove";
      removeBtn.textContent = "Quitar";
      if (editor.querySelectorAll(".order-item-row").length <= 1) {
        removeBtn.disabled = true;
      }
      removeBtn.addEventListener("click", () => {
        if (editor.querySelectorAll(".order-item-row").length > 1) {
          row.remove();
          syncHiddenInput();
        }
      });

      select.addEventListener("change", syncHiddenInput);
      qtyInput.addEventListener("input", syncHiddenInput);

      row.appendChild(select);
      row.appendChild(qtyInput);
      row.appendChild(removeBtn);
      return row;
    }

    addBtn.addEventListener("click", () => {
      const row = buildRow();
      editor.appendChild(row);
      syncHiddenInput();
    });

    // Initialize: fill existing rows with current order items
    const orderItems = ordersData.find((o) => o.id === Number(orderId))?.items || [];
    const currentItems = {};
    orderItems.forEach((item) => { currentItems[item.listing_id] = item.quantity; });

    // Clear default empty row
    while (editor.children.length > 0) editor.removeChild(editor.firstChild);
    // Build rows from current items
    const listingIds = Object.keys(currentItems);
    if (listingIds.length === 0) {
      editor.appendChild(buildRow());
    } else {
      listingIds.forEach((id) => {
        editor.appendChild(buildRow(id, currentItems[id]));
      });
    }
    syncHiddenInput();
  });
})();


document.querySelectorAll("[data-payment]").forEach((button) => {
  button.addEventListener("click", async () => {
    const path = button.dataset.payment;
    if (path.endsWith("/collect") && !confirm("¿Ya recibiste el importe total de este pedido?")) return;
    button.disabled = true;
    try {
      const result = await api(path, { method: "POST" });
      if (result.url) location.assign(result.url);
      else location.reload();
    } catch (error) {
      button.disabled = false;
      alert(error.message);
    }
  });
});
