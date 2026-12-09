/* 净盘工坊 — 矩形树图前端
 * 布局在世界坐标下惰性计算（只算看得见的层级），几何全部换算到屏幕坐标再绘制，
 * 这样放大到几千倍也不会出现精度漂移和文字模糊。
 */

const $ = (s) => document.querySelector(s);
console.log("%c净盘工坊 v1.3%c 联网自愈 + 稳健删除", "background:#2c6e4f;color:#fff;padding:2px 6px;border-radius:3px", "color:#888");
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
let FF = 'system-ui, sans-serif';
let SEP = "\\";      // 路径分隔符，由扫描结果决定
let DEMO = false;     // 演示数据：禁止删除

const RISK_RGB = [
  [78, 158, 106],   // 0 可删     绿，要跳出来
  [210, 161, 74],   // 1 慎重     琥珀
  [150, 158, 168],  // 2 别动     冷蓝灰，成块后退
  [216, 209, 194],  // 3 待判断   暖米灰，最安静
];
const RISK_KEY = ["safe", "caution", "locked", "unknown"];
const RISK_TXT = ["可删", "慎重", "别动", "待判断"];
const FLASH_MS = 750;   // 删除后高亮时长

const S = {
  ctx: null, W: 0, H: 0, dpr: 1,
  drives: [], key: null, label: "", raw: null,
  advice: new Map(), adviceMeta: "",
  nodes: [], root: null,
  cam: { x: 0, y: 0, z: 1 },
  focus: null, selected: null, hover: null,
  marked: new Set(),
  filter: "all",
  pending: false, frames: 0,
  anim: null,
};

/* ------------------------------------------------------------------ 格式化 */
function fmt(b) {
  if (b === null || b === undefined) return "—";
  if (b < 1024) return b + " B";
  const u = ["KB", "MB", "GB", "TB"];
  let i = -1, v = b;
  do { v /= 1024; i++; } while (v >= 1024 && i < u.length - 1);
  return (v >= 100 ? v.toFixed(0) : v.toFixed(1)) + " " + u[i];
}
function fmtDate(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function pct(a, b) { return b > 0 ? (a / b * 100).toFixed(1) + "%" : "0%"; }

/* ------------------------------------------------------------------ 建树 */
function buildTree(raw) {
  const n = raw.names.length;
  const nodes = new Array(n);
  for (let i = 0; i < n; i++) {
    nodes[i] = {
      i,
      name: raw.names[i],
      p: raw.parent[i],
      size: raw.size[i] || 0,
      mtime: raw.mtime[i],
      dir: !!raw.isdir[i],
      risk: raw.risk[i],
      count: raw.count[i] || 0,
      children: [],
      rect: null,
      laid: false,
      agg: raw.names[i].charCodeAt(0) === 65288, // 全角左括号：聚合节点
    };
  }
  let root = null;
  for (let i = 0; i < n; i++) {
    const nd = nodes[i];
    if (nd.p < 0) { root = nd; continue; }
    const p = nodes[nd.p];
    if (p) p.children.push(nd);
  }
  // 父索引一定小于子索引（深度优先），所以按序回填路径
  for (let i = 0; i < n; i++) {
    const nd = nodes[i];
    if (nd.p < 0) { nd.path = raw.root || raw.label || "/"; continue; }
    const base = nodes[nd.p] ? nodes[nd.p].path : "";
    nd.path = /[\\/]$/.test(base) ? base + nd.name : base + SEP + nd.name;
  }
  // 子项按体积排序，并把过长的尾巴并成一个聚合节点（只为显示，不影响体积）
  for (const nd of nodes) {
    if (!nd.children.length) continue;
    nd.children.sort((a, b) => b.size - a.size);
    if (nd.children.length > 500) {
      const tail = nd.children.slice(500);
      const sum = tail.reduce((s, c) => s + c.size, 0);
      const cnt = tail.reduce((s, c) => s + (c.count || 0), 0);
      nd.children = nd.children.slice(0, 500);
      nd.children.push({
        i: -1, name: `（其余 ${tail.length} 项）`, p: nd.i, size: sum,
        mtime: 0, dir: false, risk: nd.risk, count: cnt, children: [],
        rect: null, laid: false, agg: true, synth: true,
        path: nd.path + SEP + "…",
      });
    }
  }
  return { nodes, root };
}

// 上一次删除成功的路径，重载后不该再出现在图上
async function hideDeleted(nodes, root) {
  let paths = [];
  try {
    const r = await fetch("/api/tombstones");
    if (r.ok) paths = (await r.json()).paths || [];
  } catch (_) { return; }
  if (!paths.length) return;
  const set = new Set(paths.map((p) => p.toLowerCase()));
  const dead = [];
  for (const nd of nodes) {
    if (nd.p >= 0 && set.has(nd.path.toLowerCase())) dead.push(nd);
  }
  for (const nd of dead) {
    const par = nodes[nd.p];
    if (par) par.children = par.children.filter((c) => c !== nd);
  }
  if (dead.length) recomputeSizes(root);
}

function recomputeSizes(root) {
  const stack = [root], order = [];
  while (stack.length) {
    const n = stack.pop();
    order.push(n);
    for (const c of n.children) stack.push(c);
  }
  for (let i = order.length - 1; i >= 0; i--) {
    const n = order[i];
    if (n.children.length) n.size = n.children.reduce((s, c) => s + c.size, 0);
  }
}

/* ------------------------------------------------------------------ 布局 */
function worstRatio(areas, nextArea, totalArea, side) {
  let worst = 0;
  const s2 = side * side, t2 = totalArea * totalArea;
  for (let k = 0; k < areas.length; k++) {
    const a = areas[k];
    const r = Math.max((s2 * a) / t2, t2 / (s2 * a));
    if (r > worst) worst = r;
  }
  const a = nextArea;
  const r = Math.max((s2 * a) / t2, t2 / (s2 * a));
  return r > worst ? r : worst;
}

function squarify(list, x, y, w, h) {
  const items = [];
  let total = 0;
  for (const c of list) if (c.size > 0) { items.push(c); total += c.size; }
  if (!items.length || total <= 0 || w <= 0 || h <= 0) return;
  items.sort((a, b) => b.size - a.size);
  const scale = (w * h) / total;
  const areas = items.map((c) => c.size * scale);

  let cx = x, cy = y, cw = w, ch = h, i = 0;
  while (i < areas.length) {
    const side = Math.min(cw, ch);
    if (side <= 0.0001) break;
    let rowA = [], rowSum = 0, best = Infinity, j = i;
    while (j < areas.length) {
      const r = worstRatio(rowA, areas[j], rowSum + areas[j], side);
      if (rowA.length === 0 || r <= best) { rowA.push(areas[j]); rowSum += areas[j]; best = r; j++; }
      else break;
    }
    const thick = rowSum / side;
    if (cw >= ch) {
      let yy = cy;
      for (let k = 0; k < rowA.length; k++) {
        const ih = rowA[k] / thick;
        items[i + k].rect = { x: cx, y: yy, w: thick, h: ih };
        yy += ih;
      }
      cx += thick; cw -= thick;
    } else {
      let xx = cx;
      for (let k = 0; k < rowA.length; k++) {
        const iw = rowA[k] / thick;
        items[i + k].rect = { x: xx, y: cy, w: iw, h: thick };
        xx += iw;
      }
      cy += thick; ch -= thick;
    }
    i = j;
  }
}

function ensureLayout(nd) {
  if (nd.laid || !nd.children.length || !nd.rect) return;
  nd.laid = true;
  const r = nd.rect;
  const pad = clamp(Math.min(r.w, r.h) * 0.012, 0.4, 2.2);
  squarify(nd.children, r.x + pad, r.y + pad, Math.max(0.01, r.w - pad * 2), Math.max(0.01, r.h - pad * 2));
}

function relayoutAll() {
  for (const nd of S.nodes) { nd.laid = false; nd.rect = null; }
  S.root.rect = { x: 0, y: 0, w: S.W, h: S.H };
  S.root.laid = false;
  ensureLayout(S.root);
}

function renderLegend() {
  const box = $("#legend");
  if (!box) return;
  box.innerHTML = RISK_TXT.map((t, i) =>
    `<span><i style="background:rgb(${RISK_RGB[i].join(",")})"></i>${t}</span>`).join("");
}

/* ------------------------------------------------------------------ 绘制 */
function shade(rgb, depth) {
  const k = Math.max(0, 0.05 - depth * 0.016);
  if (k <= 0) return rgb;
  return [
    Math.round(rgb[0] + (255 - rgb[0]) * k),
    Math.round(rgb[1] + (255 - rgb[1]) * k),
    Math.round(rgb[2] + (255 - rgb[2]) * k),
  ];
}
function lum(c) { return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255; }

function drawNode(nd, depth) {
  const r = nd.rect;
  if (!r) return false;
  const ctx = S.ctx, cam = S.cam;
  const sx = r.x * cam.z + cam.x;
  const sy = r.y * cam.z + cam.y;
  const sw = r.w * cam.z;
  const sh = r.h * cam.z;
  if (sx > S.W || sy > S.H || sx + sw < 0 || sy + sh < 0) return false;
  if (sw < 0.6 || sh < 0.6) return false;

  const rk = riskOf(nd);
  const dimmed = S.filter !== "all" && RISK_KEY[rk] !== S.filter;
  const marked = nd.i >= 0 && S.marked.has(nd.i);
  const selected = S.selected === nd;
  const hovered = S.hover === nd;

  if (depth > 0) {
    const base = shade(RISK_RGB[rk] || RISK_RGB[3], depth);
    const vis = clamp((Math.min(sw, sh) - 3) / 44, 0.2, 1);
    const a = dimmed ? 0.1 : marked ? 1 : vis;
    ctx.globalAlpha = a;
    ctx.fillStyle = marked ? "rgb(203,118,101)" : `rgb(${base.join(",")})`;
    ctx.fillRect(sx, sy, sw + 0.4, sh + 0.4);
    if (sw > 3 && sh > 3) {
      ctx.globalAlpha = dimmed ? 0.06 : Math.min(1, vis * 1.5) * 0.85;
      ctx.strokeStyle = "rgba(38,36,30,0.28)";
      ctx.lineWidth = 1;
      ctx.strokeRect(sx + 0.5, sy + 0.5, Math.max(0, sw - 1), Math.max(0, sh - 1));
    }
    ctx.globalAlpha = 1;
  }

  let childLabeled = false;
  if (nd.children.length && sw > 2.5 && sh > 2.5) {
    ensureLayout(nd);
    for (let k = 0; k < nd.children.length; k++) {
      if (drawNode(nd.children[k], depth + 1)) childLabeled = true;
    }
  }

  const hasRoom = sw > 54 && sh > 16 && !dimmed;
  if (!childLabeled && hasRoom && depth >= 0) {
    drawLabel(nd, sx, sy, sw, sh, depth);
    childLabeled = true;
  } else if (childLabeled && sw > 230 && sh > 120) {
    drawPill(nd, sx, sy);
  }

  if (!dimmed) {
    if (selected || hovered) {
      ctx.strokeStyle = selected ? "#1b1b18" : "rgba(255,255,255,0.95)";
      ctx.lineWidth = selected ? 2.5 : 2;
      ctx.strokeRect(sx + 1.25, sy + 1.25, Math.max(0, sw - 2.5), Math.max(0, sh - 2.5));
    }
    if (marked && (sw > 12 && sh > 8)) {
      ctx.strokeStyle = "#7e2a1d";
      ctx.lineWidth = 2;
      ctx.setLineDash([4, 3]);
      ctx.strokeRect(sx + 1.5, sy + 1.5, Math.max(0, sw - 3), Math.max(0, sh - 3));
      ctx.setLineDash([]);
    }
  }
  return childLabeled;
}

function fitText(ctx, text, maxW) {
  if (ctx.measureText(text).width <= maxW) return text;
  let lo = 0, hi = text.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(text.slice(0, mid) + "…").width <= maxW) lo = mid; else hi = mid - 1;
  }
  return lo > 0 ? text.slice(0, lo) + "…" : "";
}

