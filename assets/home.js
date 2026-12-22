'use strict';

const clock = document.getElementById('clock');
const date = document.getElementById('date');
const hhmm = new Intl.DateTimeFormat('ja-JP', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const day = new Intl.DateTimeFormat('ja-JP', { dateStyle: 'long' });
const weekday = new Intl.DateTimeFormat('ja-JP', { weekday: 'long' });

let clockTimer;
function tick() {
  clearTimeout(clockTimer);
  if (document.hidden) return;
  const now = new Date();
  clock.dateTime = now.toISOString();
  clock.textContent = hhmm.format(now);
  date.textContent = day.format(now) + ' ' + weekday.format(now);
  clockTimer = setTimeout(tick, 60000 - now.getTime() % 60000);
}
document.addEventListener('visibilitychange', tick);
tick();

function setupSwitch(id, standard, alternate) {
  const button = document.getElementById(id);
  function apply(value) {
    const active = value === alternate.key;
    document.documentElement.classList.toggle(alternate.key, active);
    button.title = (active ? standard.label : alternate.label) + 'に切り替え';
    button.setAttribute('aria-label', button.title);
  }
  try {
    apply(localStorage.getItem(id));
  } catch {
    // Local files can be opened without storage access.
    apply(standard.key);
  }
  button.addEventListener('click', () => {
    const value = document.documentElement.classList.contains(alternate.key) ? standard.key : alternate.key;
    apply(value);
    try {
      localStorage.setItem(id, value);
    } catch {
      // Keep the selection for this visit.
    }
  });
}
setupSwitch('theme', { key: 'dark', label: 'ダークモード' }, { key: 'light', label: 'ライトモード' });
setupSwitch('wallpaper', { key: 'gentoo', label: 'Gentooの壁紙' }, { key: 'fuji', label: '富士山の壁紙' });

const accounts = document.getElementById('accounts');
document.getElementById('login').addEventListener('click', () => accounts.showModal());
document.getElementById('close').addEventListener('click', () => accounts.close());
accounts.addEventListener('click', event => {
  if (event.target.closest('a')) accounts.close();
});

const address = document.getElementById('address');
const error = document.getElementById('address-error');
const apps = [...document.querySelectorAll('nav a')];
apps.forEach((app, i) => app.setAttribute('aria-keyshortcuts', (i + 1) % 10));

// A close request or a key held across a focus change must not dismiss the
// newly opened menu. Keep native modal focus management and handle Esc here.
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.addEventListener('cancel', event => event.preventDefault());
}

document.addEventListener('keydown', event => {
  const dialog = document.querySelector('dialog[open]');
  if (event.repeat && (dialog || event.target.matches?.('button[aria-haspopup="dialog"]')) &&
      ['Escape', 'Enter', ' '].includes(event.key)) {
    event.preventDefault();
    return;
  }
  if (dialog) {
    if (event.key === 'Escape' && !event.isComposing && !event.defaultPrevented) {
      event.preventDefault();
      dialog.close();
    }
    return;
  }
  if (event.target === address || event.isComposing || event.repeat ||
      event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (event.key === '/') {
    event.preventDefault();
    address.select();
  } else if (/^[0-9]$/.test(event.key)) {
    apps[(Number(event.key) + 9) % 10].click();
  }
});

function destination(text) {
  // Do not send malformed URLs or credentials to the search engine.
  if (text.includes('\\')) return null;
  const explicit = /^https?:\/\//i.test(text);
  const host = text.split(/[/?#]/, 1)[0];
  const loopback = /^(localhost|\[::1\])(:\d+)?$/i.test(host);
  if (text.startsWith('//') || host.includes('@')) return null;
  if (!explicit && !loopback && (!host.includes('.') || /\s/.test(text))) {
    if (/^[a-z][a-z\d+.-]*:/i.test(text)) return null;
    return 'https://www.google.com/search?q=' + encodeURIComponent(text);
  }
  const privateIP = /^(?:(?:10|127)\.\d+|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+(:\d+)?$/;
  const prefix = loopback || privateIP.test(host) ? 'http://' : 'https://';
  const url = URL.parse(explicit ? text : prefix + text);
  if (!url || url.username || url.password || url.hostname.includes('%')) return null;
  return url.href;
}

address.addEventListener('input', () => {
  error.hidden = true;
  address.removeAttribute('aria-invalid');
});
document.getElementById('connect').addEventListener('submit', event => {
  event.preventDefault();
  const text = address.value.trim();
  if (!text) return;
  const url = destination(text);
  if (url) {
    location.assign(url);
  } else {
    address.setAttribute('aria-invalid', 'true');
    error.hidden = false;
    address.focus();
  }
});

// Only the installed home has a stable local URL that we can safely reload.
const release = document.querySelector('meta[name="x230-release"]')?.content;
if (release) {
  let idleSince = performance.now();
  for (const event of ['keydown', 'pointerdown', 'pointermove', 'click', 'visibilitychange']) {
    document.addEventListener(event, () => { idleSince = performance.now(); });
  }
  const idle = delay => !document.hidden && !document.querySelector('dialog[open]') && !address.value &&
    document.activeElement !== address && performance.now() - idleSince >= delay;

  // On Linux, Chrome's monotonic clock pauses during system suspend. A slow
  // timer or a background tab alone advances both clocks by the same amount.
  let clockOffset = Date.now() - performance.now();
  let wakePending = false;
  let reloading = false;
  function reloadHome() {
    if (reloading) return;
    reloading = true;
    location.reload();
  }
  function checkWake() {
    if (document.hidden) return;
    const offset = Date.now() - performance.now();
    if (offset - clockOffset >= 1000) wakePending = true;
    clockOffset = offset;
    if (wakePending && idle(1000)) reloadHome();
  }
  function checkVersion() {
    if (!idle(30000)) return;
    const script = document.createElement('script');
    script.src = 'version.js?' + Date.now();
    script.onload = () => {
      if (script.dataset.release && script.dataset.release !== release && idle(30000)) reloadHome();
      script.remove();
    };
    script.onerror = () => script.remove();
    document.head.append(script);
  }

  let wakeTimer, versionTimer;
  function watchHome() {
    clearInterval(wakeTimer);
    clearInterval(versionTimer);
    if (document.hidden) return;
    checkWake();
    wakeTimer = setInterval(checkWake, 1000);
    versionTimer = setInterval(checkVersion, 30000);
  }
  document.addEventListener('resume', checkWake);
  document.addEventListener('visibilitychange', watchHome);
  watchHome();
}
