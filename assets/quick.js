'use strict';

(() => {
  const el = id => document.getElementById(id);
  const dialog = el('quick-dialog');
  const notice = el('quick-notice');
  const titles = { main: 'クイック設定', networks: 'Wi-Fi', apps: 'Android アプリ', packages: 'APK を追加' };
  const desktop = 'X230 の root で install.sh desktop を実行し、再起動してください。';
  const errors = {
    setup: '本体設定の更新を受け取り、再起動してください。未登録の場合は最新のセットアップが必要です。',
    desktop,
    lock: 'ロックを確認できません。画面を開いたまま離れないでください。',
    inactive: 'X230 の画面に戻ってから操作してください。',
    expired: '一覧を更新して、もう一度選んでください。',
    busy: '処理中のウィンドウを確認してください。',
  };
  let page, session, light, generation = 0;
  let wifiEnabled, confirmation, refresh;

  async function request(action, config = session) {
    if (!config) throw new Error('setup');
    const response = await kioskSession.post(config, action);
    if (response.status === 403) throw new Error('inactive');
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    return result;
  }

  function changePage(next) {
    clearTimeout(refresh);
    confirmation = null;
    page = next;
    notice.textContent = '';
    for (const id in titles) el('quick-' + id).hidden = id !== page;
    el('quick-back').hidden = page === 'main';
    const title = el('quick-title');
    title.textContent = titles[page];
    if (dialog.open) title.focus();
    dialog.scrollTop = 0;
    return ++generation;
  }

  function slider(id, state) {
    const range = el('quick-' + id);
    range.disabled = !state || state.writable === false;
    range.min = state?.minimum ?? 0;
    range.value = state?.percent ?? 0;
    el(range.id + '-value').textContent = state ? state.percent + '%' : '—';
    if (id === 'sound') {
      el('quick-mute').disabled = !state;
      el('quick-mute').setAttribute('aria-pressed', String(!!state?.muted));
    }
  }

  async function adjust(id, action) {
    const token = generation;
    const range = el('quick-' + id);
    range.disabled = true;
    if (id === 'sound') el('quick-mute').disabled = true;
    try {
      const result = await request(action, id === 'light' ? light : session);
      if (generation === token) slider(id, result);
    } catch {
      if (generation !== token) return;
      slider(id, null);
      if (action !== 'audio' && action !== 'status') notice.textContent = '変更できませんでした。設定を開き直してください。';
    }
  }
  for (const id of ['light', 'sound']) {
    const input = el('quick-' + id);
    input.oninput = () => { el(input.id + '-value').textContent = input.value + '%'; };
    input.onchange = () => adjust(id, (id === 'light' ? 'set/' : 'volume/') + input.value);
  }
  el('quick-mute').onclick = () => adjust('sound', 'mute');

  function theme() {
    el('quick-theme').textContent = document.documentElement.classList.contains('light') ? 'ダークに変更' : 'ライトに変更';
  }
  el('quick-wallpaper').onclick = () => el('wallpaper').click();
  el('quick-theme').onclick = () => { el('theme').click(); theme(); };
  for (const button of dialog.querySelectorAll('[data-open]')) {
    button.onclick = () => {
      dialog.close();
      el(button.dataset.open).click();
    };
  }

  function summary(data) {
    const active = data?.networks.find(ap => ap.active);
    el('quick-network').textContent = active?.name || (data ? (data.enabled ? '未接続' : 'オフ') : '未設定');
    el('quick-wifi').dataset.active = String(!!active);
    if (data) el('quick-key').textContent = data.desktop ? 'Super + L' : '初回設定';
  }

  async function main() {
    const token = changePage('main');
    theme();
    el('quick-charge').textContent = el('battery-level').textContent + ' ' + el('battery-state').textContent;
    el('quick-network').textContent = '確認中…';
    el('quick-key').textContent = 'ロックを確認';
    slider('light', null);
    slider('sound', null);
    el('quick-lock').disabled = el('quick-wifi').disabled = el('quick-android').disabled = true;
    const [quickConfig, brightnessConfig] = await Promise.all([kioskSession.load('quick'), kioskSession.load('brightness')]);
    if (token !== generation) return;
    session = quickConfig;
    light = brightnessConfig;
    el('quick-lock').disabled = el('quick-wifi').disabled = el('quick-android').disabled = false;
    if (light) adjust('light', 'status');
    if (!session) notice.textContent = errors.setup;
    else adjust('sound', 'audio');
    const wifi = await request('wifi').catch(() => null);
    if (token === generation) summary(wifi);
  }

  el('quick-lock').onclick = async () => {
    const token = generation;
    notice.textContent = '画面をロック中…';
    try {
      await request('lock');
      if (token === generation) dialog.close();
    } catch (error) {
      if (token === generation) notice.textContent = errors[error.message] || errors.lock;
    }
  };

  function row(name, info, action) {
    const button = document.createElement('button');
    const label = document.createElement('span');
    const detail = document.createElement('small');
    button.type = 'button';
    label.textContent = name;
    detail.textContent = info;
    label.append(detail);
    button.append(label);
    button.onclick = () => service(action);
    return button;
  }

  function wifi(data) {
    summary(data);
    wifiEnabled = data.enabled;
    el('wifi-radio').textContent = data.enabled ? 'Wi-Fi をオフ' : 'Wi-Fi をオン';
    el('wifi-radio').disabled = false;
    el('wifi-scan').disabled = !data.enabled;
    el('wifi-manage').disabled = !data.desktop;
    el('wifi-list').replaceChildren(...data.networks.map(ap => {
      const security = !ap.security || ap.security === '--' ? '暗号化なし' : ap.security;
      const button = row(ap.name, (ap.active ? '接続中 · ' : '') + ap.signal + '% · ' + security, ap.action);
      button.dataset.active = String(ap.active);
      button.disabled = ap.active || !data.desktop;
      return button;
    }));
    el('wifi-hint').textContent = !data.enabled ? 'Wi-Fi はオフです。' :
      !data.networks.length ? '周囲のネットワークが見つかりません。' :
      !data.desktop ? '接続先の変更にはデスクトップ設定が必要です。' :
      '接続先を選び、必要なら別ウィンドウでパスワードを入力してください。';
    if (data.failed) notice.textContent = '接続を完了できませんでした。詳細設定で接続先を確認してください。';
  }

  function android(data) {
    const state = !data.installed ? '未導入' : !data.desktop ? '導入済み' :
      !data.initialized ? '初期化が必要' : data.running ? '起動中' : '停止中';
    el('android-status').replaceChildren();
    for (const [label, value] of [
      ['Waydroid', state], ['Binder', data.binder ? '検出' : '未検出'],
      ['画面', data.desktop ? 'Sway' : 'Cage'],
    ]) {
      const dt = document.createElement('dt');
      const dd = document.createElement('dd');
      dt.textContent = label;
      dd.textContent = value;
      el('android-status').append(dt, dd);
    }
    el('android-open').disabled = !data.desktop || !data.initialized;
    el('android-stop').hidden = !data.running;
    el('android-files').hidden = !data.running;
    el('android-files').disabled = data.installing;
    if (data.listFailed) notice.textContent = 'アプリの準備中です。しばらくして再確認してください。';
    if (data.installing) notice.textContent = 'APK をインストール中です。しばらくして再確認してください。';
    if (data.installFailed) notice.textContent = 'APK をインストールできませんでした。';
    el('android-hint').textContent = !data.desktop ? desktop :
      !data.installed || !data.initialized ? 'root で install.sh android-check を実行し、導入条件を確認してください。' :
      data.failed ? '起動できませんでした。Waydroid のサービスとカーネルを確認してください。' :
      'Alt + Tab で Chrome と Android を切り替えます。';
    el('android-list').replaceChildren(...data.apps.map(app => row(app.name, 'Android で開く', app.action)));
  }

  async function service(action) {
    const network = page === 'networks';
    const token = ++generation;
    clearTimeout(refresh);
    confirmation = null;
    const container = el('quick-' + page);
    for (const button of container.querySelectorAll('button')) button.disabled = true;
    notice.textContent = '確認中…';
    try {
      const result = await request(action);
      if (generation !== token) return;
      notice.textContent = '';
      if (result.started || result.stopped) {
        notice.textContent = result.stopped ? '停止を要求しました。' : '別ウィンドウを確認してください。';
        refresh = setTimeout(() => service(network ? 'wifi' : 'android'), 2500);
      } else if (network) wifi(result);
      else android(result);
    } catch (error) {
      if (generation === token) notice.textContent = errors[error.message] ||
        (network ? 'NetworkManager の状態と dev の操作権限を確認してください。' : 'Waydroid の状態を取得できません。');
    } finally {
      if (generation === token) {
        el('wifi-scan').disabled = false;
        el('android-refresh').disabled = false;
        el('android-stop').disabled = false;
      }
    }
  }

  function ask(action, message) {
    if (confirmation === action) return service(action);
    confirmation = action;
    notice.textContent = message + ' もう一度押すと実行します。';
  }

  el('quick-wifi').onclick = () => {
    changePage('networks');
    el('wifi-list').replaceChildren();
    el('wifi-hint').textContent = '';
    service('wifi');
  };
  el('wifi-scan').onclick = () => service('wifi/scan');
  el('wifi-radio').onclick = () => wifiEnabled ? ask('wifi/off', 'Wi-Fi 接続が切れます。') : service('wifi/on');
  el('wifi-manage').onclick = () => service('wifi/manage');
  el('quick-android').onclick = () => {
    changePage('apps');
    el('android-list').replaceChildren();
    el('android-status').replaceChildren();
    el('android-hint').textContent = '';
    el('android-stop').hidden = el('android-files').hidden = true;
    service('android');
  };
  el('android-refresh').onclick = () => service('android');
  el('android-open').onclick = () => service('android/open');
  el('android-stop').onclick = () => ask('android/stop', 'Android アプリをすべて終了します。');
  el('android-files').onclick = async () => {
    const token = changePage('packages');
    el('apk-cancel').textContent = 'キャンセル';
    el('apk-list').replaceChildren();
    el('apk-selection').textContent = '';
    el('apk-install').hidden = true;
    try {
      const data = await request('android/files');
      if (token !== generation) return;
      if (!data.files.length) notice.textContent = 'APK が見つかりません。';
      for (const file of data.files) {
        const button = row(file.name, (file.size / 1048576).toFixed(1) + ' MB', file.action);
        button.onclick = () => {
          el('apk-list').replaceChildren();
          el('apk-selection').textContent = file.name + ' を Android にインストールしますか？';
          el('apk-install').hidden = false;
          el('apk-install').onclick = async () => {
            el('apk-install').hidden = true;
            try {
              await request(file.action);
              if (token !== generation) return;
              el('apk-selection').textContent = 'Waydroid に渡しました。アプリ一覧で結果を確認してください。';
              el('apk-cancel').textContent = '一覧に戻る';
            } catch (error) {
              if (token === generation) notice.textContent = errors[error.message] || 'APK を開けませんでした。';
            }
          };
        };
        el('apk-list').append(button);
      }
    } catch {
      if (token === generation) notice.textContent = 'ダウンロード先を確認できませんでした。';
    }
  };
  function back() {
    if (page === 'packages') {
      el('quick-android').click();
    } else main();
  }
  el('apk-cancel').onclick = el('quick-back').onclick = back;
  el('quick-close').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    generation++;
    clearTimeout(refresh);
    el('apk-list').replaceChildren();
    el('apk-selection').textContent = '';
    el('apk-install').onclick = null;
  });
  document.addEventListener('keydown', event => {
    if (dialog.open && event.key === 'Escape' && page !== 'main' && !event.repeat && !event.isComposing) {
      event.preventDefault();
      back();
    }
  }, true);
  el('quick').onclick = el('clock-open').onclick = () => {
    main();
    dialog.showModal();
  };
})();