function drawLabel(nd, sx, sy, sw, sh, depth) {
  const ctx = S.ctx;
  const base = shade(RISK_RGB[riskOf(nd)] || RISK_RGB[3], depth);
  const dark = lum(base) > 0.62;
  ctx.fillStyle = dark ? "rgba(20,20,17,0.86)" : "rgba(255,255,255,0.94)";
  ctx.textBaseline = "top";
  ctx.font = "500 11.5px " + FF;
  const pad = 4;
  const avail = sw - pad * 2;
  if (avail < 30) return;
  const name = fitText(ctx, nd.name, avail);
  if (!name || name.length < 2) return;
  ctx.fillText(name, sx + pad, sy + pad - 0.5);
  if (sh > 34 && avail > 58) {
    ctx.font = "400 10.5px " + FF;
    ctx.globalAlpha = dark ? 0.62 : 0.78;
    ctx.fillText(fmt(nd.size), sx + pad, sy + pad + 13.5);
    ctx.globalAlpha = 1;
  }
}

function drawPill(nd, sx, sy) {
  const ctx = S.ctx;
  ctx.font = "500 11px " + FF;
  const label = nd.name;
  const tw = ctx.measureText(label).width;
  const w = Math.min(tw + 16, 200);
  const h = 19;
  const x = sx + 4, y = sy + 4;
  ctx.fillStyle = "rgba(255,255,255,0.9)";
  roundRect(ctx, x, y, w, h, 5);
  ctx.fill();
  ctx.strokeStyle = "rgba(23,23,19,0.1)";
  ctx.lineWidth = 1;
  roundRect(ctx, x, y, w, h, 5);
  ctx.stroke();
  ctx.fillStyle = "rgba(27,27,24,0.9)";
  ctx.textBaseline = "middle";
  ctx.fillText(fitText(ctx, label, w - 12), x + 7, y + h / 2 + 0.5);
  ctx.textBaseline = "top";
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

// 删除后让重排过的区域亮一下，肉眼能看出"这块刚空出来、邻居补上了"
function drawFlash() {
  if (!S.flashNodes || !S.flashNodes.length) return;
  const left = S.flashUntil - performance.now();
  if (left <= 0) { S.flashNodes = null; return; }
  const a = clamp(left / FLASH_MS, 0, 1) * 0.85;
  const ctx = S.ctx, cam = S.cam;
  ctx.save();
  ctx.strokeStyle = `rgba(78,158,106,${a})`;
  ctx.lineWidth = 2;
  for (const nd of S.flashNodes) {
    const r = nd && nd.rect;
    if (!r) continue;
    const x = r.x * cam.z + cam.x, y = r.y * cam.z + cam.y;
    const w = r.w * cam.z, h = r.h * cam.z;
    if (w < 3 || h < 3 || x > S.W || y > S.H || x + w < 0 || y + h < 0) continue;
    ctx.strokeRect(x + 1, y + 1, Math.max(0, w - 2), Math.max(0, h - 2));
  }
  ctx.restore();
}

function flashRegions(nodes) {
  const keep = nodes.filter(Boolean).slice(0, 12);
  if (!keep.length) return;
  S.flashNodes = keep;
  S.flashUntil = performance.now() + FLASH_MS;
  const tick = () => {
    if (!S.flashNodes) return;
    if (performance.now() >= S.flashUntil) { S.flashNodes = null; schedule(); return; }
    schedule();
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

function render() {
  S.frames = 0;
  if (!S.root) return;
  const ctx = S.ctx;
  ctx.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
  ctx.clearRect(0, 0, S.W, S.H);
  ctx.fillStyle = "#fbfbf8";
  ctx.fillRect(0, 0, S.W, S.H);
  drawNode(S.root, 0);
  drawAncestors();
  drawFlash();
  $("#zoombadge").textContent = Math.round(S.cam.z * 100) + "%";
}

function drawAncestors() {
  let nd = S.selected;
  if (!nd || nd === S.root) return;
  const ctx = S.ctx, cam = S.cam;
  ctx.strokeStyle = "rgba(27,27,24,0.34)";
  ctx.lineWidth = 1;
  ctx.setLineDash([3, 3]);
  let guard = 0;
  while (nd && guard++ < 40) {
    const r = nd.rect;
    if (r) {
      const sx = r.x * cam.z + cam.x, sy = r.y * cam.z + cam.y;
      ctx.strokeRect(sx + 0.5, sy + 0.5, Math.max(0, r.w * cam.z - 1), Math.max(0, r.h * cam.z - 1));
    }
    nd = nd.p >= 0 ? S.nodes[nd.p] : null;
  }
  ctx.setLineDash([]);
}

function schedule() {
  if (S.pending) return;
  S.pending = true;
  requestAnimationFrame(() => { S.pending = false; render(); });
}

/* ------------------------------------------------------------------ 命中 */
function hit(nd, wx, wy) {
  if (!nd.children.length) return nd;
  ensureLayout(nd);
  for (const c of nd.children) {
    const r = c.rect;
    if (r && wx >= r.x && wx <= r.x + r.w && wy >= r.y && wy <= r.y + r.h) return hit(c, wx, wy);
  }
  return nd;
}

function hitAt(px, py) {
  const wx = (px - S.cam.x) / S.cam.z;
  const wy = (py - S.cam.y) / S.cam.z;
  return S.root ? hit(S.root, wx, wy) : null;
}

/* ------------------------------------------------------------------ 相机 */
function zoomToFit(nd, animate = true) {
  if (!nd || !nd.rect) return;
  if (nd === S.root) {
    if (animate) tween({ x: 0, y: 0, z: 1 }, 300);
    else { S.cam = { x: 0, y: 0, z: 1 }; schedule(); }
    return;
  }
  const r = nd.rect;
  const z = clamp(Math.min(S.W / Math.max(r.w, 1), S.H / Math.max(r.h, 1)) * 0.94, 0.3, 6000);
  const target = {
    x: (S.W - r.w * z) / 2 - r.x * z,
    y: (S.H - r.h * z) / 2 - r.y * z,
    z,
  };
  if (animate) tween(target, 300);
  else { Object.assign(S.cam, target); schedule(); syncFocus(); }
}

function tween(target, dur) {
  const from = { ...S.cam };
  const t0 = performance.now();
  if (S.anim) cancelAnimationFrame(S.anim);
  const step = (t) => {
    const k = clamp((t - t0) / dur, 0, 1);
    const e = 1 - Math.pow(1 - k, 3);
    S.cam.x = from.x + (target.x - from.x) * e;
    S.cam.y = from.y + (target.y - from.y) * e;
    S.cam.z = from.z + (target.z - from.z) * e;
    render();
    if (k < 1) S.anim = requestAnimationFrame(step);
    else { S.anim = null; syncFocus(); }
  };
  S.anim = requestAnimationFrame(step);
}

function computeFocus() {
  let nd = S.root;
  const vw = S.W / S.cam.z, vh = S.H / S.cam.z;
  const cx = -S.cam.x / S.cam.z + vw / 2;
  const cy = -S.cam.y / S.cam.z + vh / 2;
  for (let guard = 0; guard < 30; guard++) {
    if (!nd.children.length) break;
    ensureLayout(nd);
    let next = null;
    for (const c of nd.children) {
      const r = c.rect;
      if (r && cx >= r.x && cx <= r.x + r.w && cy >= r.y && cy <= r.y + r.h) { next = c; break; }
    }
    if (!next || !next.rect) break;
    if (next.rect.w * S.cam.z < S.W * 0.62 || next.rect.h * S.cam.z < S.H * 0.62) break;
    nd = next;
  }
  return nd;
}

let focusTimer = null;
function syncFocus() {
  clearTimeout(focusTimer);
  focusTimer = setTimeout(() => {
    S.focus = computeFocus() || S.root;
    renderCrumbs();
    renderList();
  }, 60);
}

/* ------------------------------------------------------------------ 侧栏 */
function adviceOf(nd) {
  const ai = aiFor(nd);
  if (ai && ai.reason) return { k: ai.verdict || "unknown", t: ai.reason, ai: true };
  if (nd && nd.p < 0) return { k: "unknown", t: "这是整块磁盘的分布。双击任意一块可以钻进去，滚轮能放大到单个文件。右键不用管，勾选都在右下角的开关里。" };
  const p = (nd.path || "").toLowerCase().replace(/\\/g, "/");
  const nm = (nd.name || "").toLowerCase();
  if (nm === "pagefile.sys") return { k: "locked", t: "虚拟内存页面文件。不要直接删，要在「系统属性 → 高级 → 虚拟内存」里调整，或把分页文件挪到别的盘。" };
  if (nm === "hiberfil.sys") return { k: "locked", t: "休眠文件，体积通常等于内存大小。不用休眠的话，管理员命令行跑 powercfg -h off 能立刻腾出这块。" };
  if (nm === "swapfile.sys") return { k: "locked", t: "系统交换文件，跟着虚拟内存设置走，不要手动删。" };
  if (p.includes("node_modules")) return { k: "safe", t: "Node 依赖目录。源码不受影响，需要时 npm install 就能装回来。重复的项目副本尤其值得清。" };
  if (p.includes("site-packages") || p.includes(".venv") || p.includes("/venv/")) return { k: "safe", t: "Python 虚拟环境。删掉后要重建环境并重装依赖，磁盘紧张时是最划算的一块。" };
  if (p.includes("__pycache__")) return { k: "safe", t: "Python 字节码缓存，运行时会自动重建，随时可以清。" };
  if (p.includes("/temp") || p.includes("/tmp")) return { k: "safe", t: "临时文件目录。正在被程序占用的会删不掉，能删掉的基本都是垃圾。" };
  if (p.includes("softwaredistribution/download")) return { k: "safe", t: "Windows 更新下载缓存。装完更新就没用了，删掉安全（更新服务可能会重新占用，删不干净可先停 wuauserv）。" };
  if (p.includes("$recycle.bin")) return { k: "safe", t: "回收站。确认里面没有想找回的东西就能清空。" };
  if (p.includes(".git")) return { k: "caution", t: "Git 版本库。删了会丢掉全部提交历史，只在确定不要这个项目时才动。" };
  if (p.includes("/downloads/")) return { k: "caution", t: "下载目录。装完的安装包、看完的资料通常堆在这里，建议逐个确认。" };
  if (p.includes("/appdata/roaming/") || p.includes("/appdata/local/")) return { k: "caution", t: "应用数据目录。里面常混着缓存和真实配置，删之前先确认这个软件还能正常用。" };
  if (p.includes("/windows/") || p.includes("/program files")) return { k: "locked", t: "系统或程序目录。手动删会破坏系统，要清空间请走「设置 → 存储」或磁盘清理工具。" };
  const ext = (nm.match(/\.[a-z0-9]+$/) || [""])[0];
  if ([".exe", ".msi", ".iso", ".zip", ".rar", ".7z"].includes(ext)) return { k: "caution", t: "安装包或压缩包。多半装完就不用了，占地方又没风险。" };
  if ([".mp4", ".mkv", ".avi", ".mov"].includes(ext)) return { k: "caution", t: "视频文件。体积大，删之前想清楚是否还要看。" };
  if ([".log", ".dmp", ".tmp", ".etl"].includes(ext)) return { k: "safe", t: "日志或转储文件，排障用不上就可以清。" };
  if (nd.agg) return { k: "unknown", t: "这里是一堆小文件的聚合，没有单独删除的意义。要清就进到上一层目录整体处理。" };
  if (RISK_KEY[nd.risk] === "safe") return { k: "safe", t: "按路径规则判断属于缓存/临时类，清理风险低。" };
  if (RISK_KEY[nd.risk] === "locked") return { k: "locked", t: "系统保护范围，不建议手动删除。" };
  return { k: "unknown", t: "规则库没命中这类路径，所以标成「待判断」——不是出错，只是我不认识它。可以自己判断，也可以点右上角「复制摘要」交给 AI 分析，它会给具体理由。" };
}

function renderDetail() {
  const box = $("#detail");
  const nd = S.selected;
  if (!nd) {
    box.innerHTML = '<div class="detail-empty">在左侧矩形图上点一下任意一块，这里会显示它的完整路径、体积和建议。</div>';
    return;
  }
  const adv = adviceOf(nd);
  const ai = aiFor(nd);
  const canMark = !DEMO && nd.i >= 0 && !nd.agg && !nd.synth && adv.k !== "locked";
  const marked = S.marked.has(nd.i);
  const AI_LABEL = { safe: "可删", caution: "慎重", locked: "别动" };
  const aiLabel = ai ? (AI_LABEL[ai.verdict] || "待判断") : "";
  const conf = ai && typeof ai.confidence === "number"
    ? `<span class="conf">置信 ${Math.round(ai.confidence * 100)}%</span>` : "";
  box.innerHTML = `
    <div class="detail-name">${esc(nd.name)}</div>
    <div class="detail-path">${esc(nd.path)}</div>
    <div class="kv"><span>体积</span><span>${fmt(nd.size)} · ${pct(nd.size, nd.p >= 0 ? S.nodes[nd.p].size : S.root.size)}</span></div>
    <div class="kv"><span>类型</span><span>${nd.dir ? "目录" : "文件"}${nd.count ? " · " + nd.count.toLocaleString() + " 个文件" : ""}</span></div>
    <div class="kv"><span>修改时间</span><span>${fmtDate(nd.mtime)}</span></div>
    <div class="kv"><span>建议</span><span class="badge ${adv.k}"><i></i>${RISK_TXT[riskOf(nd)]}</span></div>
    ${ai ? `<div class="ai-block ${ai.verdict || "unknown"}">
      <div class="ai-head"><span class="ai-tag">AI</span>建议：${aiLabel}${conf}</div>
      <div class="ai-reason">${esc(ai.reason)}</div>
    </div>` : `<div class="advice ${adv.k}">${esc(adv.t)}</div>`}
    <div class="switch-row">
      <div>
        <div class="t">标记为可删除</div>
        <div class="s">${DEMO ? "演示数据不支持删除" : canMark ? "勾选后进入删除清单" : "这一项不开放删除"}</div>
      </div>
      <label class="switch">
        <input type="checkbox" id="detSwitch" ${marked ? "checked" : ""} ${canMark ? "" : "disabled"}>
        <span class="track"></span>
      </label>
    </div>`;
  const sw = $("#detSwitch");
  if (sw) sw.addEventListener("change", () => toggleMark(nd, sw.checked));
}

function renderList() {
  const box = $("#list");
  const f = S.focus || S.root;
  if (!f) return;
  ensureLayout(f);
  let kids = (f.children || []).slice();
  if (S.filter !== "all") kids = kids.filter((c) => RISK_KEY[riskOf(c)] === S.filter);
  kids.sort((a, b) => b.size - a.size);
  $("#listCount").textContent = kids.length + " 项";
  const max = kids.length ? kids[0].size : 1;
  box.innerHTML = kids.map((c) => {
    const adv = adviceOf(c);
    const canMark = !DEMO && c.i >= 0 && !c.agg && !c.synth && adv.k !== "locked";
    const on = S.marked.has(c.i);
    return `<div class="row ${on ? "on" : ""}" data-i="${c.i}">
      <div class="cbar" style="background:#${RISK_RGB[riskOf(c)].map(v => v.toString(16).padStart(2, "0")).join("")}"></div>
      <div class="body">
        <div class="nm">${aiFor(c) ? '<span class="ai-dot" title="有 AI 建议"></span>' : ""}${esc(c.name)}</div>
        <div class="sub">${fmt(c.size)} · ${pct(c.size, f.size)}</div>
      </div>
      <div class="tail">
        <label class="switch mini">
          <input type="checkbox" data-mark="${c.i}" ${on ? "checked" : ""} ${canMark ? "" : "disabled"}>
          <span class="track"></span>
        </label>
      </div>
    </div>`;
  }).join("") || '<div class="detail-empty" style="padding:14px 16px">这一层没有符合筛选的项目。</div>';

  box.querySelectorAll("[data-mark]").forEach((el) => {
    el.addEventListener("change", (e) => {
      e.stopPropagation();
      const id = +el.dataset.mark;
      const nd = S.nodes[id];
      if (nd) toggleMark(nd, el.checked);
    });
  });
  box.querySelectorAll(".row").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.closest(".switch")) return;
      const nd = S.nodes[+el.dataset.i];
      if (!nd) return;
      S.selected = nd;
      renderDetail();
      schedule();
    });
    el.addEventListener("dblclick", () => {
      const nd = S.nodes[+el.dataset.i];
      if (nd) { zoomToFit(nd); setTimeout(syncFocus, 340); }
    });
  });
}

