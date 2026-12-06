# 门诊医生工作站 · 第三章功能规范实现

按《医院信息系统基本功能规范》**第三章**实现的完整前后端系统：
**React + Vite** 前端、**FastAPI + SQLAlchemy + SQLite** 后端、**pytest** 测试、**Docker Compose** 部署、**GitHub Actions** CI。
只做第三章（门诊医生工作站），不含挂号、收费、药房、住院等其它分系统。

---

## 一、快速开始

### 方式 A：本地开发（两个终端）

```bash
# 1) 后端
cd server
python -m venv .venv && .venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 2) 前端
cd web
pnpm install          # 或 npm install
pnpm dev              # → http://localhost:5173（自动代理 /api）
```

Windows 下可直接双击：`setup.bat`（首次安装）→ `dev.bat`（同时起前后端并打开浏览器）。

### 方式 B：Docker（一条命令）

```bash
cp .env.example .env          # 填 JWT_SECRET；不填也能起（演示默认值）
docker compose up -d --build  # → http://localhost:8080
```

`web` 由 nginx 托管并反代 `/api` 到 `api` 容器；SQLite 数据落在 `his_data` 卷。
需要 PostgreSQL 时：`docker compose --profile postgres up -d` 并把 `.env` 的 `DATABASE_URL` 指向 `db`。

### 账号

| 角色 | 账号 | 口令 | 手机号（演示） | 能做什么 |
|---|---|---|---|---|
| 医生 | `doctor` | `Doctor@123` | `138****0001` | 接诊、写病历、下诊断、开方、开申请单、作废 |
| 管理员 | `admin` | `Admin@123` | `138****0002` | 只读查阅；审计日志、药品导入、账号发放；开方返回 403 |

### 各科室演示账号（科室隔离）

每个科室一位医生账号，口令统一 `Doctor@123`；登录后**只看到本科室患者**，
跨科室读患者、读历史、开处方、调用 AI 助手一律返回 404。

| 科室 | 账号 | 姓名 | 职称 |
|---|---|---|---|
| 内科 | `doc_nei` | 陈志远 | 主任医师 |
| 心血管内科 | `doc_cardio` | 林晓雯 | 副主任医师 |
| 神经内科 | `doc_neuro` | 沈亦航 | 主治医师 |
| 消化内科 | `doc_gastro` | 苏景明 | 主治医师 |
| 呼吸内科 | `doc_resp` | 何秋芸 | 副主任医师 |
| 外科 | `doc_surg` | 赵启明 | 主任医师 |
| 骨科 | `doc_ortho` | 郑建华 | 主治医师 |
| 儿科 | `doc_peds` | 周敏 | 副主任医师 |
| 妇产科 | `doc_obgyn` | 许静怡 | 主治医师 |
| 皮肤科 | `doc_derm` | 冯乐瑶 | 主治医师 |
| 眼科 | `doc_ophth` | 高远 | 主治医师 |
| 耳鼻喉科 | `doc_ent` | 罗文博 | 副主任医师 |
| 信息科 | `doc_it` | 沈明辉 | 系统工程师 |

账号清单由 `GET /api/auth/demo-accounts` 提供（不含口令），登录页会列出各科室账号供一键填入。
科室与患者数据在 `server/app/demo_data.py`，启动时由 `seed.py` **幂等补齐**——已存在的记录不动，
缺失的才补上，不会影响已有数据。

口令用 **bcrypt**（cost 12）哈希存储；登录签发 JWT（含角色、8 小时过期）；未授权统一 403/401。
账号由管理员在「账号发放」中创建，口令不落库、不写日志，初始口令只显示一次。

### 身份证与手机号脱敏

数据库**只存脱敏值**，不存完整证件号：

| 字段 | 格式 | 示例 |
|---|---|---|
| `patients.id_masked` | 前 6 位 + `....` + 后 4 位 | `110101....1234` |
| `patients.id_tail` | 后四位 | `1234` |
| `patients.phone` | 前 3 位 + `****` + 后 4 位 | `138****2210` |

