# 历史会员批量导入与核对报告（闭环一 E2E 夹具）

本仓库是工单 S4-E2E-008 的可独立复现实现：管理员上传一份「历史会员 Excel」，系统做字段映射预览、
提交异步导入任务、按 60 次 × 2 秒的预算轮询任务状态，最后输出一份可下载的核对报告（JSON + CSV）。
报告给出导入/拒绝行数、逐行错误原因、以及六项关键字段的完整度；仓库同时提供一个**完全独立**的完整度
计算脚本，用来证明系统报告里的数字不是自证。

> 数据全部虚构：企业名由固定词池拼装，统一社会信用代码是按 GB 32100 规则生成的假码，手机号是测试序列，
> 邮箱统一落在 `example.com`。仓库内不含任何真实客户、真实个人信息、凭据或本机绝对路径。

## 目录结构

```
project/
├── src/memberspace/            # 被测服务
│   ├── api/admin_import.py     # 五个 HTTP 端点：上传 / 预览 / 建任务 / 查状态 / 下载报告
│   ├── services/               # excel_io / layout / mapping / planning / importer / completeness / reports
│   ├── integrations/           # S2-CRM、S2-IMP 接口桩（生产替换点）
│   ├── models.py               # 五张表：上传、任务、企业、联系人、任务错误明细
│   ├── polling.py              # 轮询契约（60 × 2s，超时即失败）
│   ├── client.py               # E2E 客户端（复用同一份轮询契约）
│   └── main.py                 # create_app() 应用工厂
├── scripts/
│   ├── build_fixture.py        # 数据工厂：两表模板 + 单表扁平变体 + 期望清单
│   ├── completeness_check.py   # 独立完整度计算脚本（不 import 被测包）
│   └── evidence_run.py         # 一键重建 docs/evidence 下全部证据
├── migrations/                 # Alembic 初始迁移（生产 PG16 用）
├── tests/                      # pytest：工厂、映射、布局、E2E、完整度、轮询、鉴权、上传上限/隔离、迁移
├── samples/                    # 两表 + 单表样例、manifest.json（缺失时 pytest 自动重建）
└── docs/evidence/              # pytest 输出、报告样例、独立核算输出、抽样比对、慢任务日志
```

## 运行环境

- Python 3.11+（开发与验收使用 3.11.9）
- 依赖见 `requirements.txt`：FastAPI、SQLAlchemy 2、openpyxl、httpx、pytest、alembic、python-multipart
- 数据库：仓库默认 SQLite（可独立复现的 E2E 夹具）；生产对接 PostgreSQL 16，只需替换 `DATABASE_URL`
  并执行 `alembic upgrade head`

## 快速开始

```bash
python -m pip install -r requirements.txt

# 1) 生成虚构数据（固定种子，可复现）
python scripts/build_fixture.py --out-dir samples

# 2) 启动服务（管理员令牌通过环境变量注入，仓库内不存任何密钥）
#    Windows PowerShell: $env:IMPORT_ADMIN_TOKEN="<本地自定值>"
export IMPORT_ADMIN_TOKEN="<本地自定值>"
uvicorn --factory memberspace.main:create_app --app-dir src

# 3) 跑全量测试（clone 后可直接跑；samples/ 缺失会自动重建，不需要先执行第 1 步）
python -m pytest -q

# 4) 一键重建全部证据（含跑测试）
python scripts/evidence_run.py --out docs/evidence
```

服务起来后 `GET /healthz` 会返回当前轮询参数，可用于确认部署环境是否放宽了默认预算：

```json
{"status": "ok", "admin_auth": "configured", "poll": {"max_attempts": 60, "interval_seconds": 2.0}}
```

## 接口契约

所有 `/admin/import/*` 端点都要求请求头 `X-Admin-Token`，未配置 `IMPORT_ADMIN_TOKEN` 时**一律 503**（`import_admin_token_missing`），且在读取请求体之前就拒绝；`/healthz` 仍返回 200，并用 `admin_auth` 标明 `configured` / `unconfigured`。

