<p align="center">
  <img src="docs/banner.svg" alt="净盘工坊" width="100%">
</p>

<p align="center">
  <b>AI 帮你分析该删什么，但删不删你说了算。</b><br>
  一张能缩放的地图，看清楚每个文件夹在吃什么空间。
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="零依赖" src="https://img.shields.io/badge/dependencies-0-brightgreen">
  <img alt="平台" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-blue">
</p>

---

## 一句话用法

把下面这段发给你的 AI——豆包、WorkBuddy、元宝、Claude Code、Cursor、Codex，有执行能力的都行：

```text
读一下这个仓库：https://github.com/<你的用户名>/jingpan-gongfang
按里面的 AGENTS.md 帮我分析这台电脑的磁盘占用，给我一份「哪些能删、为什么」的清单。
我逐条确认之前，什么都不要删。
```

它会自己 clone、自己跑扫描、自己出建议，然后把一张可交互的地图交给你审。

<p align="center">
  <img src="docs/screenshots/overview.png" alt="总览" width="100%">
</p>

---

## 它是什么

C 盘红了，Windows 的「存储感知」告诉你「系统和保留 82 GB」。然后呢？你依然不知道那 82 GB 躺在哪。

WizTree、TreeSize、SpaceSniffer 都能画出漂亮的矩形图，但它们都停在同一步：

> **告诉你「哪里大」，不告诉你「能不能删」。**

而「能不能删」恰恰最难——`node_modules` 删了要重装，`.venv` 删了要重建，`Downloads` 里那个 8 GB 的 `dataset.tar.gz` 到底还要不要，只有你自己知道。

所以这个工具把这件事拆成三方：

| 谁 | 干什么 | 不能干什么 |
|---|---|---|
| **程序** | 只读扫描，算出每个目录/文件真实体积，画成矩形树图 | 不能改文件、不能联网 |
| **AI** | 读扫描摘要，判断「该不该删、为什么」，给理由和置信度 | **不能自己决定删什么** |
| **你** | 看图、逐项过目、勾选、输入确认词 | —— |

程序不替你做决定，AI 也不替你做决定。**删除必须由人确认两次。**

---

## 30 秒跑起来（人看的）

只需要 **Python 3.9+**，没有任何第三方依赖。不用 pip、不用 Node、不用 Electron。

```bash
git clone https://github.com/<你的用户名>/jingpan-gongfang.git
cd jingpan-gongfang
python server/app.py
```

浏览器自动打开 `http://127.0.0.1:8765/`。点顶部没扫过的磁盘标签，就开始扫描。

- **Windows**：也可以双击 `启动.bat`
- **macOS / Linux**：`chmod +x start.sh && ./start.sh`

先看看效果又不想扫自己的盘？跑一下 `python tools/make_demo.py`，会生成一份虚构的演示数据，在「演示数据」标签里就能看整个界面。

---

# 给 AI 的说明书

> 本节是给 AI agent 读的。同名内容也放在 [`AGENTS.md`](AGENTS.md) 和 [`CLAUDE.md`](CLAUDE.md) 里，工具会自动加载。

## 你有两种工作模式

**先判断自己属于哪种**，不要把两种混着做：

| 模式 | 对应工具 | 你能做的 |
|---|---|---|
| **A. 能执行命令** | WorkBuddy、Claude Code、Cursor、Codex、Cline、Gemini CLI | 完整流程：克隆 → 扫描 → 分析 → 生成建议 |
| **B. 只能对话** | 豆包、ChatGPT、元宝、Kimi 的普通对话 | 只能拿到用户粘给你的摘要文本，输出建议 JSON |

判断方法：试着执行 `python --version`。能拿到输出就是模式 A。

---

## 模式 A：能执行命令

### 步骤 1 · 环境检查

```bash
python --version      # 需要 3.9 或更高；macOS/Linux 可能是 python3
```

- 没有 Python → 告诉用户去 python.org 装 3.9+，**不要尝试其他方案，停下来等用户**。
- 有 Python → 继续。

### 步骤 2 · 获取并启动

```bash
git clone https://github.com/<你的用户名>/jingpan-gongfang.git
cd jingpan-gongfang
python server/app.py --no-browser --port 8765
```

`--no-browser` 是给自动化用的，不会弹浏览器窗口。服务会打印 `净盘工坊已启动: http://127.0.0.1:8765/`。