function renderCrumbs() {
  const box = $("#crumbs");
  const chain = [];
  let nd = S.focus || S.root;
  while (nd) { chain.unshift(nd); nd = nd.p >= 0 ? S.nodes[nd.p] : null; }
  box.innerHTML = chain.map((c, k) =>
    `<button class="crumb ${k === chain.length - 1 ? "last" : ""}" data-i="${c.i}">${esc(c.name)}</button>`
  ).join('<span class="crumb-sep">›</span>');
  box.querySelectorAll(".crumb").forEach((el, k) => {
    el.addEventListener("click", () => {
      zoomToFit(chain[k]);
      setTimeout(syncFocus, 340);
    });
  });
}

function esc(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

/* ------------------------------------------------------------------ 勾选 */
function toggleMark(nd, on) {
  if (!nd || nd.i < 0) return;
  if (on) S.marked.add(nd.i); else S.marked.delete(nd.i);
  updateFooter();
  renderDetail();
  renderList();
  schedule();
}

function markedNodes() {
  return [...S.marked].map((i) => S.nodes[i]).filter(Boolean);
}

function updateFooter() {
  const list = markedNodes();
  const sum = list.reduce((s, n) => s + n.size, 0);
  $("#selinfo").innerHTML = `已标记 <b>${list.length}</b> 项 · 可释放 <b class="freed">${fmt(sum)}</b>`;
  $("#btnDelete").disabled = DEMO || !ONLINE || list.length === 0;
  if (S.selected) renderDetailRootOnly();
}

function renderDetailRootOnly() {
  const sw = $("#detSwitch");
  if (sw && S.selected) sw.checked = S.marked.has(S.selected.i);
}

/* ------------------------------------------------------------------ 删除 */
function openModal() {
  if (DEMO) { toast("演示数据不支持删除"); return; }
  const list = markedNodes();
  if (!list.length) return;
  const sum = list.reduce((s, n) => s + n.size, 0);
  $("#modalSummary").textContent = `即将永久删除 ${list.length} 项，合计 ${fmt(sum)}。删除后无法从回收站恢复。`;
  $("#modalList").innerHTML = list
    .sort((a, b) => b.size - a.size)
    .map((n) => `<div class="mitem"><span class="p">${esc(n.path)}</span><span class="s">${fmt(n.size)}</span></div>`)
    .join("");
  $("#modalTitle").textContent = "确认永久删除";
  $("#modal").classList.remove("result");
  $("#modalCancel").textContent = "取消";
  $("#modalOk").disabled = false;
  $("#modalOk").textContent = "确认删除";
  S.modalMode = null;
  $("#modal").classList.add("on");
  setTimeout(() => $("#modalCancel").focus(), 60);
}

/* 删除过程：一条一条推进，每删完一个就更新那一行 */
function enterDeletingMode(list) {
  S.modalMode = "deleting";
  // 扫描结果里已经有每个目录包含多少个文件，直接拿来当分母，不用再跑一遍
  const expected = list.reduce((sum, n) => sum + (n.count || 0), 0);
  S.prog = {
    expected: expected,
    items: list.length,
    doneItems: 0,
    files: {},
    startedAt: performance.now(),
  };
  $("#modalProg").classList.add("on");
  $("#modalProgMeta").classList.add("on");
  $("#modalList").innerHTML = list.map((n, i) =>
    `<div class="mitem wait" id="mi-${i}" data-p="${esc(n.path)}">
       <span class="st"></span>
       <span class="p">${esc(n.path)}</span>
       <span class="s">${fmt(n.size)}</span>
     </div>`).join("");
  updateProgress();
  if (list.length) markRow("run", 0);
}

function progDeletedFiles() {
  const f = S.prog ? S.prog.files : {};
  let n = 0;
  for (const k in f) n += f[k];
  return n;
}

function updateProgress() {
  const p = S.prog;
  if (!p) return;
  const deleted = progDeletedFiles();
  const bar = $("#modalProgBar");
  const doneEl = $("#progDone");
  const totalEl = $("#progTotal");

  if (p.expected > 0) {
    if (bar) bar.style.width = Math.min(100, (deleted / p.expected) * 100) + "%";
    if (doneEl) doneEl.textContent = "已删 " + deleted.toLocaleString();
    if (totalEl) totalEl.textContent = "共 " + p.expected.toLocaleString() + " 个文件";
  } else {
    if (bar) bar.style.width = (p.doneItems / Math.max(1, p.items)) * 100 + "%";
    if (doneEl) doneEl.textContent = "已删 " + p.doneItems;
    if (totalEl) totalEl.textContent = "共 " + p.items + " 项";
  }
}

function updateDeletingText() {
  const p = S.prog;
  if (!p) return;
  const secs = Math.max(0, Math.round((performance.now() - p.startedAt) / 1000));
  const cur = Math.min(p.doneItems + 1, p.items);
  let t = p.items > 1 ? `正在删除 ${cur} / ${p.items}` : "正在删除";
  if (secs >= 2) t += ` · 已用 ${secs} 秒`;

  // 剩余时间优先按文件数估，比按条目数准得多
  if (secs >= 3) {
    const deleted = progDeletedFiles();
    const base = p.expected > 0 ? deleted : p.doneItems;
    const total = p.expected > 0 ? p.expected : p.items;
    if (base > 0 && total > base) {
      const rate = base / secs;
      t += ` · 约剩 ${Math.max(1, Math.round((total - base) / rate))} 秒`;
    }
  }
  if (p.expected > 3000 && secs >= 2) t += "（文件较多，请别关页面）";
  const el = $("#modalSummary");
  if (el) el.textContent = t;
}

function markProgress(i, files, bytes) {
  if (S.prog) S.prog.files[i] = files;
  updateProgress();
  const row = document.getElementById("mi-" + i);
  if (!row) return;
  const note = row.querySelector(".s");
  if (note) note.textContent = `${files.toLocaleString()} 个 · ${fmt(bytes)}`;
}

function markRow(kind, i, r) {
  const row = document.getElementById("mi-" + i);
  if (!row) return;
  row.className = "mitem " + kind;
  const st = row.querySelector(".st");
  const note = row.querySelector(".s");
  if (kind === "ok") {
    st.textContent = r && r.already ? "–" : "✓";
    if (note) note.textContent = r && r.already ? "此前已不存在" : fmt(r ? r.size : 0);
  } else if (kind === "fail") {
    // 失败原因单独占一行，不和路径挤在一起
    const why = (r && r.error) || "未知原因";
    row.innerHTML = `<span class="st">✗</span><div class="body2">` +
      `<span class="p">${row.dataset.p || ""}</span>` +
      `<span class="why">${esc(why)}</span></div>`;
  } else if (kind === "run") {
    st.innerHTML = '<span class="spin-sm"></span>';
  }
  if (kind !== "wait" && row.scrollIntoView) {
    row.scrollIntoView({ block: "nearest" });
  }
}

async function doDelete() {
  // 确认弹窗没开就不许删 —— 删除必须经过"看到清单再点确认"这一步
  if (!$("#modal").classList.contains("on")) return;
  if (S.modalMode === "fail") { closeModal(); return; }
  if (S.modalMode === "deleting") return;
  const list = markedNodes();
  if (!list.length) return;

  const btn = $("#modalOk");
  const cancel = $("#modalCancel");
  btn.disabled = true;
  btn.textContent = "删除中…";
  if (cancel) cancel.disabled = true;
  enterDeletingMode(list);

  const paths = list.map((n) => n.path);
  const results = new Array(paths.length);
  let finished = 0;

  const timer = setInterval(updateDeletingText, 500);

  const settle = (i, r) => {
    results[i] = r;
    finished++;
    if (S.prog) {
      S.prog.doneItems = finished;
      S.prog.files[i] = r.files || 0;
    }
    updateProgress();
    updateDeletingText();
    markRow(r.ok ? "ok" : "fail", i, r);
  };

  let summary = null;
  try {
    const res = await fetch("/api/delete/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: "确认删除", paths }),
    });
    if (!res.ok) {
      const j = await res.json().catch(() => ({}));
      throw new Error(j.error || ("服务拒绝：" + res.status));
    }
    if (!res.body || !res.body.getReader) throw new Error("浏览器不支持流式读取");

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    let cur = -1;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!line) continue;
        let msg;
        try { msg = JSON.parse(line); } catch (_) { continue; }
        if (msg.type === "item") {
          cur = msg.i;
          settle(msg.i, msg);
          if (msg.i + 1 < paths.length) markRow("run", msg.i + 1);
        } else if (msg.type === "progress") {
          markProgress(msg.i, msg.files, msg.bytes);
        } else if (msg.type === "done") {
          summary = msg;
        }
      }
    }
    if (!summary) throw new Error("连接中断，没有收到完成信号");
  } catch (e) {
    clearInterval(timer);
    let msg;
    if (e instanceof TypeError) {
      setOnline(false);
      msg = "本地服务已断开，删除已中止。双击 启动.bat 重新启动后再试。";
    } else {
      msg = "删除中断：" + e.message;
    }
    toast(msg);
    // 已经处理过的照样反映到图上，没处理到的标出来
    for (let i = 0; i < paths.length; i++) {
      if (!results[i]) { results[i] = { ok: false, error: "未执行（连接中断）" }; markRow("fail", i, results[i]); }
    }
    btn.textContent = "关闭";
    btn.disabled = false;
    if (cancel) cancel.disabled = false;
    S.modalMode = null;
    try { applyDeleted(list, results); } catch (_) { }
    refreshDrives();
    return;
  }

  clearInterval(timer);
  try { applyDeleted(list, results); } catch (e) { console.error("界面状态更新失败", e); }
  refreshDrives();

  const failedCount = results.filter((r) => r && !r.ok).length;
  if (cancel) cancel.disabled = false;

  if (failedCount > 0) {
    // 不糊弄：把没删掉的逐条留在弹窗里，原因写在行上
    $("#modalTitle").textContent = "删除结果";
    $("#modal").classList.add("result");
    $("#modalSummary").textContent =
      `${results.length - failedCount} 项成功，${failedCount} 项没删掉。原因写在对应行下方。`;
    if (cancel) cancel.textContent = "关闭";
    $("#modalProg").classList.remove("on");
    $("#modalProgMeta").classList.remove("on");
    btn.textContent = "知道了";
    btn.disabled = false;
    S.modalMode = "fail";
    const firstFail = document.querySelector("#modalList .mitem.fail");
    if (firstFail && firstFail.scrollIntoView) firstFail.scrollIntoView({ block: "nearest" });
    updateFooter();
    toast(`${failedCount} 项没能删掉，原因已列出`);
    return;
  }

  closeModal();
  const bits = [];
  if (summary.deleted) bits.push(`已删除 ${summary.deleted} 项，释放 ${fmt(summary.freed)}`);
  if (summary.already) bits.push(`${summary.already} 项此前已不存在`);
  let done = bits.join("，") || "没有需要处理的项目";
  if (summary.deleted > 0) done += " · 记得清空回收站";
  toast(done);

  // 只有删得够多、且空间几乎没回来时才提示，避免其它程序同时写盘造成误报
  const warned = summary.freed > 1024 * 1024 * 1024 &&
                 (summary.free_delta || 0) < summary.freed * 0.3;
  if (warned) {
    setTimeout(() => toast("注意：文件已移出原位，但磁盘空间没有释放，多半是进了回收站，清空回收站才能真正腾出空间"), 2600);
  }
}

