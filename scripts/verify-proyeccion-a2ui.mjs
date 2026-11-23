/** Round trip between the real Lab and the independently maintained Three.js renderer. */
import assert from "node:assert/strict";
import {mkdtemp, rm, writeFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {tmpdir} from "node:os";
import {join, resolve} from "node:path";
import {pathToFileURL} from "node:url";

const lab = new URL(process.argv[2] ?? "http://127.0.0.1:18889");
assert.equal(lab.protocol, "http:");
assert.equal(lab.hostname, "127.0.0.1");
assert.equal(lab.pathname, "/");
const check = await fetch(new URL("/api/state", lab), {signal: AbortSignal.timeout(3000)});
assert.equal(check.ok, true, "Run a disposable Lab preview first");
const baseline = await check.json();
assert.ok(baseline.session && !baseline.source && !baseline.shaper, "Use a preview without a device runtime");

const packageRoot = resolve(process.env.PROYECCION_DIR ?? "../proyeccion");
const local = createRequire(join(packageRoot, "package.json"));
const {chromium} = local("playwright-core");
const {createServer} = await import(pathToFileURL(local.resolve("vite")).href);
const temp = await mkdtemp(join(tmpdir(), "weaver-proyeccion-"));
let server, browser;
try {
  await writeFile(join(temp, "index.html"), `
    <!doctype html><meta charset="utf-8"><title>Lab renderer qualification</title>
    <style>
      #view {position:fixed; inset:0}
      .proyeccion-surface {width:480px; max-height:700px; overflow:auto; background:#fff; padding:12px}
    </style>
    <main id="view"></main><script type="module" src="/mount.js"></script>
  `);
  await writeFile(join(temp, "mount.js"), `
    import {Group, PerspectiveCamera} from "/@fs/${join(packageRoot, "node_modules/three/build/three.module.js")}";
    import {createProyeccion} from "/@fs/${join(packageRoot, "src/index.js")}";

    const viewport = document.querySelector("#view");
    const parent = new Group();
    const camera = new PerspectiveCamera(45, innerWidth / innerHeight, .01, 50);
    camera.position.set(0, 0, 5);
    window.actions = [];
    window.errors = [];
    const view = createProyeccion({
      parent, viewport,
      onTransportError: error => window.errors.push(String(error)),
      async send(envelope) {
        if (!envelope.action) throw Error(JSON.stringify(envelope));
        const response = await fetch("/api/a2ui/weaver/actions", {
          method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(envelope)
        });
        window.actions.push({name:envelope.action.name,status:response.status});
      }
    });
    view.render(camera);
    const socket = new WebSocket(new URL("/api/a2ui/weaver/live", location.href.replace(/^http/, "ws")));
    socket.onmessage = event => {
      for (const envelope of JSON.parse(event.data)) view.receive(envelope);
      view.render(camera);
    };
    window.addEventListener("pagehide", () => { socket.close(); view.dispose(); }, {once:true});
  `);
  server = await createServer({
    configFile: false, root: temp, cacheDir: join(temp, "cache"),
    server: {host: "127.0.0.1", port: 0, fs: {allow: [temp, packageRoot]},
      proxy: {"/api/a2ui/weaver": {target: lab.origin, changeOrigin: true, ws: true,
        configure(proxy) {
          const localOrigin = (outbound, inbound) => {
            if (inbound.headers.origin === "http://127.0.0.1:" + server.httpServer.address().port) {
              outbound.setHeader("origin", lab.origin);
            }
          };
          proxy.on("proxyReq", localOrigin);
          proxy.on("proxyReqWs", localOrigin);
        },
      }}},
  });
  await server.listen();
  browser = await chromium.launch({executablePath: process.env.PROYECCION_CHROMIUM ?? "/usr/bin/chromium"});
  const scene = await browser.newPage({viewport: {width: 1050, height: 850}});
  const web = await browser.newPage({viewport: {width: 1050, height: 850}});
  for (const page of [scene, web]) page.setDefaultTimeout(8000);
  await scene.goto("http://127.0.0.1:" + server.httpServer.address().port);
  await web.goto(new URL("/?mode=a2ui", lab).href);
  const sceneGain = scene.getByRole("slider", {name: "Volumen maestro"});
  const webGain = web.getByRole("slider", {name: "Volumen maestro"});
  const read = async () => (await fetch(new URL("/api/lab/controls", lab))).json();
  async function expectValue(locator, value) {
    const until = Date.now() + 5000;
    while (Date.now() < until) {
      if (Math.abs(Number(await locator.inputValue()) - value) < 1e-7) return;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.fail("Control showed " + await locator.inputValue() + " instead of " + value);
  }
  await expectValue(sceneGain, baseline.preset.master);
  await expectValue(webGain, baseline.preset.master);

  const state = await read();
  const selected = state.master === .61 ? .64 : .61;
  const decreased = Math.round(selected * 100 - 1) / 100;
  const direct = await fetch(new URL("/api/lab/controls", lab), {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({action: "setMaster", session_id: state.session_id, revision: state.revision, master: selected}),
  });
  assert.equal(direct.status, 200);
  await expectValue(sceneGain, selected);
  await expectValue(webGain, selected);
  assert.deepEqual(await scene.evaluate(() => window.actions), []);

  await sceneGain.focus();
  await scene.keyboard.press("ArrowLeft");
  const receipt = scene.waitForResponse(response => response.url().endsWith("/weaver/actions"));
  await scene.getByRole("button", {name: "Aplicar volumen"}).click();
  assert.equal((await receipt).status(), 200);
  await expectValue(webGain, decreased);
  assert.equal((await read()).master, decreased);

  await webGain.focus();
  await web.keyboard.press("ArrowRight");
  await web.getByRole("button", {name: "Aplicar volumen"}).click();
  await expectValue(sceneGain, selected);
  assert.equal((await read()).master, selected);
  assert.deepEqual(await scene.evaluate(() => window.actions), [{name: "setMaster", status: 200}]);
  assert.deepEqual(await scene.evaluate(() => window.errors), []);
  console.log({directToWebAndThree: selected, threeToWeb: decreased, webToThree: selected});
} finally {
  await browser?.close();
  await server?.close();
  await rm(temp, {recursive: true, force: true});
}