> **这个进程会一直占住终端。** 请放到后台运行，或在另一个终端继续后面的步骤。

**验收标准**：`curl http://127.0.0.1:8765/api/drives` 返回 JSON，说明服务活着。

### 步骤 3 · 只读扫描

```bash
python server/scanner.py --list      # 先看有哪些磁盘，拿到 KEY
python server/scanner.py C           # Windows：扫 C 盘
python server/scanner.py D           # Windows：扫 D 盘
python server/scanner.py /           # macOS / Linux：扫根目录
```

KEY 就是盘符（`C`）或 `ROOT` / `V_xxx`。一个盘一份数据，**不要合并统计**。

耗时参考（实测 350 万文件 / 870 GB）：C 盘 82 秒、D 盘 21 秒。跑到 `完成：xxx 节点` 就是结束了。

**验收标准**：`data/scan_<KEY>.json` 和 `data/meta_<KEY>.json` 出现。

### 步骤 4 · 读摘要

**不要读 `scan_*.json`**——那是十几兆的扁平数组，只会浪费你的上下文。用这个：

```bash
python server/scanner.py --report C --top 60
```

输出是给人看的表格，每一行是「体积 / 占比 / 建议 / 完整路径」，而且**已经做了父级去重**，不会把同一个目录的体积重复累加。想多看几项就调大 `--top`。

**验收标准**：你能看到最大的 30–60 项及其绝对路径。

### 步骤 5 · 生成建议

基于步骤 4 的清单，写 `data/advice.json`：

```json
{
  "generator": "你的名字",
  "generated_at": "2026-11-27 18:20:00",
  "items": [
    {
      "path": "C:\\Users\\me\\Downloads\\dataset-images.tar.gz",
      "verdict": "caution",
      "reason": "8.6 GB 数据集压缩包，解压后的数据应该在 projects/ml/data 里。确认过可以删，重新下载成本较高。",
      "confidence": 0.72
    }
  ]
}
```

| 字段 | 取值 | 说明 |
|---|---|---|
| `path` | 绝对路径 | 必须和扫描结果完全一致（斜杠方向不敏感，大小写不敏感） |
| `verdict` | `safe` / `caution` / `locked` | 决定卡片配色，`locked` 会同时禁用勾选 |
| `reason` | 文本 | 给用户看的理由。**说人话**：这目录是什么、删了会怎样、怎么恢复 |
| `confidence` | `0`–`1` | 置信度，会显示成百分比 |

写建议时的判断原则：

- `safe`：缓存、临时文件、日志、`node_modules`、`__pycache__`、`.venv`、已装完的安装包——**删了能自动重建或一条命令装回来**，在 `reason` 里写清楚怎么恢复。
- `caution`：下载目录、应用数据、视频、模型权重、旧项目——**删了要重新获取或无法恢复**，提醒用户确认。
- `locked`：系统目录、程序目录、分页文件——明确说不该动。

**不要说「建议清理」这种废话。** 用户要的是「这是什么、删了会失去什么」。

### 步骤 6 · 把决策权交回给人

写完后告诉用户：

```
分析完成，共 N 项建议，其中 M 项我认为可以删，可释放约 X GB。
请打开 http://127.0.0.1:8765/ 逐项过目：

- 左侧是矩形树图，颜色代表建议等级（绿=可删，琥珀=慎重，灰=别动）
- 点任意一块，右侧会显示路径、体积和理由
- 觉得能删的，打开右侧的开关
- 审完点「执行删除」，输入确认词

在你确认之前我不会删任何东西。
```

**然后停下，等用户操作。** 不要替他勾选，不要替他点确认。

### 步骤 7 · 只有当用户明确要求时才代劳删除

如果用户说「你帮我删掉刚才那几项」，并且**逐条列出了路径**，你才可以调用接口。调用前必须：

1. 把完整路径清单和总体积**再复述一遍**给用户看；
2. 等用户回复明确同意（「确认」「可以」「删吧」）；
3. 才执行，且 `paths` 里**只能有用户点过名的那几条**。

```bash
curl -X POST http://127.0.0.1:8765/api/delete \
  -H "Content-Type: application/json" \
  -d '{"confirm":"确认删除","paths":["D:\\work\\old-experiment\\checkpoints"]}'
```

返回 `{"ok":true,"deleted":1,"freed":10307921510}`。`confirm` 字段必须是「确认删除」四个字，写错会被直接拒绝。

---

## 模式 B：只能对话