function invalidate(nd) {
  nd.laid = false;
  for (const c of nd.children) { c.rect = null; invalidate(c); }
}

function applyDeleted(list, results) {
  const gone = new Set();
  results.forEach((r, k) => { if (r.ok) gone.add(list[k].i); });
  const touched = new Set();
  for (const id of gone) {
    const nd = S.nodes[id];
    if (!nd) continue;
    if (nd.p >= 0) touched.add(S.nodes[nd.p]);
    let up = nd.p >= 0 ? S.nodes[nd.p] : null;
    const delta = nd.size;
    while (up) {
      up.size = Math.max(0, up.size - delta);
      up = up.p >= 0 ? S.nodes[up.p] : null;
    }
    if (nd.p >= 0) {
      const par = S.nodes[nd.p];
      par.children = par.children.filter((c) => c !== nd);
    }
    S.marked.delete(id);
    if (S.selected === nd) S.selected = null;
  }
  // 删掉一个节点会让祖先的体积变化，整条路径上的兄弟节点都要重新分配面积。
  // 只失效「被删节点的父目录」是不够的：它们的兄弟分支会保留旧的绝对坐标，
  // 画出来就是错位的、看着像没删。这里干脆整棵树失效，靠惰性布局只重算可见层级。
  S.root.rect = { x: 0, y: 0, w: S.W, h: S.H };
  invalidate(S.root);
  ensureLayout(S.root);
  updateFooter();
  renderDetail();
  renderList();
  syncFocus();
  schedule();
  flashRegions(Array.from(touched));
}

