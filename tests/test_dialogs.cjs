// Run with Node, Playwright and Chrome. Use a temporary profile and no power service.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

const menus = [
  ['quick', 'quick-dialog', 'quick-close'],
  ['battery', 'system-dialog', 'system-close'],
  ['terminal', 'terminal-dialog', 'terminal-close'],
  ['power', 'power-dialog', 'power-close'],
  ['updates', 'update-dialog', 'update-close'],
  ['brightness', 'brightness-dialog', 'brightness-close'],
  ['login', 'accounts', 'close'],
];

test('home dialogs across a frozen tab and repeated keys', async t => {
  const browser = await chromium.launch({ channel: 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(3000);
  await page.route(/^https?:/, route => route.abort());
  await page.goto(pathToFileURL(resolve(__dirname, '../index.html')).href);
  const cdp = await page.context().newCDPSession(page);
  const resume = async () => {
    await cdp.send('Page.setWebLifecycleState', { state: 'frozen' });
    await cdp.send('Page.setWebLifecycleState', { state: 'active' });
    await page.bringToFront();
  };
  await resume();

  for (const [trigger, id, close] of menus) {
    await t.test(trigger, async () => {
      const dialog = page.locator('#' + id);
      const button = page.locator('#' + trigger);
      const stillOpen = async action => {
        assert(await dialog.isVisible(), id + ' closed after ' + action);
      };
      for (const key of ['Escape', 'Enter', 'Space']) {
        await page.locator('h1').click();
        await page.keyboard.down(key);
        try {
          await button.click();
          await page.keyboard.down(key); // Chrome marks the second keydown as a repeat.
        } finally {
          await page.keyboard.up(key);
        }
        await stillOpen(key + ' repeat');
        await page.keyboard.press('Escape');
        assert(await dialog.isHidden());
        assert.equal(await page.evaluate(() => document.activeElement.id), trigger);
      }

      await button.focus();
      await page.keyboard.down('Enter');
      await page.keyboard.down('Enter');
      await page.keyboard.up('Enter');
      await stillOpen('holding Enter on the opener');
      assert(await dialog.locator('h2:focus').count(), 'the close button must not receive initial focus');
      await page.keyboard.press('Space');
      await stillOpen('Space on the title');
      await resume();
      await stillOpen('resume');
      await dialog.evaluate(el => el.requestClose());
      await stillOpen('a close request without a fresh Escape');
      await page.locator('#' + close).click();
      assert(await dialog.isHidden());
    });
  }
});

test('refresh an idle installed home once after sleep, without interrupting work', async t => {
  const fs = require('node:fs');
  const dir = fs.mkdtempSync(resolve(require('node:os').tmpdir(), 'x230-resume-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const home = resolve(dir, 'current');
  fs.mkdirSync(home);
  fs.cpSync(resolve(__dirname, '../assets'), resolve(home, 'assets'), { recursive: true });
  const html = fs.readFileSync(resolve(__dirname, '../index.html'), 'utf8');
  fs.writeFileSync(resolve(home, 'index.html'),
    html.replace('</head>', '<meta name="x230-release" content="test"></head>'));
  fs.writeFileSync(resolve(home, 'version.js'), 'document.currentScript.dataset.release = "test";');

  const browser = await chromium.launch({ channel: 'chrome' });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(4000);
  await page.route(/^https?:/, route => route.abort());
  const url = pathToFileURL(resolve(home, 'index.html')).href;
  let navigations = 0;
  page.on('framenavigated', frame => {
    if (frame === page.mainFrame()) navigations++;
  });
  await page.clock.install();
  await page.goto(url);
  await page.clock.fastForward(120000); // Both clocks advance during ordinary tab throttling.
  assert.equal(navigations, 1);

  // Simulate Linux suspend by advancing wall time only.
  const sleep = () => page.evaluate(() => {
    const now = Date.now;
    Date.now = () => now() + 60000;
  });
  const expectRefresh = async () => {
    const before = navigations;
    await Promise.all([page.waitForEvent('load'), page.clock.fastForward(3000)]);
    await page.clock.fastForward(65000);
    assert.equal(navigations, before + 1);
    assert.equal(page.url(), url);
  };
  await sleep();
  await expectRefresh();
  await page.click('#power');
  await sleep();
  await page.clock.fastForward(65000);
  assert.equal(navigations, 2);
  assert(await page.isVisible('#power-dialog'));
  await page.keyboard.press('Escape');
  await expectRefresh();

  await page.fill('#address', '下書き');
  await page.locator('h1').click();
  await sleep();
  await page.clock.fastForward(65000);
  assert.equal(navigations, 3);
  assert.equal(await page.inputValue('#address'), '下書き');
  await page.fill('#address', '');
  await page.clock.fastForward(3000);
  assert.equal(navigations, 3);
  await page.locator('h1').click();
  await expectRefresh();

  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await sleep();
  await page.clock.fastForward(65000);
  assert.equal(navigations, 4);
  await page.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expectRefresh();
});