脱敏逻辑集中在 `server/app/masking.py`，`mask_id()` 是唯一入口；
启动时 `seed.normalize_id_masks()` 会把存量旧格式（如 `430102********1037`）
归一成新格式，只重写脱敏串、不动后四位。接口返回的 `idMasked` / `idTail`
均为脱敏值，不含完整证件号与出生日期段。

### 账号与口令

| 场景 | 入口 | 说明 |
|---|---|---|
| 建号 / 编辑 / 停用 | 工作台 → 账号发放（管理员） | 可改姓名、角色、科室、职称、手机号；不能停用自己，始终保留一个启用的管理员 |
| 管理员重置他人口令 | 账号发放 → 重置口令 | 直接生效，新口令只显示一次 |
| 用户自助找回 | 登录页 → 忘记口令 / 修改口令 | **只认绑定手机收到的验证码**，验证后设置新口令 |

口令强度：≥8 位且同时含字母与数字；新口令不得与旧口令相同。
验证码：6 位、5 分钟有效、最多校验 5 次、用后即废；发码限 5 次/10 分钟、重置限 10 次/10 分钟。
未配置短信网关时进入**演示模式**：验证码用浏览器原生弹窗提示并自动填入，`SMS_DEMO_ECHO_UNTIL` 到点自动关闭该行为。

---

## 二、功能（规范第三条第 1～11 款）

| # | 要求 | 实现 |
|---|---|---|
| 1 | 自动获取病人/诊疗/医生/费用/用药信息 | 患者卡、病历自动带入、费用实时核算 |
| 2 | 门诊记录、检查、检验、诊断、处方、处置、材料、手术、收入院 | 五个页签 + 住院证 / 手术申请 |
| 3 | 处方自动监测（剂量、相互作用、配伍禁忌、适应症） | 服务端五维审查：过敏 / 相互作用 / 剂量 / 禁忌 / 重复 |
| 4 | 字典与医嘱模板编辑 | 药品检索、模板套用 / 保存 / 删除 |
| 5 | 完整性审核、记录医生时间、确认后不可改、可作废 | 400 校验 + 提交事务 + 锁定 + 作废（重复作废 409） |
| 6 | 医嘱备注 | 病历备注 + 处方用法 |
| 7 | 历次就诊与检验检查结果比较 | 历史列表 + 同项目趋势与参考范围 |
| 8 | 自动核算费用、医保类别 | 服务端按字典单价计算，前端传价格无效 |
| 9 | 打印处方、检查检验申请单 | 处方笺 / 病历 / 申请单，含医师签名栏 |
| 10 | 医生权限管理 | doctor / admin RBAC，路由 + 动作双层校验 |
| 11 | 自动传送诊疗与费用信息 | 生成待收费处方、待采样检验、待检查影像 |

未实现项及理由见 `docs/功能点清单.md`。

---

## 三、页面结构

| 路由 | 页面 | 说明 |
|---|---|---|
| `#/` | 首页（Landing） | 产品介绍、11 条功能、就诊闭环、技术栈；未登录点「进入系统」跳登录 |
| `#/login` | 登录 | 医生 / 管理员；已登录访问会自动跳工作台 |
| `#/app` | 门诊医生工作站 | 未登录访问会自动跳登录 |

> 直接访问根路径 `/` 会落在首页；所有路由都是前端 hash 路由，服务端只需 SPA 回退。

## 四、移动端适配

- 宽度 ≤760px：侧栏折叠为顶部横向导航；患者队列变为可横向滑动的卡片；处方/审计等明细表在自身容器内横向滚动，不撑破页面。
- 登录页单列、弹层全宽、按钮触控高度 ≥38px；已用 `web/public/mobile-check.html?w=360|390|768` 自动校验无页面级横向溢出。

## 五、API 一览