/* ------------------------------------------------------------------ AI 建议 */
function normPath(p) {
  return String(p || "").toLowerCase()
    .replace(/\\/g, "/")
    .replace(/\/{2,}/g, "/")
    .replace(/\/+$/, "");
}

async function loadAdvice() {
  S.advice = new Map();
  S.adviceMeta = "";
  try {
    const a = await (await fetch("/api/advice")).json();
    for (const it of a.items || []) {
      if (it && it.path) S.advice.set(normPath(it.path), it);
    }
    S.adviceMeta = a.generator || "";
  } catch (_) { /* 没有建议文件也不影响使用 */ }
}

const VERDICT_RISK = { safe: 0, caution: 1, locked: 2 };

function buildEffectiveRisk() {
  const n = S.nodes.length;
  const eff = new Uint8Array(n);
  for (let i = 0; i < n; i++) eff[i] = S.nodes[i].risk;
  if (S.advice && S.advice.size) {
    for (let i = 0; i < n; i++) {
      const ai = S.advice.get(normPath(S.nodes[i].path));
      if (ai && VERDICT_RISK[ai.verdict] !== undefined) eff[i] = VERDICT_RISK[ai.verdict];
    }
  }
  S.effRisk = eff;
}

function riskOf(nd) {
  if (!nd) return 3;
  return (S.effRisk && nd.i >= 0 && S.effRisk[nd.i] !== undefined) ? S.effRisk[nd.i] : nd.risk;
}

