'use strict';

(() => {
  const button = document.getElementById('updates');
  const dialog = document.getElementById('update-dialog');
  const state = document.getElementById('update-state');
  const message = document.getElementById('update-message');
  const details = document.getElementById('update-details');
  const progress = document.getElementById('update-progress');
  const check = document.getElementById('update-check');
  const reload = document.getElementById('update-reload');
  const restart = document.getElementById('update-restart');
  const address = document.getElementById('address');
  const release = document.querySelector('meta[name="x230-release"]')?.content;
  const dateFormat = new Intl.DateTimeFormat('ja-JP', { dateStyle: 'short', timeStyle: 'medium' });
  const labels = {
    current: '最新の状態です',
    checking: '更新を確認中…',
    downloading: 'アップデートをダウンロード中…',
    verifying: 'ダウンロードを検証中…',
    reload: '新しいホームを受信しました',
    restart: '再起動すると更新されます',
    error: '更新に失敗しました',
    paused: '自動更新を一時停止中です',
    setup: '手動で更新を確認できません',
    unavailable: '更新状況を取得できません',
  };
  const hints = {
    current: '5分ごとにメインPCの更新を確認します。',
    checking: 'メインPCに新しいホームがあるか確認しています。',
    downloading: 'この画面を閉じてもダウンロードは続きます。',
    verifying: 'ファイルを確認してから新しいホームに切り替えます。',
    reload: 'このタブを再読み込みすると反映されます。他のタブはそのまま使えます。',
    restart: 'Chrome の起動設定が変わりました。作業を保存してから再起動してください。',
    paused: '前の版に戻したため、更新を停止しています。本体で再開できます。',
    setup: release ? '本体で更新ボタンを設定した後は、一度再起動してください。電源メニューだけを設定した場合は、更新ボタンの設定も必要です。' :
      '手動で開いたホームでは、更新を確認できません。X230 の自動起動版で使えます。',
    unavailable: '本体の更新サービスに接続できません。もう一度確認してください。',
    certificate: 'X230 の日時と配信元の証明書を確認してください。',
    connection: 'メインPCの電源と、同じLANにつながっているかを確認してください。',
    invalid: '受信したファイルを確認できませんでした。配信元を確認してください。',
    storage: 'X230 の空き容量と書き込み権限を確認してください。',
  };
  let session;
  let timer;
  let request;

  function render(data) {
    const busy = ['checking', 'downloading', 'verifying'].includes(data.state);
    const changed = data.version && data.version !== release;
    let mode = data.state;
    if (mode === 'idle') mode = data.restart ? 'restart' : changed ? 'reload' : 'current';
    const color = busy ? 'busy' : mode === 'reload' ? 'current' : mode === 'unavailable' ? 'error' : mode;
    button.dataset.update = dialog.dataset.update = color;
    const label = labels[mode];
    button.title = 'ホームの更新　' + label;
    button.setAttribute('aria-label', button.title);
    if (state.textContent !== label) state.textContent = label;
    progress.hidden = mode !== 'downloading';
    if (data.progress == null) progress.removeAttribute('value');
    else progress.value = data.progress;

    let hint = hints[mode];
    if (mode === 'error') {
      hint = (hints[data.error] || hints.connection) + ' 1分後に再試行します。';
      if (data.restart) hint += ' 受信済みの起動設定は再起動で反映されます。';
    }
    if (data.restart && !data.power && (mode === 'restart' || mode === 'error')) {
      hint += ' Chrome を終了し、TTY1 で dev に再ログインしても反映できます。';
    }
    if (mode === 'reload' && address.value) hint = '検索欄の入力を消すか、検索を終えてから再読み込みしてください。';
    message.textContent = hint;
    details.textContent = data.checked ? '最終確認　' + dateFormat.format(data.checked) : '';
    check.hidden = mode === 'setup' || mode === 'paused';
    check.disabled = busy;
    check.textContent = busy ? '更新中…' : color === 'error' ? 'もう一度確認' : '今すぐ確認';
    reload.hidden = mode !== 'reload' || !!address.value;
    restart.hidden = !data.restart || !data.power || busy || mode === 'paused';
    return busy;
  }

  async function refresh(action = 'status') {
    if (request) {
      if (action === 'status') return request;
      await request;
      if (check.disabled || check.hidden) return;
    }
    clearTimeout(timer);
    request = fetchStatus(action);
    try {
      await request;
    } finally {
      request = null;
    }
  }

  async function fetchStatus(action) {
    let busy = false;
    try {
      if (!session) session = await kioskSession.load('update');
      if (!session) {
        render({ state: 'setup' });
        return;
      }
      const response = await kioskSession.post(session, action);
      if (!response.ok) throw new Error();
      busy = render(await response.json());
    } catch {
      session = null;
      render({ state: 'unavailable' });
    } finally {
      if (session && !document.hidden) {
        timer = setTimeout(() => refresh(), busy ? 350 : dialog.open ? 2000 : 30000);
      }
    }
  }

  button.addEventListener('click', () => {
    dialog.showModal();
    refresh();
  });
  document.getElementById('update-close').addEventListener('click', () => dialog.close());
  check.addEventListener('click', () => refresh('check'));
  restart.addEventListener('click', async () => {
    await refresh();
    if (dialog.open && !restart.hidden) {
      dialog.close();
      confirmUpdateRestart();
    }
  });
  reload.addEventListener('click', () => {
    if (!address.value) location.reload();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(timer);
    else refresh();
  });
  if (!document.hidden) refresh();
})();
