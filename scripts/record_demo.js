// Record the live demo to docs/img/demo.mp4 and docs/img/demo.gif.
// Needs Playwright (or playwright-core) and ffmpeg:
//   node scripts/record_demo.js
// Overrides: PLAYWRIGHT=<module path>  FFMPEG=<exe>  DEMO_URL=<url>
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const URL = process.env.DEMO_URL || 'https://yelwii.github.io/RoofGeo/';
const FFMPEG = process.env.FFMPEG || 'ffmpeg';
const OUT = path.join(__dirname, '..', 'docs', 'img');
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'roofgeo-'));
// Zoom frames dominate GIF size (every pixel changes), so they get a lower frame rate.
// 800 px / 10 fps keeps the GIF under 5 MB.
const [GIF_W, GIF_FPS, GIF_ZOOM_FPS] = [800, 10, 5];

const CURSOR = () => {
  const style = document.createElement('style');
  style.textContent = `
    #cur{position:fixed;left:0;top:0;z-index:99999;pointer-events:none;width:22px;height:22px}
    .rip{position:fixed;z-index:99998;pointer-events:none;width:36px;height:36px;margin:-18px;border-radius:50%;
         border:3px solid #fff;box-shadow:0 0 0 1px #13211f;animation:rip .45s ease-out forwards}
    @keyframes rip{from{transform:scale(.2);opacity:1}to{transform:scale(1.2);opacity:0}}`;
  const cur = document.createElement('div');
  cur.id = 'cur';
  cur.innerHTML = '<svg viewBox="0 0 22 22" width="22" height="22"><path d="M2 1v17l4.6-4.2 3 7 3.4-1.5-3-6.8H16z" fill="#13211f" stroke="#fff" stroke-width="1.5"/></svg>';
  document.head.append(style);
  document.body.append(cur);
  addEventListener('mousemove', e => { cur.style.transform = `translate(${e.clientX - 2}px,${e.clientY - 1}px)`; }, true);
  addEventListener('mousedown', e => {
    const r = document.createElement('div');
    r.className = 'rip';
    r.style.left = e.clientX + 'px';
    r.style.top = e.clientY + 'px';
    document.body.append(r);
    setTimeout(() => r.remove(), 500);
  }, true);
};

