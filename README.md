# 海洋环境监测数据分析系统

海洋学家、监测工程师和数据分析师共同管理海洋监测站点，记录水质与生物多样性数据，分析生态环境变化趋势后按监测周期编制评估报告。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 站点登记 | `station_register` | 监测站点 | 站点编号、站点名称、所属海域 |
| 水质监测 | `water_quality` | 水质数据 | 监测站点、水温读数、盐度读数 |
| 浮游生物调查 | `plankton_survey` | 浮游生物记录 | 调查站点、网具型号、采样深度 |
| 底栖生物调查 | `benthos_survey` | 底栖生物记录 | 调查站点、底质类型、采样工具 |
| 沉积物分析 | `sediment_analysis` | 沉积物样品 | 采样站点、采样深度、粒度组成 |
| 营养盐监测 | `nutrient_monitor` | 营养盐数据 | 监测站点、硝酸盐浓度、磷酸盐浓度 |
| 赤潮预警 | `red_tide_alert` | 赤潮记录 | 发生海域、优势藻种、藻密度 |
| 海气观测 | `meteorological_obs` | 气象数据 | 观测站点、风速读数、风向数据 |
| 海流测量 | `current_measure` | 海流数据 | 测量站点、流速数据、流向数据 |
| 生物多样性评估 | `biodiversity_index` | 评估记录 | 评估区域、Shannon指数、Simpson指数 |
| 污染源排查 | `pollution_source` | 排查记录 | 排查区域、污染类型、疑似来源 |
| 栖息地制图 | `habitat_map` | 栖息地图层 | 图层名称、覆盖海域、底质类型 |
| 设备部署 | `equipment_deploy` | 设备记录 | 设备编号、设备类型、部署站点 |
| 数据校准 | `data_calibration` | 校准记录 | 仪器编号、校准项目、标准值 |
| 调查航次 | `research_voyage` | 航次档案 | 航次编号、调查海域、起始日期、结束日期、日期状态、日期原文 |
| 模型模拟 | `model_simulation` | 模拟记录 | 模拟主题、模型类型、输入参数 |
| 评价报告 | `assessment_report` | 报告档案 | 报告标题、监测周期、评价海域、引用航次 |
| 协作单位 | `cooperation_unit` | 协作档案 | 单位名称、协作内容、协作周期 |

## 航次日期与报告选材

调查航次原来把起止日期写在一个文本框里，同一范围可能有多种写法。现在：

- 存量记录启动时幂等迁移为明确的 `起始日期` / `结束日期`，原文本保留在 `日期原文`；
  无法确认到具体日的记录（如「2026年6月上旬」）标为 `日期状态=待核`，起止日留空。
- 新录入只接受两个具体日期（`YYYY-MM-DD`），结束日不得早于起始日；
  `起止日期` 仅作为兼容旧客户端的只读展示字段。
- 航次完成时写入结案交接记录，每个航次身份（按航次编号归一）最多一份有效结案；
  重复完成/重发只追加受理回执，不产生第二份有效结案，历史回执始终可查。
- 旧格式提交后切到新版页面重发时，动作响应会回传上一笔的 `受理回执`、
  `已受理`、`需补日期`，值班员据此继续编报或补录日期。
- 评价报告按 `监测周期` 选用结案材料：周期按自然月展开成闭区间
  （`2026-06~2026-08` → `2026-06-01~2026-08-31`），边界日期不会掉出筛选；
  只读取日期已确认的结案，待核结案单列且不可选。
- 报告保存的是结案快照（含原航次引用与日期原文），已发布报告回查时仍能看到
  它原来引用的航次。

相关接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/research_voyage/migrate-dates` | 幂等迁移存量航次日期 |
| GET | `/api/research_voyage/{id}/closures` | 某航次的有效结案、历史与回执 |
| GET | `/api/closures?period=2026-06~2026-08` | 按报告周期列出结案材料 |
| GET | `/api/closures/receipts?voyage_no=...` | 受理回执（含被归并历史） |
| GET | `/api/assessment_report/{id}/materials` | 报告可用结案材料（已确认/待核） |

动作请求体可带 `values`：完成航次用 `{"起始日期": "...", "结束日期": "..."}`，
选用材料用 `{"closure_ids": [1, 2], "监测周期": "2026-06~2026-08"}`。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`，用于承载各模块业务逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