| 方法 | 路径 | 作用 | 关键返回 |
| --- | --- | --- | --- |
| POST | `/admin/import/uploads` | 上传 Excel（服务端强制 5 MB 上限，超限 413，且不回显落盘路径），识别布局并解析表头 | `upload_id`、`layout`、`source_sheets[]`、`sha256`、`sheets[]`、`suggested_mapping` |
| POST | `/admin/import/previews` | 字段映射预览（干跑，不落库） | `layout`、`issues[]`、`blocking_issue_count`、`preview`（预测行数）、`sample_rows` |
| POST | `/admin/import/jobs` | 创建导入任务（阻塞项存在时 422） | `job_id`、`status`、`poll.max_attempts`、`poll.interval_seconds` |
| GET | `/admin/import/jobs/{id}` | 轮询任务状态与计数 | `status`、`progress`、`counts`、`failure_reason` |
| GET | `/admin/import/jobs/{id}/report` | 下载核对报告（`?format=json\|csv`） | 报告对象或 CSV 文本；任务未成功时 409 |

任务状态机：`pending → running → succeeded | failed`。`failed` 时 `failure_reason` 记录异常类型与消息，
绝不会停留在 `running` 无限等待（`src/memberspace/services/importer.py` 的异常分支）。

预览与真正导入共用同一份规划逻辑（`src/memberspace/services/planning.py`），所以「预览说有 92 家可导入」
与「任务实际导入 92 家」是同一条代码路径的两个入口，不存在预览与执行口径漂移。

## 数据工厂与构造规则

`scripts/build_fixture.py` 使用固定种子 `20260301` 生成两张工作表：

| 工作表 | 行数 | 说明 |
| --- | --- | --- |
| `企业档案` | 100 | 企业名称、统一社会信用代码、产业方向、会籍档位、所在城市、会员起始日期 |
| `联系人` | 260 | 通过统一社会信用代码挂到企业上，含姓名、手机号、邮箱、是否主联系人 |

100 行企业里故意埋了三类缺陷：

| 缺陷 | 行数 | 构造方式 | 导入结果 |
| --- | --- | --- | --- |
| 信用代码错误 | 5 | 校验位翻错、截断成 17 位、多补一位变 19 位、混入小写字母、混入非法字符 `I` | 整行拒绝 |
| 重复企业 | 3 | 复制一个已出现企业的整行，插到其后 | 整行拒绝，首行胜出 |
| 缺手机号 | 6 | 联系人手机号留空 | 导入成功，但计入完整度扣分 |

所以 100 − 5 − 3 = 92 家导入成功，错误报告恰好 8 行；260 名联系人全部导入，其中 6 人没有手机号。
有缺陷的 8 行企业在 `联系人` 表里不出现，因此不会产生悬空联系人，错误明细也不会被联系人问题淹没。

同一份种子多次生成的内容摘要（`fixture_digest`，对全部单元格值做规范化 JSON 的 SHA-256）恒定，
`tests/test_fixture_factory.py` 用两次生成对比来证明可复现性；不同种子会得到不同摘要。

**布局兼容**：默认模板是两表（`企业档案` + `联系人`），同一个工厂还会输出单表扁平变体
`samples/history_members_flat.xlsx`——企业行在前，联系人行在后并重复企业列。服务端在上传时自动识别
布局（响应里的 `layout: two_sheet | flat`），单表会先按信用代码折叠成逻辑上的企业/联系人两集合，再交给
同一个 `build_plan`（`src/memberspace/services/layout.py`）。两种布局的 92/8/6、8 行错误行号与原因、
0.993243 总体完整度完全一致，由 `tests/test_flat_layout.py` 钉住。

**上传落盘隔离**：文件以服务端 `uuid` 命名（`uploads/{upload_id}.xlsx`），客户端文件名只用 `basename`，
去掉控制字符并截到 120 字符后才入库与回显；写入先落 `*.part` 再 `os.replace` 原子替换，解析失败时
目标文件与临时文件一并清理（`src/memberspace/api/admin_import.py`、`tests/test_upload_security.py`）。

## 完整度口径

六项关键字段按层级分组统计「非空行数 / 应填行数」：

