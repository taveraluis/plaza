self.addEventListener("push", (event) => {
  let payload = { title: "Pedido", body: "", url: "/orders" };
  try {
    payload = { ...payload, ...(event.data ? event.data.json() : {}) };
  } catch (_err) {
    payload.body = event.data ? event.data.text() : "";
  }
  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      data: { url: payload.url || "/orders" },
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/orders";
  event.waitUntil(self.clients.openWindow(url));
});
