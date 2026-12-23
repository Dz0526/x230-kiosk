const { chromium } = require('playwright');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({channel: 'chrome'});
  try {
    const page = await browser.newPage({viewport:{width:1366,height:625}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.setDefaultTimeout(4500);
    await page.route(/^https?:\/\/(?!127\.0\.0\.1:)/, route => route.abort());
    const check = async (id, text) => page.waitForFunction(([id,text]) =>
      document.getElementById(id).textContent.includes(text), [id,text]);
    const capture = async name => {
      if (process.env.X230_TEST_SHOTS) {
        await page.screenshot({path: process.env.X230_TEST_SHOTS + '/' + name + '.png'});
      }
    };
    await page.goto(process.argv[2]);
    await page.click('#clock');
    await check('quick-network', 'Home:5G');
    await check('quick-light-value', '65%');
    await capture('quick');
    await page.focus('#quick-light');
    await page.keyboard.press('ArrowRight');
    await check('quick-light-value', '66%');
    await page.waitForSelector('#quick-light:enabled');
    await page.locator('#quick-light').evaluate(range => {
      range.value = '70';
      range.dispatchEvent(new Event('change'));
    });
    await check('quick-light-value', '70%');
    await page.click('#quick-mute');
    await page.waitForSelector('#quick-mute[aria-pressed=true]');
    await page.click('#quick-wifi');
    await check('wifi-list', '<b>Office</b>');
    assert.equal(await page.locator('#wifi-list b').count(), 0);
    await capture('wifi');
    await page.click('#wifi-radio');
    await check('quick-notice', 'もう一度');
    await page.click('#wifi-radio');
    await check('wifi-hint', 'オフ');
    await page.click('#wifi-radio');
    await page.click('#wifi-list button:enabled');
    await check('quick-notice', 'ウィンドウ');
    await page.keyboard.press('Escape');
    await page.click('#quick-android');
    await check('android-list', 'Books');
    await capture('android');
    await page.click('#android-files');
    await page.click('#apk-list button');
    await check('apk-selection', 'Books.apk');
    await page.click('#apk-cancel');
    await page.click('#android-files');
    await page.click('#apk-list button');
    await page.click('#apk-install');
    await check('apk-selection', 'Waydroid');
    await page.click('#quick-back');
    await page.click('#android-list button');
    await check('quick-notice', 'ウィンドウ');
    await page.click('#android-refresh');
    await page.click('#android-stop');
    await check('quick-notice', 'もう一度');
    await page.click('#android-stop');
    await check('quick-notice', '停止を要求');
    await page.click('#quick-back');
    await page.click('#quick-lock');
    await page.waitForSelector('#quick-dialog', {state:'hidden'});
    await page.setViewportSize({width:360,height:640});
    await page.click('#quick');
    await check('quick-network', 'Home:5G');
    await capture('narrow');
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      document.querySelector('#quick-dialog').scrollWidth <= document.querySelector('#quick-dialog').clientWidth));
    await page.click('#quick-dialog [data-open=power]');
    assert(await page.isVisible('#power-dialog'));
    assert.deepEqual(errors, []);
    console.log('Quick settings, Wi-Fi, Waydroid, lock and narrow layout passed.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
