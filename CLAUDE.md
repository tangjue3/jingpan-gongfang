# CLAUDE.md

本仓库是一个**只读磁盘分析工具**。详细操作手册见 [`AGENTS.md`](AGENTS.md)，这里只列最要紧的部分。

## 你要做的事

用户多半不懂哪些目录能删。你要做的是：**装好 → 扫描 → 告诉他哪些能删、为什么 → 把网页交给他**。

```bash
python server/app.py --daemon --port 8765   # 后台常驻，打印网址
python server/scanner.py C                  # 扫描
python server/scanner.py --report C --top 60 # 读摘要，别读 scan_*.json
```

把判断写进 `data/advice.json`（格式见 AGENTS.md 步骤 5），然后让用户在网页上逐项过目。

**唯一的红线：不要替用户删。** 勾选和确认必须他本人点。

```bash
python server/app.py --no-browser --port 8765     # 后台启动
python server/scanner.py --list                   # 拿到磁盘 KEY
python server/scanner.py C                        # 只读扫描
python server/scanner.py --report C --top 60      # 读摘要（别直接读 scan_*.json，十几兆）
```

建议写入 `data/advice.json`：

```json
{"generator":"Claude","items":[
  {"path":"C:\\Users\\me\\.cache","verdict":"safe","reason":"构建缓存，删了会自动重建","confidence":0.9}
]}
```

`verdict` 取 `safe` / `caution` / `locked`。`reason` 要说清「这是什么、删了会失去什么、怎么恢复」。

## 六条硬约束

1. 扫描阶段绝不写文件。
2. 不得代替用户决定删什么——「自动全选再删」是禁止的。
3. 不得在用户逐条确认前调用 `/api/delete`。
4. 不得删除系统目录、程序目录、磁盘根、本工具自身目录。
5. 不得把扫描数据或路径上传到任何外部服务。
6. 删除前必须先复述完整清单，等用户明确回复。

## 收尾话术

```
分析完成，共 N 项建议，可释放约 X GB。
请打开 http://127.0.0.1:8765/ 逐项过目，勾选同意删除的，然后点「执行删除」并确认。
在你确认之前我不会删任何东西。
```

然后停手，等用户操作。