| 层级 | 字段 | 分母 | 实测 |
| --- | --- | --- | --- |
| 企业 | 企业名称、统一社会信用代码、产业方向、会籍档位 | 92 | 92/92 = 1.000000（四项各自） |
| 联系人 | 联系人姓名 | 260 | 260/260 = 1.000000 |
| 联系人 | 联系人手机号 | 260 | 254/260 = 0.976923 |

总体完整度 = Σ非空 / Σ应填 = (92×4 + 260 + 254) / (92×4 + 260×2) = 882 / 888 = **0.993243**，
比率统一保留 6 位小数、四舍五入（`Decimal` + `ROUND_HALF_UP`）。

系统侧（`src/memberspace/services/completeness.py`）用 SQL 聚合算；独立脚本
（`scripts/completeness_check.py`）自己用 openpyxl 读原表、自己实现 GB 32100 校验位、自己重建
「哪些行会被接受」的判定，两边**不共享任何函数**。脚本把逐字段的 `non_empty/total/ratio`、总体比率、
计数、以及 8 行错误明细的 `(工作表, 行号, 原因码)` 全部逐项比对，输出差异清单，差异为 0 时退出码 0，
否则退出码 1。这就是「系统报告值与独立脚本计算值差为 0」的可执行证据。

## 轮询契约与失败语义

- 默认：最多 **60 次**、每次间隔 **2 秒**（`src/memberspace/polling.py`），可通过
  `IMPORT_POLL_MAX_ATTEMPTS` / `IMPORT_POLL_INTERVAL_SECONDS` 或 `Settings` 覆盖；
  `GET /healthz` 会暴露当前生效值。
- 终态为 `succeeded` / `failed`；预算耗尽仍未终态时抛出 `ImportTimeoutError`，消息包含已轮询次数、
  间隔、任务 ID、最后状态与进度，并指向排查方向（S2-IMP 服务或调大预算）。
- 测试里把间隔压到毫秒级以免真等两分钟，但断言「恰好 60 次」「第 60 次后不再 sleep」「消息内容」，
  生产默认值由 `test_production_defaults_are_sixty_attempts_and_two_seconds` 锁定。
- 慢任务只在测试里由 Python 侧注入：`create_app(settings, per_row_delay_seconds=0.003)` 让后台导入
  每行多睡 3 ms，用来把任务拖到轮询预算之外。公开的 HTTP 接口没有任何耗时参数——`JobCreateRequest`
  设置了 `extra="forbid"`，带 `options` / `slowdown_ms_per_row` 的请求一律 422；生产没有该开关。

## 生产对接说明

- **数据库**：生产为 PostgreSQL 16。`DATABASE_URL` 指向 PG 即可，模型只用了通用类型；
  `migrations/` 下是初始迁移，`alembic upgrade head` 建表，`tests/test_migrations.py` 校验迁移结果
  与模型声明一致（表集合、关键列、联系人外键）。
- **S2-CRM**：导入写库走 `src/memberspace/integrations/s2_crm.py` 的 `CrmGateway` 协议，
  仓库内是 `LocalCrmGateway`（SQLite 落库）；生产替换为 HTTP/消息网关实现即可，接口不变。
- **S2-IMP**：任务状态查询走 `JobStatusSource` 协议（`src/memberspace/integrations/s2_imp.py`），
  仓库内是 `LocalJobStatusSource` 直接读任务表；生产替换为 S2-IMP 的查询接口后，轮询契约与错误语义不变。
- **鉴权与多租户**：所有写操作带 `X-Admin-Token`，未配置令牌时 fail-closed（`/admin/import/*` 全部 503，不解析请求体）；每张业务表都有 `org_id` / `site_id`，
  以及 `created_at` / `created_by` / `updated_at` / `deleted_at`（软删除）审计列。
- **存储**：上传文件落在 `IMPORT_STORAGE_DIR/uploads/{upload_id}.xlsx`（uuid 命名，客户端文件名只做展示），库里只存路径与 SHA-256；写入用 `.part` + `os.replace` 原子替换，解析失败不留残片。
- **配置**：全部通过环境变量注入（`src/memberspace/config.py`），仓库不含任何密钥。

## 测试

```bash
python -m pytest -q
```