你没法执行命令，走这条：

1. **让用户点页面右上角的「复制摘要」**，把内容粘给你。内容长这样：

```text
# 净盘工坊扫描摘要
磁盘: C:  总计: 346.7 GB  文件数: 1367920  扫描于: 2026-11-27 17:52:11

8.4 GB     2.4%  [可删]  C:\Users\me\.cache
7.6 GB     2.2%  [可删]  C:\Users\me\.local\share\app\log\2026-06-15T095032.log
45.3 GB   13.1%  [慎重]  C:\Users\me\Downloads
```

2. **分析这些行，输出 `advice.json` 的内容**（格式同步骤 5），并告诉用户：
   「把下面这段保存为 `data/advice.json`，然后刷新网页。」

3. 不要假装你能看到文件内容——你只有路径和体积，判断要基于路径名和体积，**不确定就说不确定**，把 `confidence` 调低。

---

## 硬约束（两种模式都适用）

违反其中任何一条，这个工具就失去意义了。

1. **扫描阶段绝不写文件。**扫描器只做 `os.scandir` 和 `stat`，你也不要额外去动。
2. **不得代替用户做删除决定。**「自动全选安全项然后删除」是被禁止的。
3. **不得在用户逐条确认前调用 `/api/delete`。**
4. **不得删除**：系统目录（`C:\Windows`、`Program Files`、`/usr`、`/System`、`/Library`）、磁盘根目录、这个工具自己的目录。后端会拒绝，但你不要试着绕过。
5. **不得把扫描数据、路径清单上传到任何外部服务**，除非用户明确要求。
6. **不得跳过「复述清单」这一步。**用户有权在最后一刻反悔。

---

## 界面

| 操作 | 效果 |
|---|---|
| 滚轮 | 以光标为中心缩放，能一路放大到单个文件 |
| 拖拽 | 平移 |
| 单击 | 选中，右侧显示路径、体积、建议 |
| 双击 | 钻入这块区域 |
| 面包屑 | 退回任意上层 |
| `/` | 聚焦搜索框，输路径片段直接跳转 |
| `Esc` | 回到全盘视图 |

**颜色**：绿=可删，琥珀=慎重，冷灰=别动，米灰=待判断。色块越小越淡，放大后恢复饱和——全盘视图不会被几万个碎块糊满。

<p align="center">
  <img src="docs/screenshots/zoom.png" alt="放大到文件级" width="100%">
</p>

**AI 建议**会以独立卡片显示，带 AI 标签、理由和置信度，和规则判定分开展示：

<p align="center">
  <img src="docs/screenshots/ai-advice.png" alt="AI 建议" width="100%">
</p>

---

## 安全设计

这工具真的会删文件，所以闸门做得比较死。是刻意设计，不是事后补的。

| 闸门 | 位置 | 作用 |
|---|---|---|
| 系统目录黑名单 | 后端 | `C:\Windows`、`Program Files`、`/usr`、`/System` 等一律拒绝，前端传什么都不认 |
| 路径归属校验 | 后端 | 只允许删已扫描磁盘内的路径；磁盘根、工具自身目录一律拒绝 |
| 手输确认词 | 前端 | 光点按钮没用，必须输入「确认删除」四个字 |
| 单批上限 | 后端 | 一次最多 300 项，避免手滑全选 |
| 审计日志 | 后端 | 所有删除尝试（成功或失败）追加写入 `data/deleted.jsonl` |

其它保障：

- 扫描阶段记不住任何文件内容，只记路径、体积、修改时间。
- 服务只绑 `127.0.0.1`，没有任何外部请求。
- 删除后刷新页面，被删的项不会「复活」——页面会读审计日志把它们过滤掉。
- 演示数据（`DEMO`）下所有删除入口都是禁用的。

**关于不经过回收站**：删除是永久的，这是刻意选择——清缓存时回收站既腾不出空间又没意义。但也意味着删错了没法撤销。**建议第一次先小批量试**：挑两三个确定不要的，删掉、看看结果，再处理大的。

想改成「先移到回收站」，改 `server/app.py` 的 `_delete_one` 就行，欢迎提 PR。

---

## 工作原理

```
 只读扫描             AI 分析              网页可视化           人工确认
 os.scandir    →    advice.json    →    Canvas 树图    →    四道闸门
```