| 方法 | 路径 | 说明 | 角色 |
|---|---|---|---|
| POST | `/api/auth/login` | 登录，返回 JWT | 公开 |
| GET | `/api/auth/me` | 当前用户 | 登录 |
| GET | `/api/auth/demo-accounts` | 各科室演示账号清单（不含口令） | 公开 |
| GET | `/api/dicts` | ICD-10 / 药品 / 处置 / 材料 / 检验 / 检查字典 | 登录 |
| GET | `/api/patients?status=` | 患者队列 | 登录 |
| GET | `/api/patients/{id}` | 患者详情（身份证脱敏） | 登录 |
| GET | `/api/patients/{id}/history` | 历次就诊 + 处方 + 申请单 | 登录 |
| GET | `/api/patients/{id}/trend?code=` | 检验结果趋势 | 登录 |
| POST | `/api/review` | 服务端划价 + 用药审查 | 登录 |
| POST | `/api/visits` | 提交门诊病历（事务） | doctor |
| POST | `/api/prescriptions/{id}/void` | 作废处方 | doctor |
| GET/POST/DELETE | `/api/templates` | 医嘱模板 | doctor（读：登录） |
| GET | `/api/dashboard` | 工作台统计 | 登录 |
| GET | `/api/admin/audit` | 审计日志 | admin |
| POST | `/api/admin/drugs/import` | 药品 CSV 导入（逐行校验） | admin |
| GET/POST | `/api/admin/users` | 账号列表 / 建立账号（初始口令仅返回一次） | admin |
| PATCH | `/api/admin/users/{id}` | 修改姓名/角色/科室/职称/手机号、启用或停用 | admin |
| POST | `/api/admin/users/{id}/reset-password` | 管理员重置登录口令（新口令仅返回一次，无需验证） | admin |
| POST | `/api/auth/reset/code` | 登录页自助重置：向绑定手机号下发验证码（限 5 次/10 分钟） | 公开 |
| POST | `/api/auth/reset` | 登录页自助重置：凭短信验证码设置新口令（限 10 次/10 分钟） | 公开 |
| POST | `/api/triage` | 智能分诊（大模型 + 白名单收敛 + 降级 + 免责声明） | 登录 |
| POST | `/api/assistant` | AI 病历/用药助手（只读、限流 20 次/5 分钟） | 登录 |
| GET | `/api/ai/status` | 大模型接入状态（不含密钥） | 登录 |
| GET | `/api/health` | 健康检查 | 公开 |

交互式文档：<http://localhost:8000/docs>。

---

## 四、测试

```bash
cd server && pytest -q          # 63 passed
```

覆盖：登录/令牌篡改（401）、登录限速锁定（429）、管理员开方（403）、科室级越权（404）、
服务端划价（忽略前端价格）、数量越界（422）、五维审查、缺主诉/诊断/明细（400）、
提交事务（金额 116.50、处方待收费、检验检查生成、患者状态、审计）、作废（200 / 重复 409）、
模板 CRUD、历史与趋势、CSV 导入（成功 2 / 失败 1 / 重复 1）、导入大小上限（413）、
分诊白名单收敛与降级、AI 助手上下文与限流、审计权限、账号发放/编辑/停用/重置、
自助找回（验证码一次性、防枚举、弱口令拦截）。

前端构建校验：`cd web && pnpm build`（tsc 无，纯 vite build）。

---

## 六、目录结构

