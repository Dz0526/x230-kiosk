'use strict';

(() => {
  const dialog = document.getElementById('terminal-dialog');
  const message = document.getElementById('terminal-message');
  const controls = document.getElementById('terminal-controls');
  const slot = document.getElementById('terminal-slot');
  const buttons = controls.querySelectorAll('[data-target]');
  const errors = {
    setup: '初回設定が必要です。X230 で ttyd と tmux をインストールし、最新のセットアップから sh x230-setup/install.sh terminal を実行してください。',
    missing: 'X230 に ttyd と tmux をインストールしてください。',
    inactive: 'X230 の画面に戻ってから、もう一度開いてください。',
    unknown: '接続先の SSH 設定を確認してください。',
    backend: 'ttyd を起動できませんでした。UNIX ソケット対応を確認してください。',
    unavailable: '接続できませんでした。ターミナルの設定後は dev にログインし直してください。',
  };
  let session;
  let opening = false;

  async function request(config, action) {
    const response = await kioskSession.post(config, action);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data;
  }

  document.getElementById('terminal-close').addEventListener('click', () => dialog.close());
  document.getElementById('terminal').addEventListener('click', async () => {
    dialog.showModal();
    controls.hidden = true;
    message.textContent = '接続先を確認中…';
    try {
      session = await kioskSession.load('terminal');
      if (!session) throw new Error('setup');
      const { targets } = await request(session, 'targets');
      for (const button of buttons) {
        button.disabled = !targets.includes(button.dataset.target);
        if (button.dataset.target !== 'local') {
          button.querySelector('span').textContent = button.disabled ? 'SSH 未設定' : 'SSH';
        }
      }
      controls.hidden = false;
      message.textContent = '接続先を選ぶと新しいタブで開きます。同じ接続先と番号で作業を再開できます。';
    } catch (error) {
      message.textContent = errors[error.message] || errors.unavailable;
    }
  });

  for (const button of buttons) {
    button.addEventListener('click', async () => {
      if (opening) return;
      const tab = window.open('about:blank', '_blank');
      if (!tab) {
        message.textContent = 'ターミナルを開くにはポップアップを許可してください。';
        return;
      }
      tab.opener = null;
      opening = true;
      try {
        const config = session;
        const { ticket } = await request(config, 'open/' + button.dataset.target + '-' + slot.value);
        if (!/^[a-f0-9]{48}$/.test(ticket)) throw new Error();
        tab.location.replace('http://127.0.0.1:' + config.port + '/' + ticket + '/');
        dialog.close();
      } catch (error) {
        tab.close();
        message.textContent = errors[error.message] || errors.unavailable;
      } finally {
        opening = false;
      }
    });
  }
})();
