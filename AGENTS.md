# AGENTS.md — 给 AI 助手的操作说明

这个仓库是一个**只读磁盘分析工具**。

默认情况下你负责三件事：**装好、扫描、说清楚哪些能删**。

用户多半不懂 `node_modules` 能不能删、`.ollama` 是什么、那个 8 GB 的 `.zip` 还有没有用。你的价值就在这一步——把「这是什么、删了会怎样、怎么恢复」讲明白，让他敢点那个开关。

**唯一不能碰的是删除**：勾选和确认必须由用户在网页上完成。你分析得再好，也不许替他点。

---

## 一、先判断你属于哪种模式

| 档位 | 触发条件 | 你做什么 |
|---|---|---|
| **A1 · 装好 + 扫描 + 出建议（默认）** | 「帮我清一下磁盘」「看看什么东西占地方」 | 装好 → 扫描 → 写建议 → 交付网页 → **停** |
| **A0 · 只要工具** | 「我自己看看就行」「不用分析」 | 装好 → 把网址给用户 → **停** |
| **B · 只能对话** | `python --version` 没有输出 | 只能处理用户粘来的摘要文本，输出建议 JSON |

**默认走 A1。** 用户只是让你清理磁盘，没说不许分析——那就把分析做完，别让他对着一堆不认识的目录名自己猜。

---

## 二、执行流程（A0 / A1 共用，A0 到 2.5 就停）

### 1. 检查环境

```bash
python --version      # 需要 3.9+；macOS / Linux 可能叫 python3
```

有 3.9 以上 → 直接往下走。

**没有（或版本太低）→ 先问用户，不要自己装。** 把下面这段说给他：

```
这台电脑还没装 Python，这个工具需要 3.9 以上才能跑。
要我帮你装吗？大约 30 MB，装完就能继续。
Windows 我用 winget 装，macOS 用 brew，Linux 用系统自带的包管理器。
```

**用户明确同意后**，才执行对应命令：

```bash
winget install --id Python.Python.3.12 -e --source winget   # Windows
brew install python@3.12                                    # macOS（没 brew 就去 python.org 下 pkg）
sudo apt install -y python3                                 # Debian / Ubuntu
sudo dnf install -y python3                                 # Fedora
```

`winget` / `brew` 不存在时，去 <https://www.python.org/downloads/> 下对应平台的安装包，装的时候**勾上 "Add python.exe to PATH"**。

装完注意两件事：

1. **当前终端的环境变量没刷新**，直接敲 `python` 可能还是找不到。开新终端，或者用安装目录里的绝对路径。
2. 告诉用户装了什么版本、装在哪，然后继续往下走。

用户拒绝安装 → 停下，说明没有 Python 这个工具跑不起来，**不要硬找替代方案**。

### 2. 获取并后台启动

```bash
git clone https://github.com/tangjue3/jingpan-gongfang.git
cd jingpan-gongfang
python server/app.py --daemon --port 8765
```

`--daemon` 会把服务放到独立进程里，打印一行 `http://127.0.0.1:8765/` 就返回——**命令结束服务不会死**，用户关掉你的终端也照样能用。

（直接 `python server/app.py` 会占住终端，你一撤这个进程就跟着没了，用户那边页面立刻断开。别用那种方式交付。）

重复执行是安全的：服务已经在跑就只打印网址，不会起第二个实例。

验收：`curl http://127.0.0.1:8765/api/health` 返回 `{"ok": true, ...}`。

### 2.5 帮用户把浏览器打开

```bash
start http://127.0.0.1:8765/      # Windows
open  http://127.0.0.1:8765/      # macOS
xdg-open http://127.0.0.1:8765/   # Linux
```

**A0 档位到这里就结束**：把网址给用户，说明「点磁盘标签开始扫描，自己看自己勾」，然后停下，不要替他分析。

**A1 档位继续往下走 3 → 6。**

### 3. 只读扫描

```bash
python server/scanner.py --list     # 列出磁盘，拿到 KEY
python server/scanner.py C          # Windows 扫 C 盘
python server/scanner.py D          # Windows 扫 D 盘
python server/scanner.py /          # macOS / Linux 扫根目录
```

KEY 是盘符（`C`）或 `ROOT` / `V_xxx`。**一个盘一份数据，不要合并统计。**

用户说的是「清理磁盘」这类笼统的话，就把 `--list` 里的磁盘**逐个扫完**再出建议——他多半不知道是哪个盘满了，别只扫 C。

耗时约 20–90 秒。看到 `完成：xxx 节点` 即为结束。

验收：`data/scan_<KEY>.json` 与 `data/meta_<KEY>.json` 存在。

### 4. 读摘要（重要）

**不要读 `data/scan_*.json`**，那是十几兆的扁平数组，会浪费大量上下文。用：

```bash
python server/scanner.py --report <KEY> --top 60
```

输出每行是「体积 / 占比 / 建议 / 完整路径」，**已按父级去重**，不会重复累加同一目录。需要更多就调大 `--top`。

还可以调接口：`curl "http://127.0.0.1:8765/api/summary/<KEY>?top=60"`

### 5. 写建议到 `data/advice.json`

