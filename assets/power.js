'use strict';

const confirmUpdateRestart = (() => {
  const button = document.getElementById('power');
  const dialog = document.getElementById('power-dialog');
  const title = document.getElementById('power-title');
  const message = document.getElementById('power-message');
  const options = document.getElementById('power-options');
  const actions = document.getElementById('power-actions');
  const cancel = document.getElementById('power-cancel');
  const confirm = document.getElementById('power-confirm');
  const labels = { poweroff: 'シャットダウン', reboot: '再起動' };
  let session;
  let action;
  let sending = false;

  button.addEventListener('click', () => open());

  async function open(request) {
    if (dialog.open || sending) return;
    title.textContent = '電源';
    message.textContent = '電源設定を確認中…';
    options.hidden = actions.hidden = true;
    dialog.showModal();
    session = await kioskSession.load('power');
    if (!dialog.open) return;
    if (!session) {
      if (request) {
        message.textContent = '電源メニューが未設定です。作業を保存して Chrome を終了し、TTY1 で dev にログインし直すと、更新が反映されます。';
        return;
      }
      message.textContent = '電源メニューは本体での初回設定後に使えます。今すぐ電源を切るには、作業を保存し、Ctrl + Alt + F2 で root にログインして poweroff を実行してください。';
      return;
    }
    if (request) {
      ask(request);
      return;
    }
    message.textContent = 'このX230の電源を操作します。';
    options.hidden = false;
  }

  function ask(choice) {
    action = choice;
    title.textContent = labels[action] + 'しますか？';
    message.textContent = 'X230 本体を' + labels[action] + 'します。すべてのタブが閉じます。保存していない作業は失われることがあります。';
    options.hidden = true;
    actions.hidden = false;
    confirm.textContent = labels[action];
    cancel.focus();
  }

  for (const choice of options.querySelectorAll('button')) {
    choice.addEventListener('click', () => ask(choice.dataset.power));
  }

  cancel.addEventListener('click', () => dialog.close());
  document.getElementById('power-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    action = null;
    session = null;
  });

  confirm.addEventListener('click', async () => {
    if (!session || !action || sending) return;
    sending = true;
    actions.hidden = true;
    title.textContent = '電源';
    message.textContent = labels[action] + 'を要求しています…';
    try {
      const response = await kioskSession.post(session, action);
      if (response.status !== 204) throw new Error();
      message.textContent = '電源操作を受け付けました。';
    } catch {
      message.textContent = '電源操作を確認できませんでした。X230がそのまま動いている場合は、TTY1で dev にログインし直して、電源の権限を確認してください。';
    } finally {
      sending = false;
    }
  });
  return () => open('reboot');
})();