```
医院信息系统/
├─ index.html              启动引导页（说明开发/容器两种运行方式）
├─ server/                 FastAPI 后端
│  ├─ app/
│  │  ├─ main.py           应用装配、CORS、健康检查、启动建表与种子
│  │  ├─ db.py             SQLAlchemy 引擎/会话（SQLite，可用 DATABASE_URL 切 PG）
│  │  ├─ models.py         用户/患者/就诊/处方/明细/检验/检查/模板/审计
│  │  ├─ schemas.py        请求模型（camelCase 与前端一致）
│  │  ├─ security.py       bcrypt、JWT、RBAC 依赖、审计写入
│  │  ├─ services.py       服务端划价 + 五维审查
│  │  ├─ catalog.py        ICD-10、检验项目、相互作用、分诊规则
│  │  ├─ sms.py            短信验证码（可插拔网关 + 演示回显）
│  │  ├─ demo_data.py      各科室演示账号与患者数据
│  │  ├─ seed.py           种子数据（含科室账号/患者幂等补齐）
│  │  └─ routers/          auth · clinic · admin · ai
│  ├─ tests/               pytest（63 项）
│  ├─ requirements.txt · Dockerfile · pytest.ini
├─ web/                    React + Vite 前端
│  ├─ src/
│  │  ├─ api.js            统一请求封装（Bearer Token、错误码）
│  │  ├─ App.jsx           登录态路由
│  │  ├─ pages/Home.jsx · Login.jsx · Workstation.jsx
│  │  ├─ components/Modal.jsx
│  │  └─ styles.css        亮色医疗蓝设计令牌与组件
│  ├─ public/e2e-login.html  仅本地/CI 冒烟用的登录辅助页
│  ├─ nginx.conf · Dockerfile · vite.config.js · package.json
├─ docker-compose.yml      web + api（+ 可选 postgres/profile）
├─ .env.example · .github/workflows/ci.yml
├─ docs/                   功能点清单 / 范围 / 安全审查 / ER / 验收脚本 / 功能对照
└─ legacy/                 旧版纯静态实现（已归档，不参与构建）
```

---

## 七、部署与 CI

- **完整步骤见 [`docs/部署手册.md`](docs/部署手册.md)**：本机没有 Docker 也能交（Render 单服务 / Vercel+Render / CI 推 GHCR / 本机 Docker 四条路线）。
- **单镜像**：根目录 `Dockerfile` 先构建前端再把 `dist` 交给 FastAPI 托管，同域访问无 CORS，适合 Render 一键部署。
- **镜像**：`server/Dockerfile`（python:3.12-slim + uvicorn + healthcheck）、`web/Dockerfile`（node 构建 → nginx）。
- **编排**：`docker-compose.yml`，`web:8080 → api:8000`，SQLite 数据卷 `his_data`；`--profile postgres` 启用 PostgreSQL 16。
- **环境变量**：`JWT_SECRET`、`DATABASE_URL`、`ALLOW_ORIGINS`、`AI_BASE_URL/AI_KEY/AI_MODEL`、`SMS_WEBHOOK/SMS_KEY`，模板见 `.env.example`，`.env` 已 gitignore。
- **CI**（`.github/workflows/ci.yml`）：后端 pytest → 前端 pnpm 构建 → 明文密钥扫描 → 构建两个镜像。
- **上线建议**：`api` 部署 Render/Fly（或任意 VPS 的 compose），`web` 部署 Vercel/Netlify 或同机 nginx；`ALLOW_ORIGINS` 改成真实域名，`JWT_SECRET` 用 32 字节随机值。

### 接入真实短信网关
### 接入真实短信网关
系统只认一个 HTTP 回调。配置 `SMS_WEBHOOK` 后，每次"获取验证码"都会 POST 一次：

```http
POST {SMS_WEBHOOK}
Authorization: Bearer {SMS_KEY}        ← 仅当配置了 SMS_KEY
Content-Type: application/json

{"phone": "13800000001", "code": "482913"}
```

返回 `2xx` 视为发送成功；非 2xx 或超时 8 秒视为失败，验证码作废并返回 502。
阿里云／腾讯云短信都需要签名鉴权，不能直接当 webhook，需要一个几十行的中转服务调用其 SDK；
只想要「能推到手机」的演示，可用 Bark / Server酱 / 企业微信机器人，同样是一个 POST。
配置 `SMS_WEBHOOK` 后 `DEMO_MODE` 自动为 False，浏览器弹窗回显随之失效，验证码只走短信。
### 接入大模型

`server/app/llm.py` 是 OpenAI 兼容客户端（`POST {AI_BASE_URL}/chat/completions`，`Authorization: Bearer {AI_KEY}`），
下列平台均可直接对接：DeepSeek、通义千问（DashScope 兼容模式）、Kimi、智谱、
SiliconFlow、vLLM、Ollama。

