# MindJury（多模型 AI 陪审团）

**零第三方依赖、纯 Python 3 标准库实现的多模型并行 AI 陪审团工具与 Agent Skill**：一键并行召集 4–7 位不同厂商的旗舰大模型背靠背盲评、匿名二轮交叉互撕，并自动生成离线单文件出版级 HTML 决策报告。

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/%E4%BE%9D%E8%B5%96-%E9%9B%B6%E7%AC%AC%E4%B8%89%E6%96%B9%E4%BE%9D%E8%B5%96-166534)](#为什么再做一个-llm-council)
[![License: MIT](https://img.shields.io/badge/license-MIT-9A3412)](LICENSE)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-Claude%20%7C%20Codex%20%7C%20Cursor%20%7C%20OpenCode-1C1917)](SKILL.md)

[English Documentation](README.md) · [Gitee 国内镜像](https://gitee.com/zhulielie_admin/MindJury) · [在线查看静态 Demo 报告 (`examples/demo/report.html`)](examples/demo/report.html) · [通用 Skill 定义 (`SKILL.md`)](SKILL.md)

---

## 决策报告效果图

每次运行都会自动产出离线单文件 `report.html`（暖纸出版排版、左侧吸顶目录、到席统计、全席位原始发言标签切换、原生支持打印/存 PDF）；配合主持人综合文件 `--synthesis synthesis.json`（由 Agent 按 [`SKILL.md`](SKILL.md) 第 4 步自动提炼或手工编写），即可一键呈现最终裁决、全票共识、评分进度条对比表、独到盲区高亮与可勾选 P0/P1/P2 行动清单：

<table>
  <tr>
    <td width="72%" valign="top">
      <img src="assets/report-preview-desktop.png" alt="MindJury 桌面端 HTML 决策报告预览" />
      <p align="center"><em>桌面端（1280×800）— 吸顶目录、到席状态、最终裁决与全票共识</em></p>
    </td>
    <td width="28%" valign="top">
      <img src="assets/report-preview-mobile.png" alt="MindJury 移动端 HTML 决策报告预览" />
      <p align="center"><em>移动端（390×844）— 0px 横向溢出</em></p>
    </td>
  </tr>
</table>

完整示例位于 [`examples/demo/`](examples/demo/)（议题：*3 人独立 SaaS 在 5,000 DAU 时要不要从 SQLite 迁移到 PostgreSQL？*）。

---

## 为什么再做一个 LLM Council？

社区里已有 `karpathy/llm-council` 等优秀的多模型会诊方案。**MindJury** 专注解决**命令行与编码 Agent 日常高频决策场景**下的 4 个真实痛点：

1. **零第三方依赖（100% Python 3 标准库）** — 无需 `pip install`、无需 Node 后端、无需 Docker、无需常驻 Web 服务，拉下来或安装 Skill 60 秒即跑，跨 Windows / macOS / Linux 开箱即用。
2. **跨平台通用 Agent Skill + 零买 Key 扫码直连 + 三合一适配器** — 同一套 `SKILL.md` 直接适配 **Claude Code、Codex CLI、Cursor、Antigravity、OpenCode、豆包 CLI、腾讯 WorkBuddy CLI**；不想买 API Key？安装 **豆包 CLI（`@bytedance/doubao-cli`）** 或 **腾讯 WorkBuddy / CodeBuddy CLI（`@tencent-ai/codebuddy-code`）** 手机扫码即可直跑，运行 `--init-doubao` 还能自动探测你豆包账号下解锁的多家模型一键生成 `council.json`；同时也支持 **OpenRouter、国内直连 API（DeepSeek / Kimi / 智谱 GLM / 火山方舟豆包）与本地 Ollama**，自带 `--doctor` 体检和未配置席位自动跳过。
3. **外发前默认开启本地 PII 与密钥防泄漏守卫** — 讨论商业决策、法务/专利风险或财务方案时，发往外部云模型前**默认自动拦截**中国大陆 11 位手机号、18 位身份证号、邮箱、`sk-` / `AKIA` / `ghp_` / `AIza` 密钥及私钥头（退出码 `3`）；公司名、客户名、人名可写入 `~/.config/mindjury/pii_terms.txt`（或传 `--extra-forbidden`）一并拦截，仓库内零硬编码任何个人隐私词。
4. **自动生成出版级单文件 HTML 决策报告（`report.html`）** — 告别在终端翻 6 篇长文，每次运行自动产出带席位全文切换、中英文自动适配与打印存 PDF 样式的离线报告；传入 `--synthesis synthesis.json` 后可完整呈现评分矩阵、全票共识、盲区卡片与可勾选行动清单（`localStorage` 持久化）。

---

## 真正的一句话上手（小白不用自己配任何东西）

> **前置条件**：需要一台装有 **Python 3.9+** 的电脑，并在**具备本地执行能力的桌面端 AI 助手**里使用（**腾讯 WorkBuddy 桌面端 / 豆包 CLI / Claude Code / Codex / Cursor / OpenCode / Antigravity**）；手机端纯聊天 App（如手机豆包 App）无法执行本地脚本。

**完全不用懂代码、不用买 API Key、不用自己改配置文件。**
打开你电脑上的桌面端 AI 助手，直接发这一句话：

> **「帮我安装 GitHub 上叫 MindJury 的 skill」**
> （国内若打不开 GitHub，直接说：**「帮我安装 Gitee 上的 MindJury：`https://gitee.com/zhulielie_admin/MindJury`」**）

装完之后会发生什么（全部由 AI 助手替你自动办好）：
1. **电脑上只有 1 套多模型客户端**（例如只装了 WorkBuddy 或只装了豆包）：AI 助手自动后台接通（需要授权时自动弹浏览器点一下确认，全程不碰终端黑框），自动配好旗下 **6 家独立大厂模型**并存进你的专属配置，你直接发问题就能开会。
2. **电脑上装了多套工具**（例如同时有 WorkBuddy + Codex + Claude）：AI 助手只问你 **1 句人话选择题**（用当前宿主旗下 6 家，还是跨工具混编全明星），选完自动帮你存好。
3. **以后随时一句话改配置**：想调阵容不用翻文件，直接对 AI 助手说人话就行：
   - *「以后默认只用 WorkBuddy 旗下 6 家模型」*
   - *「把 Codex 和 Claude 也加进我的 MindJury 阵容」*
   - *「把 Gemini 踢掉，只留 4 个模型」*
   - *「帮我给 MindJury 接上我自己的 DeepSeek / OpenRouter API Key」*
   - *「用 MindJury 帮我评一下：XXX」*

---

## 手动命令行用法（仅给喜欢手配的开发者）

### 1. 克隆仓库或一键安装为 Agent Skill

```bash
# 方式一：直接克隆使用（GitHub 或 Gitee 国内镜像任选）
git clone https://github.com/zhulielie/MindJury.git
# 国内高速镜像：git clone https://gitee.com/zhulielie_admin/MindJury.git
cd MindJury

# 方式二：安装为 Agent Skill（Claude Code / Codex / Cursor / OpenCode / Antigravity）
npx skills add zhulielie/MindJury
```

### 2. 任选一种接入方式，先跑 `--doctor` 体检

- **方案 A · 零买 Key 国内扫码（推荐！豆包 CLI / 腾讯 WorkBuddy CLI）**
  ```bash
  # 豆包 CLI：装完手机豆包扫码，一句命令自动探测账号下的多家大模型并生成 council.json
  npm install -g '@bytedance/doubao-cli' --registry=https://registry.npmjs.org/
  doubao login
  python scripts/council.py --init-doubao
  python scripts/council.py --doctor

  # 腾讯 WorkBuddy CLI（原 CodeBuddy CLI）：一键自动探测旗下 6 家大厂模型并生成 council.json
  npm install -g @tencent-ai/codebuddy-code
  # Windows 免 Node 安装：irm https://www.codebuddy.cn/cli/install.ps1 | iex
  codebuddy
  python scripts/council.py --init-workbuddy
  python scripts/council.py --doctor
  ```
- **方案 B · OpenRouter（1 个 Key 跑通 6 家旗舰模型）**
  ```bash
  export OPENROUTER_API_KEY="sk-or-..."
  python scripts/council.py --config examples/council.openrouter.json --doctor
  ```
- **方案 C · 国内直连官方 API（DeepSeek / Kimi / 智谱 GLM / 火山方舟豆包）**
  ```bash
  export DEEPSEEK_API_KEY="..."
  export MOONSHOT_API_KEY="..."
  export ZHIPU_API_KEY="..."
  export ARK_API_KEY="..."
  python scripts/council.py --config examples/council.cn-direct.json --doctor
  ```
- **方案 D · 本地 CLI 全家桶 + Ollama（零额外买 Key）**
  ```bash
  # 自动检测已安装的 doubao / codebuddy (WorkBuddy) / codex / claude / gemini CLI 与本机 Ollama
  python scripts/council.py --config examples/council.cli-and-ollama.json --doctor
  ```

### 3. 发起首轮并行盲评

```bash
python scripts/council.py \
  --config examples/council.cn-direct.json \
  --prompt "3人小团队做B2B SaaS，目前5000 DAU，应该现在从SQLite迁移到PostgreSQL，还是先优化写入锁？" \
  --out-dir ./runs/sqlite_vs_pg
```

- 未配置 Key/未安装的席位会自动跳过并打印 `[SKIP]`（如需强制全员到齐可加 `--strict`）。
- 结束后直接双击打开 `./runs/sqlite_vs_pg/report.html` 即可阅读。

### 4. 发起二轮匿名交叉辩论（`--debate-from`）

```bash
python scripts/council.py \
  --config examples/council.cn-direct.json \
  --debate-from ./runs/sqlite_vs_pg \
  --prompt "重点互相挑刺：迁移隐性周期 vs 6个月现金流风险。" \
  --out-dir ./runs/sqlite_vs_pg_r2
```

二轮会自动回灌**首轮原始议题**（剥除护栏头并重新通过 PII 守卫校验），随机打乱同行顺序并隐去席位标题中的模型品牌名（统一标为 `Seat 1`、`Seat 2`...，每席截取前 2,500 字符），避免评委脱离原题或受品牌先入为主影响。

### 5. 写入主持人综合结论并重新渲染 HTML 报告

可先参考 [`examples/demo/synthesis.json`](examples/demo/synthesis.json) 的结构编写（或让 Agent 按 `SKILL.md` 自动生成）本轮 `synthesis.json`，再重新渲染完整裁决版报告：

```bash
# 先试跑内置 Demo 示例报告渲染
python scripts/render_report.py \
  --council-dir ./examples/demo \
  --synthesis ./examples/demo/synthesis.json
```

---

## 配置文件自动发现与 3 种适配器

`council.py` 按以下顺序自动发现配置：
1. `--config <路径>`
2. 环境变量 `MINDJURY_CONFIG`（兼容旧名 `MULTI_AI_COUNCIL_CONFIG`）
3. 当前目录 `./council.json`
4. 用户目录 `~/.config/mindjury/council.json`
5. 内置兜底配置（若检测到 `OPENROUTER_API_KEY` 自动走 OpenRouter 6 席，否则自动探测直连 Key + 本地 CLI + Ollama）

| 适配器 | 底层实现 | 适用对象 |
| :--- | :--- | :--- |
| `openai-compat` | 标准库 `urllib.request` 调用 `/chat/completions` | OpenRouter、OpenAI、DeepSeek、Moonshot Kimi、智谱 GLM、火山方舟豆包、硅基流动、Ollama、LM Studio |
| `anthropic` | 标准库 `urllib.request` 调用 `/v1/messages` | Anthropic Claude 官方直连（自动过滤 `thinking` 块） |
| `cli` | `subprocess.Popen(..., shell=False)` 独立空目录隔离执行 | `doubao`（豆包 CLI）、`codebuddy`（腾讯 WorkBuddy CLI）、`codex exec`、`claude -p`、`gemini`、`opencode` 或任意自定义本地 CLI |

---

## 安全与隐私设计

- **默认 PII / 密钥拦截 + 自定义敏感词表**：无需任何配置，默认自动拦截中国大陆手机号、18 位身份证号、邮箱、`sk-` / `AKIA` / `ghp_` / `AIza` 密钥及私钥头（退出码 `3`）；参考 [`examples/pii_terms.example.txt`](examples/pii_terms.example.txt) 创建 `~/.config/mindjury/pii_terms.txt` 或传 `--extra-forbidden` 可进一步拦截真实姓名、公司名、客户名等词条。
- **HTML 报告默认不嵌入提问原文（防转发泄密）**：生成的 `report.html` 默认**不包含** `prompt_sent.txt` 原文，方便直接转发结论给同事或合伙人；如确需折叠附带原文，显式传入 `--include-prompt` 即可。
- **更新检查透明声明**：`--doctor` 全程离线零外连，绝不拖慢体检；仅在真实开会时在后台异步竞速拉取 6 字节 `VERSION` 纯文本（GitHub + Gitee 并发 1 秒超时、24 小时缓存、零用户数据与遥测），随时可用 `--no-update-check` 或 `MINDJURY_NO_UPDATE_CHECK=1` 彻底关闭，也可随时用 `--check-update` 手动检查。
- **防命令注入与沙箱隔离**：`cli` 适配器严格要求 argv 数组并强制 `shell=False`，每次执行均在独立临时空目录中运行，不会触碰你的代码仓库。
- **密钥脱敏日志**：HTTP 报错自动剥离并掩码 Bearer Token、`x-api-key` 与环境变量密钥，绝不写入日志或 `summary.json`。
- **防 XSS 与路径穿越**：HTML 报告生成器对所有 Markdown 与 JSON 内容执行转义，仅允许 `http(s)://` 外链，且仅在目标目录内读取转录文件。

---

## 本地运行单元测试

```bash
python -m unittest discover -s tests -v
```

测试全程在本地使用标准库 Mock HTTP 服务与模拟 CLI 子进程运行，不发起任何真实外部网络请求。

## 开源协议

[MIT License](LICENSE) © 2026 zhulielie
