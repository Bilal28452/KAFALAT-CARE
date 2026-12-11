(function () {
  const control = document.querySelector('[data-kc-push-control]');
  if (!control) return;

  const toggle = control.querySelector('[data-kc-push-toggle]');
  const test = control.querySelector('[data-kc-push-test]');
  const status = control.querySelector('[data-kc-push-status]');
  const configUrl = '/api/push/config/';
  const statusUrl = '/api/push/status/';
  const subscriptionUrl = '/api/push/subscription/';
  let config = null;
  let savedEndpoints = [];
  let thisDeviceIsSaved = false;
  let busy = false;

  function say(message) {
    if (status) status.textContent = message;
  }

  function csrfToken() {
    const item = document.cookie.split('; ').find((part) => part.startsWith('csrftoken='));
    return item ? decodeURIComponent(item.split('=').slice(1).join('=')) : '';
  }

  function decodeKey(value) {
    const padded = value.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - value.length % 4) % 4);
    const raw = atob(padded);
    return Uint8Array.from(raw, (character) => character.charCodeAt(0));
  }

  async function refresh() {
    if (!('PushManager' in window) || !('Notification' in window)) {
      toggle.disabled = true;
      if (test) test.hidden = true;
      say('This browser does not support web push notifications.');
      return;
    }
    const response = await fetch(statusUrl, { credentials: 'same-origin', cache: 'no-store' });
    if (!response.ok) throw new Error('status');
    const data = await response.json();
    savedEndpoints = data.endpoints || [];
    updateNotificationBadge(data.unread_count || 0);
    const subscription = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
    thisDeviceIsSaved = Boolean(subscription && savedEndpoints.includes(subscription.endpoint));
    toggle.textContent = thisDeviceIsSaved ? 'Turn off push notifications' : 'Enable push notifications';
    toggle.disabled = !config.enabled;
    if (test) test.hidden = !thisDeviceIsSaved;
    if (!config.enabled) say('Push is not configured. Run the local setup command and restart the server.');
    else if (thisDeviceIsSaved) say('Push notifications are enabled on this device.');
    else if (Notification.permission === 'denied') say('Notifications are blocked in this browser settings.');
    else say('Enable push to receive updates when you are signed out.');
  }

  function updateNotificationBadge(count) {
    const link = document.querySelector('[aria-label^="Notifications"]');
    if (!link) return;
    const existing = link.querySelector('.kc-live-notification-badge');
    if (count > 0) {
      let badge = existing;
      if (!badge) {
        badge = document.createElement('span');
        badge.className = 'badge rounded-pill bg-danger ms-1 kc-live-notification-badge';
        link.appendChild(badge);
      }
      badge.textContent = String(count);
      link.setAttribute('aria-label', `Notifications, ${count} unread`);
    } else {
      if (existing) existing.remove();
      link.setAttribute('aria-label', 'Notifications');
    }
  }

  async function saveSubscription(subscription) {
    const response = await fetch(subscriptionUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
      body: JSON.stringify(subscription.toJSON()),
    });
    if (!response.ok) throw new Error('save');
  }

  async function enable() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
      say('This browser does not support web push notifications.');
      return;
    }
    if (!window.isSecureContext) {
      say('Push requires HTTPS, or localhost on this device.');
      return;
    }
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') {
      say('Allow notifications in your browser to enable push.');
      return;
    }
    const registration = await navigator.serviceWorker.register('/service-worker.js', { scope: '/' });
    const ready = await navigator.serviceWorker.ready;
    let subscription = await ready.pushManager.getSubscription();
    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: decodeKey(config.public_key),
      });
    }
    await saveSubscription(subscription);
    await refresh();
  }

  async function disable() {
    const subscription = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
    if (subscription) {
      const response = await fetch(subscriptionUrl, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
        body: JSON.stringify({ endpoint: subscription.endpoint }),
      });
      if (!response.ok) throw new Error('delete');
      await subscription.unsubscribe();
    }
    await refresh();
  }

  toggle.addEventListener('click', async () => {
    if (busy) return;
    if (!('PushManager' in window) || !('Notification' in window)) {
      say('This browser does not support web push notifications.');
      return;
    }
    busy = true;
    toggle.disabled = true;
    try {
      if (thisDeviceIsSaved) {
        await disable();
        say('Push notifications are off on this device.');
      } else {
        await enable();
      }
    } catch (_error) {
      say('Could not update push settings. Refresh the page and try again.');
    } finally {
      busy = false;
      toggle.disabled = false;
    }
  });

  if (test) test.addEventListener('click', async () => {
    test.disabled = true;
    try {
      const response = await fetch('/api/push/test/', {
        method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrfToken() },
      });
      if (!response.ok) throw new Error('test');
      say('Test notification sent.');
    } catch (_error) {
      say('Test notification could not be sent.');
    } finally {
      test.disabled = false;
    }
  });

  (async function init() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
      toggle.disabled = true;
      say('This browser does not support web push notifications.');
      return;
    }
    try {
      const response = await fetch(configUrl, { credentials: 'same-origin', cache: 'no-store' });
      config = await response.json();
      await navigator.serviceWorker.register('/service-worker.js', { scope: '/' });
      await refresh();
      window.setInterval(async function () {
        if (document.visibilityState === 'hidden') return;
        try {
          const statusResponse = await fetch(statusUrl, { credentials: 'same-origin', cache: 'no-store' });
          if (!statusResponse.ok) return;
          const statusData = await statusResponse.json();
          updateNotificationBadge(statusData.unread_count || 0);
          savedEndpoints = statusData.endpoints || [];
        } catch (_error) {
          // Keep the last known in-app badge until the next successful refresh.
        }
      }, 30000);
    } catch (_error) {
      toggle.disabled = true;
      say('Push settings are temporarily unavailable.');
    }
  })();
})();
