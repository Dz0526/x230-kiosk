const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { resolve } = require('node:path');

(async () => {
  const browser = await chromium.launch({channel: 'chrome'});
  try {
    const context = await browser.newContext({viewport: {width: 1366, height: 625}});
    context.setDefaultTimeout(5000);
    const home = await context.newPage();
    await context.route(/^https?:\/\/(?!127\.0\.0\.1:)/, route => route.abort());
    await home.goto(process.argv[2]);
    await home.click('#brightness');
    await home.check('#saver');
    await home.waitForFunction(() => document.querySelector('#brightness-value').textContent === '35%');
    await home.uncheck('#saver');
    await home.waitForFunction(() => document.querySelector('#brightness-value').textContent === '84%');
    await home.keyboard.press('Escape');

    const launch = async (number, target = 'local') => {
      await home.bringToFront();
      await home.click('#terminal');
      await home.waitForSelector('#terminal-controls:not([hidden])');
      assert.equal(await home.isDisabled('[data-target="omarchy"]'), target === 'local');
      assert(await home.isDisabled('[data-target="macbook"]'));
      await home.selectOption('#terminal-slot', number);
      const [tab] = await Promise.all([context.waitForEvent('page'), home.click('[data-target="' + target + '"]')]);
      await tab.waitForFunction(title => document.title === title, 'X230 · ' + target + '-' + number);
      assert.equal(await tab.evaluate(() => window.opener), null);
      return tab;
    };
    const execute = async (tab, text, marker) => {
      await tab.keyboard.type(text);
      await tab.keyboard.press('Enter');
      const path = resolve(process.env.HOME, marker);
      for (let n = 0; n < 60 && (!fs.existsSync(path) || !fs.statSync(path).size); ++n) {
        await new Promise(r => setTimeout(r, 50));
      }
      assert.equal(fs.readFileSync(path, 'utf8'), 'ok');
    };
    const first = await launch('1');
    await execute(first, 'X230_TEST=ok; printf "$X230_TEST" > first', 'first');
    await first.close();
    const second = await launch('2');
    await execute(second, 'test -z "$X230_TEST" && printf ok > second', 'second');
    const resumed = await launch('1');
    await execute(resumed, 'printf "$X230_TEST" > resumed', 'resumed');
    fs.mkdirSync(resolve(process.env.HOME, '.ssh'), {recursive: true});
    fs.writeFileSync(resolve(process.env.HOME, '.ssh/config'), 'Host omarchy\n');
    const remote = await launch('1', 'omarchy');
    await execute(remote, 'printf ok > remote', 'remote');
    assert.equal(fs.readFileSync(resolve(process.env.HOME, 'ssh-test'), 'utf8'), 'ok');
    console.log('Brightness, local terminal input, reattachment and mock SSH passed.');
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