function aiFor(nd) {
  if (!nd || !S.advice || !S.advice.size) return null;
  return S.advice.get(normPath(nd.path)) || null;
}

function remindIfStale(scannedAt) {
  if (!scannedAt) return;
  const t = Date.parse(scannedAt.replace(/-/g, "/"));
  if (!t) return;
  const days = Math.floor((Date.now() - t) / 86400000);
  if (days >= 3) {
    setTimeout(() => toast(`这份扫描数据是 ${days} 天前的，磁盘可能已经变了，点「重新扫描」可更新`), 1200);
  }
}

/* ------------------------------------------------------------------ 连通性 */
let ONLINE = true;

function setOnline(ok) {
  if (ok === ONLINE) return;
  ONLINE = ok;
  document.body.classList.toggle("offline", !ok);
  if (ok) {
    toast("服务已恢复连接，正在重新加载");
    loadDrives();
  } else {
    toast("本地服务已断开，点顶部提示条里的「立即重连」或双击 启动.bat");
  }
}

async function pingHealth() {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), 2500);
  try {
    const r = await fetch("/api/health", { cache: "no-store", signal: ctrl.signal });
    setOnline(r.ok);
  } catch (_) {
    setOnline(false);
  } finally {
    clearTimeout(t);
  }
}

/* ------------------------------------------------------------------ 加载 */
async function loadDrives() {
  let data;
  try {
    data = await (await fetch("/api/drives")).json();
  } catch (e) {
    showEmpty("无法连接本地服务", "请确认终端里的服务还在运行。");
    return;
  }
  S.drives = data.drives || [];
  renderTabs();
  const ready = S.drives.filter((d) => d.ready);
  if (!ready.length) {
    const scanning = S.drives.find((d) => d.scanning);
    if (scanning) { showScanning(scanning.key, scanning.label); return; }
    showEmpty();
    return;
  }
  const hash = (location.hash || "").replace("#", "").trim();
  const keep = ready.some((d) => d.key === hash) ? hash
    : ready.some((d) => d.key === S.key) ? S.key
    : ready[0].key;
  loadDrive(keep);
}