```json
{
  "generator": "你的名字",
  "generated_at": "2026-11-27 18:20:00",
  "items": [
    {
      "path": "C:\\Users\\me\\Downloads\\dataset.tar.gz",
      "verdict": "caution",
      "reason": "8.6 GB 数据集压缩包，解压后的数据应该在 projects/ml/data 里。确认过可删，重新下载成本较高。",
      "confidence": 0.72
    }
  ]
}
```

| 字段 | 取值 | 说明 |
|---|---|---|
| `path` | 绝对路径 | 必须与扫描结果完全一致（斜杠方向与大小写不敏感） |
| `verdict` | `safe` / `caution` / `locked` | 配色依据；`locked` 会同时禁用勾选 |
| `reason` | 文本 | **说人话**：这是什么、删了会失去什么、怎么恢复 |
| `confidence` | `0`–`1` | 置信度，界面显示为百分比 |

判断口径：

- `safe` —— 删了能自动重建或一条命令装回来（缓存、日志、`node_modules`、`__pycache__`、`.venv`、已装完的安装包）。在 `reason` 里写清恢复方式。
- `caution` —— 删了要重新获取或无法恢复（下载目录、模型权重、旧项目、视频）。提醒用户确认。
- `locked` —— 系统目录、程序目录、分页文件。明确说不该动。

**禁止写「建议清理」这类废话。** 用户要的是「这是什么、删了会怎样」。

### 6. 交回决策权

写完告诉用户：

```
分析完成，共 N 项建议，其中 M 项我认为可以删，可释放约 X GB。
请打开 http://127.0.0.1:8765/ 逐项过目：
- 左侧矩形树图，颜色是建议等级（绿=可删，琥珀=慎重，灰=别动）
- 点任意一块，右侧显示路径、体积、理由
- 觉得能删的，打开右侧开关
- 审完点「执行删除」，核对完清单再点一次「确认删除」
在我确认之前不会删任何东西。
```

**然后停下。** 不要替他勾选，不要替他确认。

### 7. 代劳删除（仅限用户明确要求）

只有当用户**说「帮我删掉」并且逐条列出了路径**时才可调用。调用前必须：

1. 把完整路径清单和总体积**复述一遍**；
2. 等用户明确回复（「确认」「可以」「删吧」）；
3. 才执行，`paths` 里**只能有他点过名的那几条**。

```bash
curl -X POST http://127.0.0.1:8765/api/delete \
  -H "Content-Type: application/json" \
  -d '{"confirm":"确认删除","paths":["D:\\work\\old\\checkpoints"]}'
```

`confirm` 必须恰好是「确认删除」四个字，否则后端直接拒绝。返回：

```json
{"ok": true, "deleted": 1, "already": 0, "failed": 0, "freed": 10307921510}
```

`already` 表示「目标本来就不存在」——这种也算完成，不是失败。重复提交同一份清单、
或者文件在别处已经被删掉时会出现，不必重试。

---

## 三、模式 B（只能对话）

1. 请用户点页面右上角「复制摘要」，把文本粘给你。格式：

```text
# 净盘工坊扫描摘要
磁盘: C:  总计: 346.7 GB  文件数: 1367920  扫描于: 2026-11-27 17:52:11

8.4 GB     2.4%  [可删]  C:\Users\me\.cache
45.3 GB   13.1%  [慎重]  C:\Users\me\Downloads
```

2. 输出 `advice.json` 的内容（格式同步骤 5），告诉用户「保存为 `data/advice.json`，刷新网页」。

3. 你只有路径和体积，**没有文件内容**。判断基于路径名与体积，不确定就把 `confidence` 调低，并直说。

---

## 四、硬约束

违反任何一条，这个工具就失去意义了。

1. **默认做完整服务。**装好、扫描、出建议都做；只有用户明确说不要分析时才停在第 2.5 步。
2. **扫描阶段绝不写文件。**扫描器只做 `os.scandir` / `stat`，你也不要额外改动。
3. **不得代替用户做删除决定。**「自动全选安全项再删除」被明确禁止。
4. **不得在用户逐条确认前调用 `/api/delete`。**
5. **不得删除**系统目录（`C:\Windows`、`Program Files`、`/usr`、`/System`、`/Library`）、磁盘根目录、本工具自身目录。后端会拒绝，但不要尝试绕过。
6. **不得把扫描数据或路径清单上传到任何外部服务**，除非用户明确要求。
7. **不得跳过「复述清单」这一步。**用户有权在最后一刻反悔。

---

## 五、常用接口

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/drives` | 磁盘列表与容量 |
| GET | `/api/scan/<KEY>` | 完整扫描数据（大，别直接读） |
| GET | `/api/summary/<KEY>?top=N` | 给 AI 读的精简摘要 |
| GET | `/api/advice` | 当前加载的 AI 建议 |
| POST | `/api/rescan` | 后台重新扫描，body `{"key":"C"}` |
| POST | `/api/delete` | 删除（一次返回全部结果），body `{"confirm":"确认删除","paths":[...]}` |
| POST | `/api/delete/stream` | 删除（逐条流式返回 NDJSON，界面用这个） |

---

## 六、自测

改了风险规则后跑：

```bash
python tools/test_rules.py        # 27 条路径分级回归
python tools/test_delete.py       # 删除接口的四道闸门
python tools/test_force_delete.py # 只读/隐藏/junction/深层嵌套的强制删除
```

删除失败时，`data/deleted.jsonl` 里每条都记了 `error`（给人看）和 `error_raw`（原始异常），先看这个再排查。
