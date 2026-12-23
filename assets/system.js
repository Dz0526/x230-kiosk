'use strict';

(() => {
  const el = id => document.getElementById(id);
  const dialog = el('system-dialog');
  const tabs = dialog.querySelectorAll('[data-page]');
  const notice = el('system-notice');
  const mode = el('sys-mode');
  const profiles = { performance: '高性能', balanced: '標準', 'power-saver': '省電力' };
  const labels = { home: 'ホーム', kindle: 'Kindle', video: '動画', code: 'T3 Code' };
  const units = (n, suffix) => Number.isFinite(n) ? n + suffix : '—';
  const errors = {
    setup: '初回設定が必要です。X230 で最新のセットアップから sh x230-setup/install.sh system を実行し、再ログインしてください。',
    inactive: 'X230 の画面に戻ってから操作してください。',
    mode: '変更できませんでした。TLP と本体の対応状況を確認してください。',
    offline: '本体のシステム情報を取得できません。再度開いてください。',
  };
  let config, page, timer, generation = 0, busy = false;

  async function post(action) {
    if (!config) config = await kioskSession.load('system');
    if (!config) throw new Error('setup');
    const response = await kioskSession.post(config, action);
    if (response.status === 204) return;
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data;
  }

  // Report the first visible frame, once per page. The service retains only
  // the first report of each kernel boot, including across dev logins.
  function painted() {
    if (document.hidden) return;
    document.removeEventListener('visibilitychange', painted);
    requestAnimationFrame(() => requestAnimationFrame(() => post('ready').catch(() => {})));
  }
  if (document.hidden) document.addEventListener('visibilitychange', painted);
  else painted();

  function rows(id, fields) {
    const nodes = [];
    for (const [key, value] of Object.entries(fields)) {
      const dt = document.createElement('dt');
      const dd = document.createElement('dd');
      dt.textContent = key;
      dd.textContent = value || '—';
      nodes.push(dt, dd);
    }
    el(id).replaceChildren(...nodes);
  }

  function list(node, lines) {
    node.replaceChildren(...lines.map(line => {
      const item = document.createElement('li');
      item.textContent = line;
      return item;
    }));
  }

  function energy(data, first) {
    const b = data.battery;
    el('sys-watts').textContent = units(b.watts, ' W');
    el('sys-left').textContent = b.minutes == null ? '—' :
      Math.floor(b.minutes / 60) + '時間' + b.minutes % 60 + '分';
    el('sys-health').textContent = units(b.health, '%');
    rows('sys-pack', {
      'バッテリー': b.name && b.name + ' · ' + units(b.percent, '%'),
      '満充電 / 設計容量': (b.estimated ? '約 ' : '') + units(b.full, ' Wh') + ' / ' + units(b.design, ' Wh'),
      '温度 / サイクル数': units(b.temp, ' °C') + ' / ' + units(b.cycles, ' 回'),
    });
    el('sys-limit').hidden = b.limit == null;
    el('sys-threshold').textContent = '充電上限 ' + b.limit + '%';
    const active = data.profile;
    if (first) mode.value = active?.manual ? active.name : 'start';
    el('sys-profile').textContent = active ?
      '現在は' + profiles[active.name] + (active.manual ? '（手動）' : '（自動）') +
      '。読書は省電力に切り替え、画面を一度だけ25%以下にします。' : 'TLP の現在のモードを確認できません。';
    const measure = el('sys-measure');
    measure.disabled = !!data.measuring || !b.watts;
    measure.textContent = data.measuring ? '計測中…' : '計測開始';
    el('sys-work').disabled = !!data.measuring;
    el('sys-sample').textContent = data.measuring ?
      labels[data.measuring] + ' を計測中です。別のタブに移っても続きます。' :
      data.error === 'interrupted' ? '電源の変化やスリープで計測を中止しました。' :
      !b.watts ? '消費電力と残り時間は、放電中に電池から取得できる場合のみ表示します。' :
      '開始後に目的のタブへ移動してください。結果はログアウトまで残ります。';
    list(el('sys-results'), data.history.map(item => labels[item.label] + '　' + item.watts + ' W'));
  }

  function boot(data) {
    el('sys-time').textContent = units(data.home, ' 秒');
    el('sys-previous').textContent = units(data.previous, ' 秒');
    const diff = data.home - data.previous;
    el('sys-diff').textContent = data.previous == null ? '—' : (diff > 0 ? '+' : '') + diff.toFixed(2) + ' 秒';
    rows('sys-kernel', {
      'セッション開始まで': units(data.login, ' 秒'), '開始からホームまで': units(data.chrome, ' 秒'),
      'カーネル': data.kernel, 'スリープ': data.sleep, 'CPU アイドル': data.idle,
      'CPU 制御': [data.driver, data.governor].filter(Boolean).join(' / '),
      '検出したドライバー': [data.gpu && 'i915', data.thinkpad && 'thinkpad_acpi'].filter(Boolean).join(' · '),
    });
  }

  function os(data) {
    const p = data.plan;
    const state = data.checking ? 'checking' : data.failed ? 'error' : p.state;
    const pending = ['checking', 'applying'].includes(state);
    el('sys-check').disabled = pending;
    el('sys-os-state').textContent = ({
      checking: '同期・確認中…', applying: '適用中…', error: '確認が必要です', interrupted: '処理が中断されました',
      ready: p.total ? '更新候補 ' + p.total + ' 件' : '更新候補はありません', done: '更新処理が完了しました',
    })[state] || 'まだ確認していません';
    el('sys-os-info').textContent = (p.time ? new Date(p.time * 1000).toLocaleString('ja-JP') + '　' : '') +
      (pending ? '処理中は電源をつなぎ、蓋を開けておいてください。' :
        'Gentoo のリポジトリを同期し、更新予定を調べます。パッケージの適用は別の操作です。');
    const showPlan = state === 'ready';
    rows('sys-summary', showPlan ? {
      'バイナリ / 要ビルド': p.binary + ' 件 / ' + p.builds + ' 件',
      'Chrome / カーネル関連': (p.chrome ? '対象' : '—') + ' / ' + (p.kernel ? '対象' : '—'),
      '確認にかかった時間': units(p.seconds, ' 秒'),
    } : {});
    el('sys-packages').hidden = !showPlan || !p.packages?.length;
    list(el('sys-packages').querySelector('ul'), showPlan ? p.packages || [] : []);
    el('sys-next').textContent = state === 'ready' && p.total ?
      'AC接続で Ctrl+Alt+F2 を押し、root で x230-os apply を実行します。ニュースと更新内容を確認してから承認してください。' :
      state === 'done' ? '設定ファイルの差分を確認してください。自動では再起動しません。' :
      ['error', 'interrupted'].includes(state) ? 'TTY2 の root で x230-os status を実行し、ログを確認してください。' : '';
    return pending;
  }

  async function refresh(next, action, first = false) {
    clearTimeout(timer);
    const id = ++generation;
    busy = true;
    if (first || action) notice.textContent = action ? '処理中…' : '読み込み中…';
    let delay = 0;
    try {
      const data = await post(action || (next === 'energy' ? 'status' : next));
      if (id !== generation) return;
      if (first || action) notice.textContent = '';
      if (next === 'energy') {
        energy(data, first);
        delay = 10000;
      } else if (next === 'boot') boot(data);
      else if (os(data)) delay = 3000;
      el('system-' + next).hidden = false;
      if (action === 'mode/power-saver' && mode.value === 'reading') {
        try {
          const light = await kioskSession.load('brightness');
          const result = await kioskSession.post(light, 'status');
          const panel = await result.json();
          if (!result.ok || (panel.percent > 25 && !(await kioskSession.post(light, 'set/25')).ok)) throw new Error();
        } catch {
          if (id === generation) notice.textContent = '省電力にしました。明るさは太陽マークから調整してください。';
        }
      }
    } catch (error) {
      if (id !== generation) return;
      config = null;
      notice.textContent = errors[error.message] || errors.offline;
    } finally {
      if (id === generation) {
        busy = false;
        if (delay && !document.hidden && dialog.open) timer = setTimeout(() => refresh(next), delay);
      }
    }
  }

  function open(next) {
    if (!dialog.open) dialog.showModal();
    page = next;
    for (const tab of tabs) {
      tab.setAttribute('aria-pressed', tab.dataset.page === page);
      el('system-' + tab.dataset.page).hidden = true;
    }
    refresh(next, null, true);
  }

  el('battery').addEventListener('click', () => open('energy'));
  el('open-os').addEventListener('click', () => {
    el('update-dialog').close();
    open('os');
  });
  el('system-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { clearTimeout(timer); generation++; });
  tabs.forEach(tab => tab.addEventListener('click', () => open(tab.dataset.page)));
  el('sys-switch').addEventListener('click', () => {
    if (!busy) refresh(page, 'mode/' + (mode.value === 'reading' ? 'power-saver' : mode.value));
  });
  for (const button of dialog.querySelectorAll('[data-mode]')) {
    button.addEventListener('click', () => {
      if (!busy && confirm(button.dataset.mode === 'limit' ?
        '充電開始を75%、上限を80%に設定しますか？' : '充電制限を解除して満充電を許可しますか？')) {
        refresh(page, 'mode/' + button.dataset.mode);
      }
    });
  }
  el('sys-measure').addEventListener('click', () => {
    if (!busy) refresh(page, 'measure/' + el('sys-work').value);
  });
  el('sys-check').addEventListener('click', () => {
    if (!busy) refresh(page, 'check');
  });
  document.addEventListener('visibilitychange', () => {
    clearTimeout(timer);
    if (!document.hidden && dialog.open && !busy) refresh(page);
  });
})();
