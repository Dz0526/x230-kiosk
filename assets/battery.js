'use strict';

(() => {
  const meter = document.getElementById('battery');
  const level = document.getElementById('battery-level');
  const fill = document.getElementById('battery-fill');
  const state = document.getElementById('battery-state');
  const labels = {
    charging: '充電中', full: '充電完了', idle: '充電停止中',
    discharging: 'バッテリー使用中', unknown: '充電状態不明',
  };

  function display(percent, status) {
    const valid = Number.isInteger(percent) && percent >= 0 && percent <= 100;
    if (!valid || !Object.hasOwn(labels, status)) status = 'unknown';
    const low = valid && percent <= 20 && status !== 'charging' && status !== 'full';
    meter.dataset.state = status;
    meter.dataset.low = low ? (percent <= 10 ? 'critical' : 'low') : '';
    fill.setAttribute('width', valid ? 18 * percent / 100 : 0);
    level.textContent = valid ? percent + '%' : '—%';
    state.textContent = low ? '残量低下' : ['charging', 'full', 'idle'].includes(status) ? labels[status] : '';
    meter.title = valid ? 'バッテリー残量 ' + percent + '%　' + labels[status] : 'バッテリー情報を取得できません';
    meter.title += '　電池・電源、起動、OS 更新を開く';
    meter.setAttribute('aria-label', meter.title);
  }

  // Manual launches and older sessions can use Chrome when it has a reading.
  async function useBrowser() {
    display(null, 'unknown');
    try {
      const battery = await navigator.getBattery();
      let hasReading = false;
      function update() {
        if (!Number.isFinite(battery.level)) return display(null, 'unknown');
        // An unavailable Battery Status API source can look like a full battery.
        if (battery.level !== 1 || !battery.charging) hasReading = true;
        if (!hasReading) return;
        display(Math.round(battery.level * 100), !battery.charging ? 'discharging' :
          battery.level === 1 ? 'full' : 'charging');
      }
      battery.addEventListener('levelchange', update);
      battery.addEventListener('chargingchange', update);
      update();
    } catch {
      // Keep the unknown indicator when access is unavailable.
    }
  }

  if (location.protocol !== 'file:' || window !== top || !document.querySelector('meta[name="x230-release"]')) {
    useBrowser();
    return;
  }

  let timer;
  let loading = false;
  let misses = 0;
  function readLocal() {
    clearTimeout(timer);
    if (document.hidden || loading) return;
    loading = true;
    const script = document.createElement('script');
    script.src = '../battery-status.js?' + Date.now();
    script.onload = script.onerror = () => {
      script.remove();
      loading = false;
      try {
        const [percent, status] = JSON.parse(script.dataset.battery);
        display(percent, status);
        misses = 0;
      } catch {
        if (++misses >= 2) {
          document.removeEventListener('visibilitychange', readLocal);
          useBrowser();
          return;
        }
      }
      if (!document.hidden) timer = setTimeout(readLocal, misses ? 1000 : 10000);
    };
    document.head.append(script);
  }
  document.addEventListener('visibilitychange', readLocal);
  readLocal();
})();