| 文件 | 覆盖点 |
| --- | --- |
| `tests/test_fixture_factory.py` | 100/260 规模、5 种信用代码缺陷、3 行重复、6 人缺手机号、同种子同摘要、表头与单元格值、Excel 行号口径、样例缺失时自动重建且存在时不重写 |
| `tests/test_validators.py` | GB 32100 校验位、长度/非法字符告警、手机号归一化与非法值、日期多格式、布尔与文本归一化 |
| `tests/test_mapping_preview.py` | 默认映射零阻塞、必填缺失 422、未知字段警告、列缺失阻塞、样本行上限、空文件/坏文件/超限上传 |
| `tests/test_e2e_import.py` | 上传→预览→建任务→轮询→报告全链路：92/8/6 断言、错误行号与原因、CSV/JSON 报告、未完成 409、鉴权 401、404、10 家抽样逐字段比对、独立脚本差为 0 |
| `tests/test_completeness_parity.py` | 独立脚本不 import 被测包、计数与错误行一致、比率 6 位小数、负向对照（改一行即报差异）、CLI 退出码 |
| `tests/test_slow_job_timeout.py` | 默认 60×2s、终态即返回、恰好 60 次后超时、最后不 sleep、真实慢任务超时后仍能成功、卡死状态源被明确报错 |
| `tests/test_auth.py` | 未配置令牌时所有 admin 路由 503（坏 JSON 也不会被解析）、`/healthz` 标 unconfigured；配置令牌后 401/404 行为不变 |
| `tests/test_upload_limits.py` | 5MB+4 字节 → 413 且响应不含服务端路径；恰好 5MB 不被 413 拦截（内容解析失败 400） |
| `tests/test_flat_layout.py` | 单表扁平变体全链路：layout=flat、92/8/6、8 行错误行号与原因、0.993243 与两表完全一致 |
| `tests/test_upload_security.py` | `../../evil.xlsx` 落盘仍在 uploads 下且以 uuid 命名、响应文件名无 `..`；解析失败 `*.part` 与目标均不残留；控制字符与超长名清洗 |
| `tests/test_migrations.py` | 迁移建表与模型一致、可回滚 |

## 证据

`docs/evidence/` 由 `python scripts/evidence_run.py --out docs/evidence` 生成，包含：

| 文件 | 内容 |
| --- | --- |
| `pytest.txt` | 全量 pytest 原始输出 |
| `fixture/history_members.xlsx` / `history_members_flat.xlsx` | 本次证据使用的两表样例与单表扁平样例 |
| `fixture/history_members.manifest.json` | 期望清单（每行应导入/拒绝 + 原因码） |
| `import-report.json` / `import-report.csv` | 系统核对报告样例 |
| `job-status.json` | 上传、预览、任务终态的完整快照 |
| `completeness-check.json` / `.txt` | 独立脚本重算结果与逐项比对 |
| `sample-compare.json` | 10 家抽样企业与源文件逐字段比对 |
| `flat-report.json` | 单表布局的导入结果（与两表一致） |
| `slow-job.txt` | 60 次轮询后超时的真实报文 |

## 已知边界

- 这是可独立复现的 E2E 夹具，不是完整 CRM：没有企业编辑/合并、没有联系人变更历史、没有前端页面。
- SQLite 为单文件库，任务执行用进程内 `ThreadPoolExecutor`；生产应换成外部队列/工作进程。
- 重复判定只按统一社会信用代码「首行胜出」，不做到工商库外呼校验，也不做模糊名称匹配。
- 字段映射是表头别名启发式（`src/memberspace/services/mapping.py`），不做下拉选择 UI；列缺失/未知列
  只报问题，不自动改写用户文件。
- 报告 CSV 只含汇总、六项完整度与错误明细，不逐行导出全部成功企业；需要全量数据请走 S2-CRM。
- 公开接口不接受任何客户端耗时参数（`JobCreateRequest` 拒绝未知字段）；慢任务延迟只在测试与证据脚本里通过
  `create_app(per_row_delay_seconds=...)` 注入，生产不提供该入口。
- 成员关系数据（入会时间等）按字符串日期存储，未引入时区；跨时区场景需在 S2-CRM 侧统一。
