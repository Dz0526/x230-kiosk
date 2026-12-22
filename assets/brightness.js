'use strict';

(() => {
  const dialog = document.getElementById('brightness-dialog');
  const controls = document.getElementById('brightness-controls');
  const range = document.getElementById('brightness-range');
  const value = document.getElementById('brightness-value');
  const down = document.getElementById('brightness-down');
  const up = document.getElementById('brightness-up');
  const message = document.getElementById('brightness-message');
  const saver = document.getElementById('saver');
  const option = document.getElementById('saver-option');
  const errors = {
    setup: '初回は X230 の root で最新のセットアップから sh x230-setup/install.sh brightness を実行します。設定済みなら、本体を再起動してください。',
    missing: '内蔵画面のバックライトが見つかりません。X230 のディスプレイ設定を確認してください。',
    permission: '明るさを変更する権限がありません。初回設定後に X230 を再起動してください。',
    inactive: 'X230 の画面に戻ってから、もう一度開いてください。',
    device: '明るさを確認できませんでした。この画面を閉じてもう一度お試しください。',
  };
  let session;
  let step;
  let pending;
  let timer;
  let writing;
  let generation = 0;

  function show(percent, writable = true) {
    range.value = percent;
    value.textContent = percent + '%';
    range.setAttribute('aria-valuetext', value.textContent);
    range.disabled = !writable;
    down.disabled = !writable || percent <= Number(range.min);
    up.disabled = !writable || percent >= Number(range.max);
    controls.hidden = false;
    message.textContent = writable ? '' : errors.permission;
  }

  async function request(action) {
    const response = await kioskSession.post(session, action);
    const data = await response.json();
    if (!response.ok) throw new Error(errors[data.error] || errors.device);
    if (!Number.isInteger(data.percent) || data.percent < 0 || data.percent > 100) throw new Error();
    return data;
  }

  function failed(error) {
    controls.hidden = true;
    option.hidden = true;
    message.textContent = Object.values(errors).includes(error.message) ? error.message : errors.device;
  }

  saver.addEventListener('change', async () => {
    const id = generation;
    const action = saver.checked ? 'saver/on' : 'saver/off';
    saver.disabled = true;
    flush();
    while (writing) await writing;
    if (id !== generation) return;
    range.disabled = up.disabled = down.disabled = true;
    writing = request(action).then(data => {
      if (generation !== id) return;
      saver.checked = data.saver;
      saver.disabled = !data.writable;
      show(data.percent, data.writable);
    }).catch(error => {
      if (generation === id) failed(error);
    }).finally(() => { writing = null; });
  });

  // Only one write in flight. Keep the last drag position, including on close.
  function flush() {
    clearTimeout(timer);
    timer = null;
    if (writing || pending == null) return;
    const target = pending;
    const id = generation;
    pending = null;
    writing = request('set/' + target).then(data => {
      if (id === generation && pending == null) show(data.percent, data.writable);
    }).catch(error => {
      pending = null;
      if (id === generation) failed(error);
    }).finally(() => {
      writing = null;
      flush();
    });
  }

  function change(percent) {
    pending = Math.min(100, Math.max(Number(range.min), percent));
    show(pending);
    if (!timer) timer = setTimeout(flush, 80);
  }

  range.addEventListener('input', () => change(range.valueAsNumber));
  range.addEventListener('change', flush);
  down.addEventListener('click', () => { change(range.valueAsNumber - step); flush(); });
  up.addEventListener('click', () => { change(range.valueAsNumber + step); flush(); });
  document.getElementById('brightness-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    ++generation;
    flush();
  });

  document.getElementById('brightness').addEventListener('click', async () => {
    const id = ++generation;
    controls.hidden = true;
    option.hidden = true;
    message.textContent = '明るさを確認中…';
    dialog.showModal();
    try {
      while (writing) await writing;
      const config = await kioskSession.load('brightness');
      if (id !== generation) return;
      if (!config) throw new Error(errors.setup);
      session = config;
      const data = await request('status');
      if (id !== generation) return;
      step = data.step;
      range.min = data.minimum;
      option.hidden = typeof data.saver !== 'boolean';
      saver.checked = !!data.saver;
      saver.disabled = !data.writable;
      show(data.percent, data.writable);
      if (data.writable) range.focus();
    } catch (error) {
      if (id === generation) failed(error);
    }
  });
})();
