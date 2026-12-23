const {chromium} = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({channel: 'chrome'});
  try {
    const page = await browser.newPage({viewport: {width: 1366, height: 625}});
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.setDefaultTimeout(6000);
    await page.route(/^https?:\/\/(?!127\.0\.0\.1:)/, route => route.abort());
    await page.goto(process.argv[2]);
    const checkLayout = async () => {
      assert(await page.evaluate(() => {
        const d = document.querySelector('#system-dialog');
        return d.clientWidth === d.scrollWidth && d.getBoundingClientRect().bottom <= innerHeight &&
          document.documentElement.scrollWidth <= innerWidth;
      }));
    };
    await page.click('#battery');
    await page.waitForSelector('#system-energy');
    assert.equal(await page.textContent('#sys-watts'), '8 W');
    assert.equal(await page.textContent('#sys-left'), '3時間0分');
    assert.equal(await page.textContent('#sys-health'), '80%');
    assert(await page.isVisible('#sys-limit'));
    await checkLayout();
    await page.selectOption('#sys-mode', 'reading');
    await page.click('#sys-switch');
    await page.getByText('現在は省電力（手動）', {exact: false}).waitFor();
    await page.click('[data-page="boot"]');
    await page.waitForSelector('#system-boot');
    assert.equal(await page.textContent('#sys-time'), '9.3 秒');
    await page.click('#system-close');
    await page.click('#updates');
    await page.getByText('本体設定を受信しました').waitFor();
    assert.match(await page.textContent('#device-state'), /aaaa1111 → bbbb2222/);
    assert.equal(await page.getAttribute('#updates', 'data-update'), 'restart');
    await page.click('#update-restart');
    await page.waitForSelector('#power-cancel');
    await page.click('#power-cancel');
    await page.click('#updates');
    await page.click('#open-os');
    await page.click('#sys-check');
    await page.getByText('更新候補 1 件').waitFor();
    await page.click('#sys-packages summary');
    assert.equal(await page.textContent('#sys-packages li'), 'www-client/google-chrome-150');
    assert.match(await page.textContent('#sys-next'), /x230-os apply/);
    await checkLayout();
    await page.setViewportSize({width: 360, height: 600});
    await page.click('[data-page="energy"]');
    await page.waitForSelector('#system-energy');
    await checkLayout();
    await page.click('#sys-measure');
    await page.getByText('計測中…', {exact: true}).waitFor();
    assert.deepEqual(errors, []);
    console.log('Battery, reading mode, first paint, OS plan and narrow layout passed.');
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