function showEmpty(title, text) {
  $("#loading").classList.remove("off");
  $("#loadTitle").textContent = title || "还没有扫描结果";
  $("#loadText").innerHTML = text ||
    "点右上角「重新扫描」开始，或在终端执行 <code>python server/scanner.py</code>";
  const sp = $(".spin"); if (sp) sp.style.display = "none";
  $("#loadBar").style.width = "0";
}

function renderTabs() {
  $("#drives").innerHTML = S.drives.map((d) => {
    const total = d.disk_total ? ` <b>${fmt(d.disk_total)}</b>` : "";
    const cls = ["drive-tab", S.key === d.key ? "on" : "", d.ready ? "" : "idle"].join(" ").trim();
    return `<button class="${cls}" data-k="${esc(d.key)}">`
      + `<span class="dot"></span>${esc(d.label)}${total}</button>`;
  }).join("");
  $("#drives").querySelectorAll(".drive-tab").forEach((el) => {
    el.addEventListener("click", () => loadDrive(el.dataset.k));
  });

  const cur = S.drives.find((d) => d.key === S.key);
  if (cur && cur.disk_total) {
    const used = cur.disk_used || 0;
    const p = used / cur.disk_total * 100;
    const cls = p > 92 ? "crit" : p > 85 ? "warn" : "";
    $("#meter").innerHTML = `<span>已用</span>
      <span class="bar ${cls}"><i style="width:${p.toFixed(1)}%"></i></span>
      <b>${fmt(used)}</b><span>/ ${fmt(cur.disk_total)}</span>
      <span style="color:#9a9a92">剩 ${fmt(cur.disk_free)}</span>`;
  } else if (cur && cur.demo) {
    $("#meter").innerHTML = `<span style="color:#9a9a92">演示数据 · 删除已禁用</span>`;
  } else {
    $("#meter").innerHTML = "";
  }
}

async function loadDrive(key) {
  const meta = S.drives.find((d) => d.key === key);
  if (meta && !meta.ready) { startScan(key, meta.label); return; }

  S.key = key;
  S.label = (meta && meta.label) || key;
  renderTabs();
  $("#loading").classList.remove("off");
  $("#loadTitle").textContent = "读取扫描结果";
  $("#loadText").textContent = "正在加载 " + S.label + " 的结构…";
  $("#loadBar").style.width = "30%";

  try {
    const t0 = performance.now();
    const res = await fetch("/api/scan/" + encodeURIComponent(key));
    if (!res.ok) throw new Error("没有这个磁盘的扫描数据");
    const raw = await res.json();
    SEP = raw.sep || "\\";
    DEMO = !!meta && !!meta.demo;
    $("#loadBar").style.width = "60%";

    S.raw = raw;
    const t = buildTree(raw);
    S.nodes = t.nodes;
    S.root = t.root;
    await Promise.all([hideDeleted(t.nodes, t.root), loadAdvice()]);
    buildEffectiveRisk();
    $("#loadBar").style.width = "85%";

    S.selected = S.root;
    S.hover = null;
    if (!S.marks) S.marks = {};
    S.marked = S.marks[key] = S.marks[key] || new Set();
    S.cam = { x: 0, y: 0, z: 1 };
    resize(true);
    S.focus = S.root;
    renderCrumbs();
    renderDetail();
    renderList();
    updateFooter();
    render();
    $("#loadBar").style.width = "100%";
    S.loadMs = Math.round(performance.now() - t0);
    setTimeout(() => $("#loading").classList.add("off"), 120);
    remindIfStale(raw.scanned_at);
  } catch (e) {
    showEmpty("加载失败", esc(e.message));
  }
}

function showScanning(key, label) {
  $("#loadTitle").textContent = "正在扫描 " + (label || key);
  $("#loadText").textContent = "全程只读，不会改动任何文件。";
  $("#loading").classList.remove("off");
  const sp = $(".spin"); if (sp) sp.style.display = "";
  let miss = 0;
  const tick = async () => {
    try {
      const r = await fetch("/api/progress/" + encodeURIComponent(key));
      if (r.ok) {
        miss = 0;
        const p = await r.json();
        $("#loadText").textContent = `已读 ${p.files.toLocaleString()} 个文件 · 已扫 ${fmt(p.bytes)} · ${Math.round(p.elapsed)}s`;
        $("#loadBar").style.width = Math.min(95, 5 + p.files / 20000) + "%";
      } else if (++miss >= 4) {
        // 连续几次都没有进度，说明扫描已结束或没起来，回去看结果
        await loadDrives();
        return;
      }
    } catch (_) { }
    setTimeout(tick, 1200);
  };
  tick();
}

async function startScan(key, label) {
  toast("开始后台扫描 " + (label || key) + "，全程只读");
  const r = await fetch("/api/rescan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key }),
  });
  const j = await r.json().catch(() => ({}));
  if (!j.ok) { toast("扫描启动失败：" + (j.error || "未知错误")); return; }
  showScanning(j.key || key, label);
  const wait = setInterval(async () => {
    const r2 = await fetch("/api/progress/" + encodeURIComponent(j.key || key)).catch(() => null);
    if (!r2 || !r2.ok) {
      clearInterval(wait);
      setTimeout(loadDrives, 700);
    }
  }, 1500);
}

// 只刷新磁盘容量与标签，不重载整棵树
async function refreshDrives() {
  try {
    const d = await (await fetch("/api/drives")).json();
    if (d && d.drives) { S.drives = d.drives; renderTabs(); }
  } catch (_) { /* 失败无所谓，下次操作会再刷 */ }
}

async function copySummary() {
  if (!S.key) return;
  let text = "";
  try {
    text = await (await fetch(`/api/summary/${encodeURIComponent(S.key)}?top=60`)).text();
  } catch (_) {
    toast("取摘要失败，确认服务还在运行");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    toast(`已复制 ${S.label} 的摘要，粘贴给任意 AI 就能拿到建议`);
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.cssText = "position:fixed;left:-9999px";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast("摘要已复制到剪贴板");
  }
}

/* ------------------------------------------------------------------ 搜索 */
let searchTimer = null;
function bindSearch() {
  const box = $("#search");
  if (!box) return;
  box.addEventListener("input", () => {
    clearTimeout(searchTimer);
    const q = box.value.trim();
    if (!q) return;
    searchTimer = setTimeout(() => searchJump(q), 220);
  });
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { clearTimeout(searchTimer); searchJump(box.value.trim()); }
    if (e.key === "Escape") { box.value = ""; box.blur(); }
  });
  window.addEventListener("keydown", (e) => {
    if (e.key === "/" && document.activeElement.tagName !== "INPUT") {
      e.preventDefault();
      box.focus();
      box.select();
    }
  });
}

function searchJump(q) {
  if (!q || !S.nodes.length) return;
  const needle = q.toLowerCase();
  let best = null, hits = 0;
  for (const nd of S.nodes) {
    if (nd.p < 0 || !nd.path) continue;
    if (nd.path.toLowerCase().indexOf(needle) >= 0) {
      hits++;
      if (!best || nd.size > best.size) best = nd;
    }
  }
  if (!best) { toast("没找到包含「" + q + "」的项"); return; }
  zoomToFit(best);
  S.selected = best;
  renderDetail();
  setTimeout(syncFocus, 340);
  toast(`命中 ${hits} 项，已跳到最大的一个：${fmt(best.size)}`);
}

/* ------------------------------------------------------------------ 交互 */
let drag = null;