**扫描**（`server/scanner.py`）：深度优先遍历，逐个 `stat` 累加体积。跳过软链接和 junction 防止循环，记下无权限目录但不中断。输出是扁平数组（`names`/`parent`/`size`/`risk`/`mtime`），比嵌套 JSON 小得多。

真实文件数是百万级。本机 C 盘 137 万文件，每个都建节点前端必死，所以做了三层压缩：

1. **整块折叠**：`node_modules`、`.venv`、`site-packages`、`WinSxS` 这类「要删就是整个删」的目录，只递归求体积，不展开子节点；
2. **小目录塌缩**：子树小于 2 MB 且子项超过 8 个，直接截断（DFS 保证子树节点连续，`del list[start:]` 就够）；
3. **小文件聚合**：单个文件小于 16 KB 不单独成节点，按目录聚合成「（N 个小文件）」。

137 万文件 → **20 万节点**，JSON 从几百 MB 压到 11 MB，前端 **236 ms** 加载完。

**风险分级**（`Rules.classify`）：先匹配精确规则（缓存路径、临时目录、系统目录），**不命中则继承父目录的等级**。这条很关键——早期版本用 `/users/` 这种宽泛规则，结果整屏都是橙色，等于没有信息。继承之后，图上变成「大片安静的中性色 + 几块跳出来的绿色」，**绿色在哪，可清理的地方就在哪**。

**布局与渲染**（`web/app.js`）：手写 squarified treemap，布局在世界坐标下**惰性计算**——只有节点在屏幕上大于 2.5 px 才去算它的子节点，20 万节点也不会一次算完。绘制时把几何换算到屏幕坐标再用 `fillRect`，而不是给 canvas 加 `scale()` 变换，放大到 8000% 也不会有精度漂移和文字模糊。

**服务**（`server/app.py`）：`http.server` + `ThreadingHTTPServer`，只绑 `127.0.0.1`。扫描数据按磁盘分别存 `data/scan_<KEY>.json`，另存一份 `meta_<KEY>.json` 供标签页快速读取——不这么做的话，每次开页面都要解析 20 多 MB JSON，首屏会卡几秒。

---

## 已知限制

- **macOS / Linux 未实测**。路径分隔符、系统目录黑名单、缓存规则都按平台区分了，但没在真机上验证过。
- **需要权限才能扫全**。`System Volume Information`、其他用户目录会被拒绝，工具会记下来但扫不到，所以总量通常比系统显示的小几个百分点。
- **网络盘会被跳过**。已断开的映射盘会让磁盘枚举卡在 SMB 超时上（实测能把接口拖到 20 秒），所以直接忽略。
- **只按 `mtime` 判断新旧**，没有重复文件检测。

---

## 常见问题

**会不会误删系统文件？**
后端有独立黑名单，系统目录即使前端强行提交也会被拒绝。系统分区的东西我不建议手动删，走「设置 → 存储」更稳妥。

**扫描会不会很慢？**
C 盘 137 万文件 82 秒，D 盘 232 万文件 21 秒。后台子进程跑，不影响页面操作。纯 IO 密集，CPU 占用很低。

**数据会上传吗？**
不会。服务只监听 `127.0.0.1`。「复制摘要」只是把文本放进剪贴板，发不发给 AI 由你决定，而且摘要只有路径和体积，**不含文件内容**。

**为什么有些目录显示 0 字节？**
无权限读取，会被记为 0 并计入「无法访问」数量。

**两个盘会混在一起统计吗？**
不会。每个盘一份数据，完全独立。

---

## 路线图

- [ ] 支持 macOS / Linux 实机验证
- [ ] 可选的「移到回收站」模式
- [ ] 按修改时间筛选（「三年没动过的」）
- [ ] 重复文件检测（同大小 + 哈希）
- [ ] 导出清理报告为 Markdown / CSV
- [ ] 增量扫描，避免每次全量重扫

---

## 贡献

Issue 和 PR 都欢迎。改了风险规则请顺手跑回归测试：

```bash
python tools/test_rules.py     # 路径分级规则（27 条）
python tools/test_delete.py    # 删除接口的四道闸门（会自建临时目录）
```

`tools/` 下还有两个自用脚本：`make_demo.py` 生成演示数据，`shot.js` 是无依赖的 CDP 截图工具（文档里的图就是它出的）。

---

## 许可

[MIT](LICENSE) © 2026 刘宏伟

<p align="center"><sub>如果这个工具帮你腾出了几 GB，点个 ⭐ 就是最好的支持。</sub></p>
