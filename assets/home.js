'use strict';

const clock = document.getElementById('clock');
const date = document.getElementById('date');
const hhmm = new Intl.DateTimeFormat('ja-JP', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const day = new Intl.DateTimeFormat('ja-JP', { dateStyle: 'long' });
const weekday = new Intl.DateTimeFormat('ja-JP', { weekday: 'long' });

function tick() {
  const now = new Date();
  clock.dateTime = now.toISOString();
  clock.textContent = hhmm.format(now);
  date.textContent = day.format(now) + ' ' + weekday.format(now);
  setTimeout(tick, 60000 - now.getTime() % 60000);
}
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

document.addEventListener('keydown', event => {
  if (event.target === address || document.querySelector('dialog[open]') || event.isComposing || event.repeat ||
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

// Installed builds share one stable file URL. Check its local version only
// while the home page is visible and idle. Other tabs are never reloaded.
const release = document.querySelector('meta[name="x230-release"]')?.content;
if (release) {
  let idleSince = Date.now();
  for (const event of ['keydown', 'pointerdown', 'pointermove', 'visibilitychange']) {
    document.addEventListener(event, () => { idleSince = Date.now(); });
  }
  const idle = () => !document.hidden && !document.querySelector('dialog[open]') && !address.value &&
    document.activeElement !== address && Date.now() - idleSince >= 30000;
  setInterval(() => {
    if (!idle()) return;
    const script = document.createElement('script');
    script.src = 'version.js?' + Date.now();
    script.onload = () => {
      if (script.dataset.release && script.dataset.release !== release && idle()) location.reload();
      script.remove();
    };
    script.onerror = () => script.remove();
    document.head.append(script);
  }, 30000);
}
