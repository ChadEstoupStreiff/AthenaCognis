// Web Push service worker: shows pushed messages, focuses or opens the app on tap.
// No fetch handler: the app is never cached here (nginx serves it fresh).
const ICON = '/favicon.png';
const DEFAULT_TITLE = 'AthenaCognis';

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

/**
 * Read the JSON payload sent by the backend (plain text falls back to the body).
 *
 * @param {PushMessageData | null} data - Push data.
 * @returns {{title: string, body: string, tag: string, url: string}} Message.
 */
function readPayload(data) {
  if (!data) return { title: DEFAULT_TITLE, body: '', tag: '', url: '/' };
  try {
    return { title: DEFAULT_TITLE, body: '', tag: '', url: '/', ...data.json() };
  } catch {
    return { title: DEFAULT_TITLE, body: data.text(), tag: '', url: '/' };
  }
}

self.addEventListener('push', (event) => {
  const message = readPayload(event.data);
  // iOS revokes permission when a push shows nothing: always show a notification.
  event.waitUntil(
    self.registration.showNotification(message.title, {
      body: message.body,
      tag: message.tag || undefined,
      icon: ICON,
      badge: ICON,
      data: { url: message.url },
    }),
  );
});

/**
 * Show the target page in an open app window, or open a new one.
 *
 * @param {string} target - Absolute URL.
 * @returns {Promise<unknown>} Focused or opened window.
 */
async function openTarget(target) {
  const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
  const open = windows.find((client) => client.url.startsWith(self.location.origin));
  if (!open) return self.clients.openWindow(target);
  try {
    // navigate() only works on windows this worker controls; others just get focus.
    const moved = open.url === target ? open : await open.navigate(target);
    return (moved ?? open).focus();
  } catch {
    return self.clients.openWindow(target);
  }
}

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url ?? '/', self.location.origin).href;
  event.waitUntil(openTarget(target));
});
