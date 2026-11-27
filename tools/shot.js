// 无依赖 CDP 截图工具：启动 Edge 无头实例，用调试协议导航 + 截图
// node tools/shot.js <url> <out.png> [waitMs] [evalJS]
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");

const CANDIDATES = [
  process.env.SHOT_BROWSER,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
].filter(Boolean);
const fsx = require("fs");
const EDGE = CANDIDATES.find((p) => { try { return fsx.existsSync(p); } catch (e) { return false; } }) || CANDIDATES[0];
const url = process.argv[2];
const out = process.argv[3];
const waitMs = parseInt(process.argv[4] || "6000", 10);
const evalJS = process.argv[5] || "";
const W = parseInt(process.env.SHOT_W || "1600", 10);
const H = parseInt(process.env.SHOT_H || "950", 10);
const PORT = 9333;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function getJSON(path) {
  return new Promise((res, rej) => {
    const req = http.get({ host: "127.0.0.1", port: PORT, path }, (r) => {
      let d = "";
      r.on("data", (c) => (d += c));
      r.on("end", () => { try { res(JSON.parse(d)); } catch (e) { rej(e); } });
    });
    req.on("error", rej);
  });
}

(async () => {
  const proc = spawn(EDGE, [
    "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
    "--disable-features=msEdgeCopilot,EdgeCopilot,msEdgeAIChat,EdgeAIChat,msSidebar",
    "--disable-sync", "--no-service-autorun",
    "--remote-debugging-port=" + PORT, "--user-data-dir=C:\\Temp\\edge-cdp",
    "--window-size=" + W + "," + H, "--force-device-scale-factor=1",
    "--hide-scrollbars", url,
  ], { stdio: "ignore" });

  let targets = null;
  for (let i = 0; i < 40; i++) {
    await sleep(300);
    try {
      const list = await getJSON("/json/list");
      const page = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      if (page) { targets = page; break; }
    } catch (_) { }
  }
  if (!targets) { console.error("无法连接到浏览器调试端口"); proc.kill(); process.exit(1); }

  const ws = new WebSocket(targets.webSocketDebuggerUrl);
  let id = 0;
  const pending = new Map();
  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
  });
  const send = (method, params = {}) => new Promise((res) => {
    const mid = ++id;
    pending.set(mid, res);
    ws.send(JSON.stringify({ id: mid, method, params }));
  });

  await new Promise((r) => ws.addEventListener("open", r));
  await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  await send("Runtime.enable");
  await send("Page.navigate", { url });
  await sleep(waitMs);

  if (evalJS) {
    const r = await send("Runtime.evaluate", { expression: evalJS, awaitPromise: true, returnByValue: true });
    console.log("eval:", String(JSON.stringify(r.result && r.result.result ? r.result.result.value : r)).slice(0, 400));
    await sleep(parseInt(process.env.AFTER_EVAL||"2600",10));
  }

  if (process.env.EVAL2) {
    const r2 = await send("Runtime.evaluate", { expression: process.env.EVAL2, returnByValue: true, awaitPromise: true });
    console.log("eval2:", String(JSON.stringify(r2.result && r2.result.result && r2.result.result.value)).slice(0, 600));
  }

  const info = await send("Runtime.evaluate", {
    expression: "JSON.stringify({title:document.title, loadingOff:(document.getElementById('loading')||{}).className, nodes:(window.S&&S.nodes&&S.nodes.length)||0, rootKids:(window.S&&S.root&&S.root.children.length)||0, canvasW:(document.getElementById('tree')||{}).width})",
    returnByValue: true,
  });
  console.log("state:", info.result && info.result.result && info.result.result.value);

  const shot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  if (shot.result && shot.result.data) {
    fs.writeFileSync(out, Buffer.from(shot.result.data, "base64"));
    console.log("saved:", out);
  } else {
    console.error("截图失败", JSON.stringify(shot).slice(0, 300));
  }
  ws.close();
  proc.kill();
  process.exit(0);
})();
