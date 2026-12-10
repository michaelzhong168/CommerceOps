# CommerceOps

CommerceOps 是跨境电商运营工作区。首个实施单元支持在本地导入 Amazon US 每日经营 CSV、运行经营巡检，并查看和下载带数据依据的报告。

## macOS 桌面版

适用于 Apple Silicon Mac，系统版本为 macOS 15 或更新。解压 `CommerceOps-2.1.5-macOS-arm64.zip` 后，双击打开 `CommerceOps.app`。应用可直接使用内置合成样例，也可直接导入 Amazon US Seller Central 的英文按日销售与流量 CSV，或导入已有的自定义日汇总。巡检报告会展示销售额下降日期、订单量或订单项数的变化，以及数量与平均每笔或每项销售额各自的贡献。可用系统保存面板导出 Markdown。

桌面工作区保存在 `~/Library/Application Support/CommerceOps/workspace.sqlite3`。可从菜单「文件 → 打开数据目录」查看。桌面版和项目内的开发工作区各自保存数据。

在安装了 Xcode、Bun 和 uv 的 Apple Silicon Mac 上执行：

```sh
apps/desktop/build.sh
python3 apps/desktop/tests/packaged_workspace.py dist/desktop/CommerceOps-2.1.5-macOS-arm64.zip
```

构建产物位于 `dist/desktop/`。当前构建使用本地临时签名。向其他用户公开发行还需要 Developer ID 签名、公证和发行渠道。

## 本地知识库

在「知识库」选择数据集，导入 UTF-8 的 TXT 或 Markdown 资料。桌面版随包提供本地语义模型，后台完成索引后可按关键词或问题检索。结果附文件名和原文行号，可直接打开出处。[知识库用法与评测](docs/knowledge-retrieval.md)

## 连接 Agent

桌面版随包提供本地只读 MCP。通过指定一个数据集，兼容 MCP 的应用可读取经营指标、每日明细和最新巡检报告。接入参数及工具契约见 [MCP 配置文档](docs/mcp-tools.md)。

## 本地启动 Web 版

需要 macOS 或 Linux、Python 3.13+、uv 和 Bun。

```sh
cd apps/web
bun install --frozen-lockfile
bun run build
cd ../../backend
uv sync --locked
uv run --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8765
```

打开 [经营工作台](http://127.0.0.1:8765)。可直接使用已内置的合成样例，或从「数据导入」下载样例 CSV，导入自己的数据后在「巡检任务」选择数据集。完成后打开报告并下载 Markdown。

经营数据、任务及报告存放在项目根目录的 `.commerceops/workspace.sqlite3`。可通过 `COMMERCEOPS_DB` 指定另一个本地数据库。服务以单进程、回环地址运行。OpenAPI 在 [接口文档](http://127.0.0.1:8765/docs) 可查看。

## 验证

在 `backend` 中运行 `uv run --no-sync pytest`、`uv run --no-sync mypy app` 和 `uv run --no-sync ruff check`。
在 `apps/web` 中运行 `bun run lint`、`bun run typecheck`、`bun run build`、`bunx playwright install chromium` 和 `bun run test:e2e`。端到端测试使用独立临时数据库。也可用 `COMMERCEOPS_CHROMIUM` 指定本机 Chrome 可执行文件。

## 工程文档

- [开发总纲](PROJECT_PLAN.md)
- [架构总纲](ARCHITECTURE.md)
- [经营巡检接口与业务口径](docs/inspection-contract.md)
- [Open Artifacts 设计画布源文件](artifacts/commerceops-亚马逊经营工作台/project/)
