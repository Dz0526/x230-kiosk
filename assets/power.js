'use strict';

(() => {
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

  // The launcher writes the capability outside the updatable release tree.
  function loadSession() {
    if (location.protocol !== 'file:' || window !== window.top ||
        !document.querySelector('meta[name="x230-release"]')) return null;
    return new Promise(resolve => {
      const script = document.createElement('script');
      script.src = '../power-session.js?' + Date.now();
      script.onload = () => {
        const { port, key } = script.dataset;
        script.remove();
        resolve(/^\d{1,5}$/.test(port) && /^[a-f0-9]{64}$/.test(key) ? { port, key } : null);
      };
      script.onerror = () => {
        script.remove();
        resolve(null);
      };
      document.head.append(script);
    });
  }

  button.addEventListener('click', async () => {
    if (dialog.open || sending) return;
    title.textContent = '電源';
    message.textContent = '電源設定を確認中…';
    options.hidden = actions.hidden = true;
    dialog.showModal();
    session = await loadSession();
    if (!dialog.open) return;
    if (!session) {
      message.textContent = '電源メニューは本体での初回設定後に使えます。今すぐ電源を切るには、作業を保存し、Ctrl + Alt + F2 で root にログインして poweroff を実行してください。';
      return;
    }
    message.textContent = 'このX230の電源を操作します。';
    options.hidden = false;
  });

  for (const choice of options.querySelectorAll('button')) {
    choice.addEventListener('click', () => {
      action = choice.dataset.power;
      title.textContent = labels[action] + 'しますか？';
      message.textContent = 'すべてのタブが閉じます。保存していない作業は失われることがあります。';
      options.hidden = true;
      actions.hidden = false;
      confirm.textContent = labels[action];
      cancel.focus();
    });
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
      const response = await fetch('http://127.0.0.1:' + session.port + '/' + action, {
        method: 'POST',
        body: session.key,
        credentials: 'omit',
        referrerPolicy: 'no-referrer',
        redirect: 'error',
        signal: AbortSignal.timeout(12000),
      });
      if (response.status !== 204) throw new Error();
      message.textContent = '電源操作を受け付けました。';
    } catch {
      message.textContent = '電源操作を確認できませんでした。X230がそのまま動いている場合は、TTY1で dev にログインし直して、電源の権限を確認してください。';
    } finally {
      sending = false;
    }
  });
})();
