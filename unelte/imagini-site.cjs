// Renders the favicon set and the social-sharing image (og.jpg) from HTML, with the site's fonts.
//   node unelte/imagini-site.cjs   (needs playwright-core and a Chromium; run from final/)
// Writes static/favicon-48.png, static/favicon-192.png, static/apple-touch-icon.png, static/favicon.ico
// (an ICO that wraps the 48 px PNG) and static/og.jpg (1200x630). Re-run if the name or address changes.
const path = require('path'), fs = require('fs'), os = require('os');
const pw = process.env.PLAYWRIGHT || 'playwright-core';
const { chromium } = require(pw);
const dir = path.join(os.homedir(), '.cache/ms-playwright');
const hs = fs.readdirSync(dir).find(d => d.startsWith('chromium_headless_shell'));
const exe = fs.readdirSync(path.join(dir, hs)).map(d => path.join(dir, hs, d, 'chrome-headless-shell')).find(fs.existsSync);
const S = path.resolve('static');
const birou = JSON.parse(fs.readFileSync('continut/birou.json', 'utf8'));
const fonts = fs.readFileSync(path.join(S, 'site.css'), 'utf8').split('\n').filter(l => l.startsWith('@font-face')).join('\n')
  .replace(/url\(fonts\//g, 'url(file://' + S + '/fonts/');
const icon = s => `<html><head><style>${fonts}html,body{margin:0}div{width:${s}px;height:${s}px;background:#9c4a28;color:#fff;display:grid;place-items:center;
  font:500 ${Math.round(s * .78)}px/1 Gelasio;padding-top:${Math.round(s * .04)}px;box-sizing:border-box}</style></head><body><div>A</div></body></html>`;
const og = `<html><head><style>${fonts}
html,body{margin:0}body{width:1200px;height:630px;display:grid;grid-template-columns:690px 510px;background:#fff;color:#1b1e23;font-family:'Libre Franklin'}
.t{padding:64px 56px 56px 64px;display:flex;flex-direction:column;border-top:10px solid #9c4a28}
.n{font:500 34px Gelasio;margin:0 0 auto}
h1{font:400 58px/1.08 Gelasio;letter-spacing:-.015em;margin:0 0 28px}
p{font-size:23px;line-height:1.4;color:#4a505a;margin:0}
img{width:510px;height:630px;object-fit:cover;object-position:50% 40%;display:block}
</style></head><body><div class="t"><p class="n">${birou.nume}</p><h1>Expertize contabile, evaluări și audit în Constanța</h1>
<p>${birou.adresa}<br>${birou.reper}</p></div><img src="file://${S}/foto/marchiza-1000.jpg"></body></html>`;
function ico(png) { // ICO header + one PNG entry (supported by every current browser)
  const h = Buffer.alloc(22); h.writeUInt16LE(0, 0); h.writeUInt16LE(1, 2); h.writeUInt16LE(1, 4);
  h.writeUInt8(48, 6); h.writeUInt8(48, 7); h.writeUInt8(0, 8); h.writeUInt8(0, 9); h.writeUInt16LE(1, 10); h.writeUInt16LE(32, 12);
  h.writeUInt32LE(png.length, 14); h.writeUInt32LE(22, 18); return Buffer.concat([h, png]);
}
async function open(p, htmlText) { // a file:// page may load the local fonts and photo; an in-memory one may not
  const f = path.join(os.tmpdir(), 'aris-imagine-' + process.pid + '.html');
  fs.writeFileSync(f, htmlText); await p.goto('file://' + f, { waitUntil: 'load' });
  await p.evaluate(() => document.fonts.ready); fs.unlinkSync(f);
}
(async () => {
  const br = await chromium.launch({ executablePath: exe });
  for (const [s, f] of [[48, 'favicon-48.png'], [192, 'favicon-192.png'], [180, 'apple-touch-icon.png']]) {
    const p = await br.newPage({ viewport: { width: s, height: s } });
    await open(p, icon(s));
    await p.screenshot({ path: path.join(S, f) }); await p.close();
  }
  fs.writeFileSync(path.join(S, 'favicon.ico'), ico(fs.readFileSync(path.join(S, 'favicon-48.png'))));
  const p = await br.newPage({ viewport: { width: 1200, height: 630 } });
  await open(p, og);
  await p.screenshot({ path: path.join(S, 'og.jpg'), type: 'jpeg', quality: 86 });
  await br.close(); console.log('ok');
})();
