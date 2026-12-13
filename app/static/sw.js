self.addEventListener("push", event => {
  const payload = event.data?.json() || {};
  event.waitUntil(Promise.all([
    self.registration.showNotification(payload.title || "Plaza", {
      body: payload.body, icon: "/static/plaza-192.png", tag: payload.tag,
      data: {url: payload.url, tag: payload.tag}
    }),
    self.clients.matchAll({type:"window", includeUncontrolled:true})
      .then(windows => windows.forEach(client => client.postMessage("alert")))
  ]));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const {url, tag} = event.notification.data || {};
  const id = /^plaza-(\d+)$/.exec(tag)?.[1];
  const target = new URL(url || "/notifications", self.location.origin);
  event.waitUntil(Promise.all([
    self.clients.openWindow(target.origin === self.location.origin ? target.href : "/notifications"),
    id && fetch("/api/notifications/read?alert_id=" + id, {method:"POST"}).catch(() => {})
  ]));
});

self.addEventListener("pushsubscriptionchange", event => {
  event.waitUntil((async () => {
    if (!event.oldSubscription) return;
    const sub = event.newSubscription || await self.registration.pushManager.subscribe(event.oldSubscription.options);
    await fetch("/api/notifications/renew", {
      method:"PUT", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({...sub.toJSON(), previous:event.oldSubscription.endpoint})
    });
  })());
});
