// Usage: start the app (uvicorn serving web/dist on :8766), then: npm i axe-core playwright && node scripts/a11y_scan.js
// Runs axe-core on welcome and results states at desktop (1280) and mobile (390) widths.
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch(); const results = {};
  for (const [name, w] of [['desktop',1280],['mobile',390]]) {
    const p = await b.newPage({ viewport: { width: w, height: 900 }, bypassCSP: true });
    await p.goto('http://127.0.0.1:8766/');
    await p.addScriptTag({ content: fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8') });
    const welcome = await p.evaluate(() => axe.run());
    await p.click('text=Generate demo scenario');
    await p.waitForSelector('text=Forecast portfolio', { timeout: 60000 });
    const full = await p.evaluate(() => axe.run());
    results[name] = { welcome: welcome.violations.map(v => [v.id, v.impact, v.nodes.length]), full: full.violations.map(v => [v.id, v.impact, v.nodes.length, v.nodes[0].html.slice(0,100)]) };
    if (name==='desktop') await p.screenshot({ path: 'desktop.png', fullPage: false });
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    results[name].horizontalOverflow = overflow;
  }
  console.log(JSON.stringify(results, null, 1)); await b.close();
})();