(async () => {
  const browser = await chromium.launch().catch(() => chromium.launch({ channel: 'msedge' }));
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const sleep = ms => page.waitForTimeout(ms);
  const tilesReady = async () => {
    await page.waitForFunction(() => !aerial.isLoading(), null, { timeout: 30000 });
    await sleep(600);
  };

  await page.goto(URL, { waitUntil: 'networkidle' });
  await page.waitForFunction(() => document.getElementById('count').textContent === '851');
  await tilesReady();
  // One level closer than the page's own fit, so the pilot roofs fill the frame.
  const home = await page.evaluate(() => ({ c: map.getCenter(), z: map.getZoom() + 1 }));
  await page.evaluate(v => {
    map.setView(v.c, v.z, { animate: false });
    // Recording only: the same imagery at overview level underneath, so zooming never shows grey gaps.
    L.tileLayer(aerial._url, { minNativeZoom: v.z - 1, maxNativeZoom: v.z - 1, maxZoom: 21, keepBuffer: 8, zIndex: 0 }).addTo(map);
  }, home);
  await tilesReady();

  // A large, compact roof near the middle of the pilot; its centroid must hit the polygon.
  const target = await page.evaluate(() => {
    let best;
    map.eachLayer(l => {
      const p = l.feature && l.feature.properties;
      if (!p || p.kwp < 150 || p.kwp > 600) return;
      const c = l.getBounds().getCenter();
      if (!l._containsPoint(map.latLngToLayerPoint(c))) return;
      const d = map.distance(c, map.getCenter());
      if (!best || d < best.d) best = { d, lat: c.lat, lng: c.lng };
    });
    return best;
  });
  const near = await page.evaluate(t => {
    // view centre that leaves the roof right of the panel and low enough for its popup
    const c = map.unproject(map.project([t.lat, t.lng], 18).subtract([90, 60]), 18);
    return { c: { lat: c.lat, lng: c.lng }, z: 18 };
  }, target);

  // Warm the tile cache along the flight so no blank tiles show up while recording.
  for (const z of [near.z, 17.5, 17, home.z]) {
    await page.evaluate(([c, zoom]) => { map.setView(c, zoom, { animate: false }); }, [z > 17 ? near.c : home.c, z]);
    await tilesReady();
  }
  await page.evaluate(() => {
    aerial.options.keepBuffer = 6;
    map._fadeAnimated = false;
    // draw roofs well beyond the view, so they are already there when zooming out
    map.eachLayer(l => { if (l.feature) l._renderer.options.padding = 1.5; });
  });
  await page.evaluate(v => { map.setView(v.c, v.z, { animate: false }); }, home);
  await tilesReady();

  await page.evaluate(CURSOR);
  let at = { x: 900, y: 520 };
  await page.mouse.move(at.x, at.y);
  const move = async (x, y, ms = 600) => {
    const from = at, start = Date.now();
    for (let t = 0; t < 1;) {
      t = Math.min(1, (Date.now() - start) / ms);
      const e = t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2;
      await page.mouse.move(from.x + (x - from.x) * e, from.y + (y - from.y) * e);
      await sleep(16);
    }
    at = { x, y };
  };
  const click = async () => { await page.mouse.down(); await sleep(90); await page.mouse.up(); };
  const moveTo = async (selector, ms) => {
    const b = await page.locator(selector).boundingBox();
    await move(b.x + Math.min(b.width / 2, 60), b.y + b.height / 2, ms);
  };
  const flights = [];
  const fly = async v => {
    const from = Date.now() / 1000;
    await page.evaluate(v => new Promise(done => {
      map.once('moveend', () => done());
      map.flyTo(v.c, v.z, { duration: 1.2 });
    }), v);
    flights.push([from, Date.now() / 1000]);
  };

  const cdp = await page.context().newCDPSession(page);
  const frames = [];
  cdp.on('Page.screencastFrame', f => {
    const file = path.join(TMP, `f${String(frames.length).padStart(5, '0')}.jpg`);
    fs.writeFileSync(file, Buffer.from(f.data, 'base64'));
    frames.push({ file, t: f.metadata.timestamp });
    cdp.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {});
  });
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 95, maxWidth: 1280, maxHeight: 720 });
  const t0 = Date.now() / 1000;
  const marks = {};
  const mark = name => { marks[name] = Date.now() / 1000; };

  await sleep(900); mark('start'); await sleep(600);                    // 1. overview
  await fly(near); await sleep(700);                                    // 2. zoom in
  const pt = await page.evaluate(t => map.latLngToContainerPoint([t.lat, t.lng]), target);
  await move(pt.x, pt.y, 700); await click();                           // 3. roof popup
  await sleep(1200); mark('popup'); await sleep(900);
  await moveTo('.leaflet-popup-close-button', 450); await click(); await sleep(300);
  await moveTo('#panel summary >> nth=0', 700); await click();           // 4. accuracy note
  await sleep(1400); mark('accuracy'); await sleep(1000);
  await click(); await sleep(300);
  await move(900, 520, 500);                                            // 5. back to the first frame
  await fly(home); await sleep(900);
  const t1 = Date.now() / 1000;

  await cdp.send('Page.stopScreencast');
  await browser.close();
  if (errors.length) throw new Error('page errors: ' + errors.join('; '));
  if (frames.length < 100) throw new Error('too few frames: ' + frames.length);

  // Frames arrive only when the page changes, so each is held until the next one.
  const list = frames.map((f, i) => {
    const end = i + 1 < frames.length ? frames[i + 1].t : t1;
    return `file '${f.file.replace(/\\/g, '/')}'\nduration ${Math.max(0.001, end - Math.max(f.t, t0)).toFixed(4)}`;
  }).join('\n');
  const concat = path.join(TMP, 'frames.txt');
  // the concat demuxer ignores the last duration unless the file is listed again
  fs.writeFileSync(concat, `${list}\nfile '${frames.at(-1).file.replace(/\\/g, '/')}'`);

  const ff = args => execFileSync(FFMPEG, ['-y', '-loglevel', 'error', ...args]);
  const mp4 = path.join(OUT, 'demo.mp4');
  const gif = path.join(OUT, 'demo.gif');
  ff(['-f', 'concat', '-safe', '0', '-i', concat, '-vf', 'fps=30,scale=1280:720:out_range=tv,format=yuv420p',
      '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-movflags', '+faststart',
      '-t', (t1 - t0).toFixed(2), mp4]);
  // GIF frames come from the screencast, not the MP4, so still moments stay pixel-identical.
  const picks = [];
  for (let t = t0, i = 0; t < t1;) {
    const step = 1 / (flights.some(([a, b]) => t >= a && t < b) ? GIF_ZOOM_FPS : GIF_FPS);
    while (i + 1 < frames.length && frames[i + 1].t <= t) i++;
    picks.push(`file '${frames[i].file.replace(/\\/g, '/')}'\nduration ${step.toFixed(4)}`);
    t += step;
  }
  const gifList = path.join(TMP, 'gif.txt');
  fs.writeFileSync(gifList, picks.join('\n'));
  ff(['-f', 'concat', '-safe', '0', '-i', gifList, '-fps_mode', 'vfr', '-filter_complex',
      `scale=${GIF_W}:-1:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];` +
      '[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle', '-loop', '0', gif]);
  for (const [name, t] of Object.entries(marks)) {
    ff(['-ss', (t - t0).toFixed(2), '-i', mp4, '-frames:v', '1', path.join(TMP, `still-${name}.png`)]);
  }
  const mb = f => (fs.statSync(f).size / 1e6).toFixed(2) + ' MB';
  console.log(`frames ${frames.length}, duration ${(t1 - t0).toFixed(1)} s`);
  console.log(`mp4 ${mb(mp4)}\ngif ${mb(gif)} (${GIF_W}px, ${GIF_FPS} fps, ${GIF_ZOOM_FPS} fps while zooming)\nwork dir ${TMP}`);
})();
