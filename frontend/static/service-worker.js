/* Generic lock-screen text prevents child, payment, and health details leaking. */
self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (_error) {
    data = {};
  }

  const notificationUrl = typeof data.url === 'string' && data.url.startsWith('/') && !data.url.startsWith('//')
    ? data.url
    : '/sponsorships/notifications/';

  event.waitUntil(self.registration.showNotification('KafalatCare update', {
    body: data.body || 'You have a new notification. Sign in to view it.',
    icon: '/static/images/KC.png',
    badge: '/static/images/KC.png',
    tag: 'kafalatcare-update',
    data: { url: notificationUrl },
  }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const path = event.notification.data && event.notification.data.url;
  const destination = new URL(
    typeof path === 'string' && path.startsWith('/') && !path.startsWith('//')
      ? path
      : '/sponsorships/notifications/',
    self.location.origin,
  ).href;

  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    for (const client of windows) {
      if (new URL(client.url).origin === self.location.origin && 'navigate' in client) {
        await client.navigate(destination);
        return client.focus();
      }
    }
    return self.clients.openWindow(destination);
  })());
});