function bindCanvas() {
  const cv = $("#tree");

  cv.addEventListener("pointerdown", (e) => {
    cv.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, cx: S.cam.x, cy: S.cam.y, moved: 0 };
  });

  cv.addEventListener("pointermove", (e) => {
    const rect = cv.getBoundingClientRect();
    const px = e.clientX - rect.left, py = e.clientY - rect.top;
    if (drag) {
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.moved = Math.max(drag.moved, Math.abs(dx) + Math.abs(dy));
      if (drag.moved > 4) {
        cv.classList.add("grabbing");
        S.cam.x = drag.cx + dx;
        S.cam.y = drag.cy + dy;
        schedule();
      }
      return;
    }
    const nd = hitAt(px, py);
    if (nd !== S.hover) { S.hover = nd; schedule(); }
    showTip(nd, px, py);
  });

  cv.addEventListener("pointerup", (e) => {
    cv.classList.remove("grabbing");
    const moved = drag ? drag.moved : 99;
    drag = null;
    if (moved > 4) { syncFocus(); return; }
    const rect = cv.getBoundingClientRect();
    const nd = hitAt(e.clientX - rect.left, e.clientY - rect.top);
    if (nd) { S.selected = nd; renderDetail(); schedule(); }
  });

  cv.addEventListener("pointerleave", () => {
    drag = null;
    S.hover = null;
    $("#tip").classList.remove("on");
    schedule();
  });

  cv.addEventListener("dblclick", (e) => {
    const rect = cv.getBoundingClientRect();
    const nd = hitAt(e.clientX - rect.left, e.clientY - rect.top);
    if (nd && nd.children.length) { zoomToFit(nd); setTimeout(syncFocus, 340); }
  });

  cv.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = cv.getBoundingClientRect();
    const px = e.clientX - rect.left, py = e.clientY - rect.top;
    const wx = (px - S.cam.x) / S.cam.z;
    const wy = (py - S.cam.y) / S.cam.z;
    const z = clamp(S.cam.z * Math.exp(-e.deltaY * 0.0018), 0.25, 8000);
    S.cam.z = z;
    S.cam.x = px - wx * z;
    S.cam.y = py - wy * z;
    schedule();
    syncFocus();
  }, { passive: false });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if ($("#modal").classList.contains("on")) { closeModal(); return; }
      zoomToFit(S.root);
      setTimeout(syncFocus, 340);
    }
    if (e.key === "Backspace" && S.focus && S.focus.p >= 0) {
      e.preventDefault();
      zoomToFit(S.nodes[S.focus.p]);
      setTimeout(syncFocus, 340);
    }
  });
}

function showTip(nd, px, py) {
  const tip = $("#tip");
  if (!nd) { tip.classList.remove("on"); return; }
  const adv = adviceOf(nd);
  tip.innerHTML = `<div class="p">${esc(nd.path)}</div>
    <div class="m"><span>${fmt(nd.size)}</span><span>${nd.dir ? "目录" : "文件"}</span>${nd.count ? `<span>${nd.count.toLocaleString()} 个文件</span>` : ""}</div>
    <div class="adv"><b>${RISK_TXT[nd.risk]}</b> · ${esc(adv.t.slice(0, 60))}${adv.t.length > 60 ? "…" : ""}</div>`;
  tip.classList.add("on");
  const stage = $("#canvasBox").getBoundingClientRect();
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let x = px + 16, y = py + 16;
  if (x + w > stage.width - 8) x = px - w - 12;
  if (y + h > stage.height - 8) y = py - h - 12;
  tip.style.left = Math.max(8, x) + "px";
  tip.style.top = Math.max(8, y) + "px";
}

function closeModal() {
  $("#modal").classList.remove("on");
  S.modalMode = null;
  $("#modalTitle").textContent = "确认永久删除";
  $("#modal").classList.remove("result");
  $("#modalCancel").textContent = "取消";
  $("#modalOk").disabled = false;
  $("#modalOk").textContent = "确认删除";
  S.modalMode = null;
}

let toastTimer = null;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("on"), 3600);
}

/* ------------------------------------------------------------------ 尺寸 */
function resize(resetCam) {
  const cv = $("#tree");
  const box = $("#canvasBox");
  S.dpr = Math.min(window.devicePixelRatio || 1, 2);
  S.W = box.clientWidth;
  S.H = box.clientHeight;
  cv.width = Math.round(S.W * S.dpr);
  cv.height = Math.round(S.H * S.dpr);
  cv.style.width = S.W + "px";
  cv.style.height = S.H + "px";
  if (resetCam) S.cam = { x: 0, y: 0, z: 1 };
  if (S.root) {
    S.root.rect = { x: 0, y: 0, w: S.W, h: S.H };
    for (const nd of S.nodes) { nd.laid = false; nd.rect = nd === S.root ? S.root.rect : null; }
    ensureLayout(S.root);
    render();
    syncFocus();
  }
}

/* ------------------------------------------------------------------ 启动 */
function init() {
  const cv = $("#tree");
  S.ctx = cv.getContext("2d");
  FF = getComputedStyle(document.body).fontFamily || FF;
  bindCanvas();
  window.addEventListener("resize", () => resize(true));

  $("#btnDelete").addEventListener("click", openModal);
  $("#btnClear").addEventListener("click", () => {
    S.marked.clear();
    updateFooter();
    renderDetail();
    renderList();
    schedule();
  });
  $("#btnAuto").addEventListener("click", () => {
    if (DEMO) { toast("演示数据不支持标记"); return; }
    const f = S.focus || S.root;
    ensureLayout(f);
    let n = 0;
    for (const c of f.children || []) {
      if (c.i < 0 || c.agg || c.synth) continue;
      if (RISK_KEY[riskOf(c)] !== "safe") continue;
      if (adviceOf(c).k === "locked") continue;
      S.marked.add(c.i); n++;
    }
    updateFooter(); renderList(); renderDetail(); schedule();
    toast(n ? `已标记本层 ${n} 个可删项，请逐项过目后确认` : "本层没有规则判定为「可删」的项目");
  });
  $("#modalCancel").addEventListener("click", closeModal);
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  $("#modalOk").addEventListener("click", doDelete);
  $("#btnRescan").addEventListener("click", () => {
    if (DEMO) { toast("演示数据不支持重新扫描"); return; }
    startScan(S.key, S.label);
  });

  $("#chips").querySelectorAll(".chip").forEach((el) => {
    el.addEventListener("click", () => {
      S.filter = el.dataset.f;
      $("#chips").querySelectorAll(".chip").forEach((c) => c.classList.toggle("on", c === el));
      renderList();
      schedule();
    });
  });

  const copyBtn = $("#btnCopy");
  if (copyBtn) copyBtn.addEventListener("click", copySummary);
  bindSearch();

  // 删除过程中误关页面：大目录要删很久，提醒一下
  window.addEventListener("beforeunload", (e) => {
    if (S.modalMode === "deleting") {
      e.preventDefault();
      e.returnValue = "还有文件正在删除，关闭页面会中断";
      return e.returnValue;
    }
  });

  renderLegend();
  const rc = $("#btnReconnect");
  if (rc) rc.addEventListener("click", () => { toast("正在重连…"); pingHealth(); });
  pingHealth();
  setInterval(() => {
    if (!document.hidden) pingHealth();
  }, 4000);
  S.zoomTo = zoomToFit;
  S.findNode = (name) => S.nodes.filter((n) => n.name === name).sort((a, b) => b.size - a.size)[0];
  S.toast = toast;
  S.select = (nd) => { S.selected = nd; renderDetail(); schedule(); };
  S.redraw = schedule;
  window.__S = S;
  resize(true);
  loadDrives();
}

init();