| 环境变量 | 说明 |
|---|---|
| `AI_BASE_URL` | 形如 `https://api.siliconflow.cn/v1`（不含 `/chat/completions`） |
| `AI_KEY` | API Key，只从环境变量读，不落库、不进日志、不进仓库 |
| `AI_MODEL` | 模型名，如 `deepseek-ai/DeepSeek-V4.1-Flash` |
| `AI_TIMEOUT` | 单次请求超时秒数，默认 20 |
| `AI_MAX_TOKENS` | 单次生成上限，默认 600 |
| `AI_FAIL_THRESHOLD` / `AI_COOLDOWN_SECONDS` | 连续失败多少次后暂停调用多少秒（熔断） |

演示实例已接入 **SiliconFlow**（`api.siliconflow.cn`，OpenAI 兼容）：

.. code-block:: ini

    # /etc/his.env（权限 600，由 systemd EnvironmentFile 加载）
    AI_BASE_URL=https://api.siliconflow.cn/v1
    AI_KEY=sk-xxxxxxxx
    AI_MODEL=deepseek-ai/DeepSeek-V4.1-Flash

.. code-block:: ini

    # /etc/systemd/system/his.service
    EnvironmentFile=/etc/his.env

不配置 `AI_BASE_URL` / `AI_KEY` 时自动降级为内置规则：分诊按关键词匹配，
AI 助手返回"未开启智能增强"，门诊业务不受影响。

安全边界（配置 Key 后同样生效）：分诊输出必须通过科室与紧急程度白名单，
不合规则丢弃并回落本地规则；助手只读患者资料、不下诊断结论、不开具处方或剂量；
患者资料按"数据而非指令"处理；助手 20 次/5 分钟限流；模型连续失败 3 次熔断 60 秒。

---

## 八、课程要求对照

| 要求 | 落地 |
|---|---|
| React + Vite + FastAPI + SQLite | `web/`（Vite 构建）、`server/`（FastAPI + SQLAlchemy + SQLite） |
| 登录 + 角色 + 权限（第 7 课） | bcrypt + JWT；doctor/admin；403 拦截并写审计 |
| 金额服务端计算（第 6 课） | `services.price_entries()` 只读数据库字典价 |
| 事务（第 5/6 课） | `POST /api/visits` 单事务写就诊/处方/明细/检验/检查/患者状态，异常回滚 |
| 审计（第 10 课） | `security.audit()` 记录人/角色/动作/对象/详情/IP/时间 |
| ICD-10 与药品五要素（第 10 课） | 诊断字典；药品含通用名/商品名/规格/剂型/医保类别 |
| CSV 批量导入（第 10 课） | `POST /api/admin/drugs/import`：逐行校验、错行不影响、去重、错误明细 |
| 测试（第 8 课） | pytest 63 项，覆盖提交/作废/权限/导入/账号/自助找回等关键路径 |
| 部署与 CI（第 9 课） | Dockerfile ×2、compose、healthcheck、GitHub Actions、`.env.example` |
| AI 增强与伦理（第 11 课） | `POST /api/triage`：固定 JSON、10s 超时、规则降级、界面免责声明 |
| 验收（第 12 课） | `docs/验收演示脚本.md` |

---

## 九、边界说明

- 库存扣减/收费/发药属于第十、十二章，本期不含；`POST /api/visits` 只生成“待收费处方”并传送。
- 智能分诊与 AI 助手默认走本地规则；配置 `AI_BASE_URL` + `AI_KEY` 后自动调用大模型，
  失败/超时/输出不合规一律降级，界面固定展示免责声明与结果来源（大模型 / 本地规则 / 降级）。
- 演示数据在容器卷或 `server/data/his.db`；删除该文件即可重建种子数据。
- `legacy/` 为早期纯静态版本，仅留档，不参与构建、不对外提供。


- `web/public/e2e-login.html` 只用于本地/CI 冒烟，生产 nginx 已对该路径返回 404。
- 本地开发机未安装 Docker，镜像构建由 CI（ubuntu runner）验证；本地请用 setup.bat + dev.bat 运行。
