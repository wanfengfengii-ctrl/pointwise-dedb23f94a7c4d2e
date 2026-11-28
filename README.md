# 双厅口述影像放映提示服务

周末短片展的编辑登记具名口述稿，放映员冻结甲乙两厅的排片并分别预送。厅代理按自己的节目进度模拟开播。值班员凭首次开播回执核对两厅实际用了哪一稿。HTTP 服务仅监听本机回环地址，面向受信本地工作流。音频样例标识随稿本和首执一同查回。

## 回归与演示

需要 Python 3.11 标准库。在项目根目录运行以下命令。控制台物化项目时提供 `check_project.py`。正常套件发现 `tests` 下全部 `test_*.py`，断言失败时命令以非零状态退出。

```sh
python3 -B check_project.py
python3 -B -m unittest tests.test_workflow.WorkflowTests.test_full_day
python3 -B demo_cue_changes.py
```

演示从 `examples/festival.json` 读取短片展输入，在临时目录建立三个独立 SQLite 库，发出实际 HTTP 请求。节目内槽 `[400,700)` 和两个厅的起点 1000、3000 产生 `[1400,1700)` 和 `[3400,3700)`。演示逐项核对预送件和实际开播，经控制端断联、开播回包丢失、厅代理重建、迟到报送和控制端重建，打印窗口、实播与核对结果。测试能指定要延迟送达的请求和要丢弃或替换的响应。各服务重建时重新打开原持久库。

## 手动运行

在项目根目录执行初始化。它只补齐缺失的样例键，重复执行时保留已登记内容。

```sh
python3 -B -m dispatch.control_http init --db control.sqlite3 --samples examples/festival.json
```

在三个终端分别运行 `run.json` 中的厅 A、厅 B 和控制端 argv。其默认示例端口分别为 8111、8112 和 8110。`serve` 在启动时创建所需表。各厅使用不同的数据库，控制端也使用自己的数据库。首次启动厅服务时 `--anchor-ms` 表示锚点上的厅进度，`--anchor-monotonic-ns` 可指定来自同一主机 `time.monotonic_ns()` 的锚点时刻，省略时取首次启动时刻。进程重启后沿用原锚点，重复显式指定时须与原值相符。实时手工开播时按当前厅进度安排场次。固定毫秒剧本用上面的确定性演示复跑。启动、配置或初始化失败会以非零状态退出。

## 公开 HTTP 接口

POST 请求体为 JSON 对象。下面的 `A` 和 `B` 分别表示甲厅和乙厅。响应为 JSON。失败响应含 `error`。

| 服务与接口 | 请求 | 成功结果 |
| --- | --- | --- |
| 控制端 `POST /scripts` | `program`、`cue`、`revision`、`sample`、`duration_ms` | 已固定的完整稿本 |
| 控制端 `POST /screenings` | `screening`、`program`、`halls`、`slots` | 冻结的双厅起点及 `cues` 厅窗 |
| 控制端 `GET /screenings` | 查询参数 `screening` | 已冻结的排片 |
| 控制端 `POST /dispatch` | `screening`、`hall` | `envelope`、`receipt` 和 `state` |
| 控制端 `GET /dispatch` | 查询参数 `screening`、`hall` | 已编制的预送记录 |
| 厅代理 `POST /load` | 预送响应中的整个 `envelope` | 首次加载回执 |
| 厅代理 `GET /load` | 查询参数 `screening` | 本厅的 `envelope` 和加载 `receipt` |
| 厅代理 `POST /start` | `screening`、`cue` | 本厅首次开播的稿号、样例、时点及 `receipt` |
| 厅代理 `GET /start` | 查询参数 `screening`、`cue` | 已有的首次开播结果 |
| 控制端 `POST /receipts` | `screening`、`hall`、`cue`、`revision`、`receipt` | 本厅该提示的首次证据 |
| 控制端 `GET /reports` | 查询参数 `screening` | 按厅、窗口起点、提示标识排序的 `rows` |
| 控制端 `POST /cue-changes` | `request_id`、`screening`、`cue`、`expected_revision`、`new_revision` | `state`、`effective_revision` 及回显五字段 |
| 控制端 `GET /cue-changes` | 查询参数 `request_id` | 已受理请求的同一终局 |

`halls` 是键为 A 和 B 的整数起点对象。`slots` 是非空数组，每项包含唯一的 `cue`、精确的 `revision` 和节目内 `start_ms`、`end_ms`。`halls`、窗口端点和时长均使用整数毫秒。每个厅窗由该厅节目起点加上槽两端得到。相邻窗可相接，重叠、超槽和非法窗口返回 422。稿本缺失返回 404，整场校验完成才持久冻结。重复使用场次号返回 409。登记不合法的时长返回 400，同稿号绑定不同样例或时长返回 409。

预送先保存稳定的厅别件再通过 HTTP 发送。`pending` 表示已编制、加载未确认，POST 失答或收到绑定有误的加载回包时返回 202，可重试同一请求。`confirmed` 的回执含 `load_id`、`delivery_id`、`screening` 和 `hall`。未知场次、未知目标厅或尚无可读件时返回 404。错厅、同号异件及同场次另一件返回 409。同件重投使用同一加载回执。

厅代理按本地时点 `t` 检查 `start_ms ≤ t < end_ms` 且 `t + duration_ms ≤ end_ms`。首次开播前缺件返回 404，窗口不容纳返回 422。已有首次记录时可直接重投 POST 或用 GET 复领。首执含 `receipt_id`、`screening`、`hall`、`cue`、`revision`、`started_ms`，可把整个开播响应直接报送 `POST /receipts`。报送绑定冲突返回 409，相同重报返回原证据；未知场次返回 404。读回的 `pending` 表示尚无有效证据，`confirmed` 同时提供计划稿号、实际稿号和首次证据。

## 临时改稿

`POST /cue-changes` 以 `request_id` 记账。两厅都未实际开播且都已停止目标提示时共同换成新稿，回 200 `applied` 并给出新稿号；任一厅已播旧稿则回 200 `rejected`，两厅沿用此前的生效稿。两厅尚未全部回话时回 202 `pending`，同号重投可续办。同号改参、与当前生效稿不符的预期稿号、同提示在办时的异号请求都回 409；坏参数 400，未知请求、场次、提示或新稿 404，放不进原厅窗的新稿 422，尚未全部确认预送或已知未加载 409。`GET /cue-changes` 只读，可复领同一终局。

开播期内目标提示暂停时，`POST /start` 返回 202 `{"state":"pending"}`，同场其他已加载提示照常开播；取得共同终局后按生效稿的时长检查剩余窗口。冻结排片、原预送、原加载回执与断联开播都保留可查，重投原预送不得把生效稿退回。`GET /reports` 的每一行保留 `planned_revision`，按有效首执给出 `actual_revision` 与 `evidence`。
