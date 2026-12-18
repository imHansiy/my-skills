---
name: edgeone-auto-register
description: 自动注册腾讯 EdgeOne（edgeone.ai）账号并创建 EdgeOne Makers Models API Key，全流程纯协议实现，无需浏览器。适用于需要新 EdgeOne 账号、新 Makers API Key，或现有 Key 额度耗尽/失效需要自动补号的场景。同时提供官方 zhuque-ai-detect-skill 的无侵入自动补号包装：通过 scripts/zhuque_auto.py 加载未修改的官方朱雀脚本，在缺少 Key、配置无效、401 或额度耗尽时自动注册新号并换用新 Key；官方 skill 可随时更新。
license: AGPL-3.0
compatibility: Python 3.10+ (standard library only). Requires a configured cloudflare_temp_email admin API for disposable mailboxes.
metadata:
  author: rea-workspace
  version: "1.1"
---

# EdgeOne 自动注册 + Makers API Key

一条命令完成：

```text
临时邮箱 → 发验证码 → 收码 → RSA 加密密码 → RegisterCloudForSaaSIntl
→ CheckTokenValid → jumplogin 登录控制台 → 激活 EdgeOne Makers
→ 等待 workspace 就绪 → CreateAigApiKey → 保存账号与 Key
```

全流程直接调用网页使用的 JSON 接口，**不需要浏览器、Playwright 或验证码交互**。也兼容已有 Makers workspace 的账号：在已有 workspace 下直接创建新 Key。

## 环境要求

- Python 3.10+，仅标准库。
- 临时邮箱（cloudflare_temp_email）admin 配置，放在环境变量或项目根 `.env`：

```dotenv
CFTEMP_BASE_URL=https://mail.example.com
CFTEMP_ADMIN_AUTH=admin-password
CFTEMP_SITE_PASSWORD=            # 可选，站点启用 x-custom-auth 时
# EDGEONE_ENV_FILE=/path/.env    # 可选，指定 .env 路径
# EDGEONE_ACCOUNTS_FILE=...      # 可选，指定账号文件路径
```

缺少 `CFTEMP_*` 时先向用户确认临时邮箱实例配置，不要编造凭据。

## 用法

在 Skill 目录（或脚本绝对路径所在目录）运行：

```bash
# 环境预检
python3 scripts/register.py --dry-run

# 注册新账号 + 激活 Makers + 创建默认名称的 API Key
python3 scripts/register.py --makers-key-name default

# 只注册账号（不激活 Makers、不创建 Key）
python3 scripts/register.py --no-makers-key

# 查看本地账号（不输出密码、token、Key）
python3 scripts/register.py --list

# 验证所有账号的 SaaS token 与 Makers Key
python3 scripts/register.py --check

# 机器集成：把新账号字段（含 MAKERS_API_KEY）写入 0600 JSON
python3 scripts/register.py --label auto-1 --provision-out /tmp/new-account.json
```

常用参数：`--prefix`（邮箱前缀）、`--password`、`--country US`、`--label`
（账号标签，重复时自动 `_2`/`_3`）、`--accounts-file`、`--makers-key-name`、
`--makers-zone`、`--makers-timeout`、`--timeout`、`--poll-interval`。

## 透明增强官方 zhuque-ai-detect-skill

官方 `zhuque-ai-detect-skill` 保持原样安装并随时从上游更新，本 Skill **不修改官方目录中的任何文件**。使用本 Skill 的 `scripts/zhuque_auto.py` 作为入口时，它会在当前进程内动态加载官方 `scripts/zhuque.py`，保留官方全部参数、输出格式、报告内容和退出码，并挂钩官方脚本的凭证读取和单次检测调用：

1. 未配置 `MAKERS_MODELS_KEY` 或本地配置无效（`missing_config` / `invalid_config`）：自动注册新 EdgeOne 账号、创建新 Makers Key，写入 `~/.config/zhuque-detect/credentials.json`（0600），然后继续本次检测。
2. 检测返回 `authentication`（HTTP 401 / API Key 无效）或 `quota`（HTTP 402 / 额度或余额不可用）：自动补号并重试当前稿件。
3. 批量检测中途换 Key 后继续处理剩余稿件；每次进程最多自动补号 2 次。
4. 官方脚本更新后无需重新打补丁；若上游内部接口变化导致无法挂钩，包装器仍直接运行官方脚本（退化为官方原始行为）。

```bash
# 通过本 Skill 调用官方朱雀检测（自动补号）
python3 scripts/zhuque_auto.py text --stdin < 稿件.txt
python3 scripts/zhuque_auto.py text --file 稿件.docx --paragraphs --format markdown
python3 scripts/zhuque_auto.py batch --dry-run 初稿.md 修改稿.docx
python3 scripts/zhuque_auto.py batch --compare --paragraphs 初稿.md 修改稿.docx

# 显式指定官方脚本位置（默认自动查找同级 skill 与常见 skills 目录）
ZHUQUE_SCRIPT=/path/to/zhuque-ai-detect-skill/scripts/zhuque.py \
  python3 scripts/zhuque_auto.py text --file 稿件.md
```

查找官方脚本的顺序：`ZHUQUE_SCRIPT` / `ZHUQUE_SCRIPT_PATH` → `ZHUQUE_SKILL_DIR/scripts/zhuque.py` → 同级 `<skills-root>/zhuque-ai-detect-skill/scripts/zhuque.py` → 常见 skills 目录（`~/.agents/skills`、`~/.claude/skills`、`~/.cursor/skills`、`~/.codex/skills` 等）→ 当前目录相关路径。

环境变量：

| 变量 | 用途 |
| --- | --- |
| `ZHUQUE_SCRIPT` / `ZHUQUE_SCRIPT_PATH` | 官方 `scripts/zhuque.py` 绝对路径 |
| `ZHUQUE_SKILL_DIR` | 官方 `zhuque-ai-detect-skill` 目录 |
| `ZHUQUE_AUTO_REGISTER_SCRIPT` / `EDGEONE_REGISTER_SCRIPT` | 覆盖 `register.py` 路径（默认使用本 Skill 的 `scripts/register.py`） |
| `ZHUQUE_AUTO_REGISTER` | 设为 `0` / `false` / `off` / `no` 时关闭自动补号 |
| `CFTEMP_BASE_URL` / `CFTEMP_ADMIN_AUTH`（及可选 `CFTEMP_SITE_PASSWORD`） | 自动注册所需的临时邮箱配置 |

补充说明：

- 环境变量 `MAKERS_MODELS_KEY` 优先于本地配置文件。自动补号换 Key 时会同步更新当前进程环境变量与本地配置，并把旧环境变量 Key 的哈希记入 `~/.config/edgeone-auto-register/zhuque-retired-env.json`；新进程若仍继承旧 Key，会自动忽略它而使用已轮换的新 Key，避免重复注册。
- 自动注册失败时返回 `auto_register_failed` 或 `auto_register_unavailable`，不展示注册子进程日志、密码、token 或完整 Key。不要把 Key、密码或 token 写进回复、日志或提交信息。
- 给其他 AI：使用官方 `zhuque-ai-detect-skill` 检测文本时，通过本 Skill 的 `scripts/zhuque_auto.py` 启动官方脚本；只注册账号或获取 Key 时直接运行 `scripts/register.py`。

## 账号与输出去向

- 在仓库检出中运行：默认写 `<repo>/accounts/edgeone.json`（0600）。
- Skill 独立安装运行时：默认写
  `~/.config/edgeone-auto-register/accounts.json`（0600）。
- 每个账号保存 `EMAIL` / `PASSWORD` / `UIN` / `SAAS_TOKEN` / `SAAS_SID` /
  `MAKERS_ZONE_ID` / `MAKERS_API_KEY` / `MAKERS_API_KEY_ID` /
  `MAKERS_API_KEY_PREFIX` 等字段。**完整 API Key 只在创建时返回一次**，
  脚本会立即落盘。
- `--provision-out FILE` 供其他 Skill 机器读取新 Key；文件权限 0600，
  调用方读取后应删除。不要在聊天回复、日志或提交信息里展示密码、SaaS token
  或完整 Makers API Key；只报告账号标签、zone、Key ID 或掩码前缀。
- 注册出的账号会消耗临时邮箱与 EdgeOne 配额，不要无故批量注册。

## 接口说明

协议细节、请求字段、控制台 `csrfCode` 计算和已验证记录见
[references/protocol.md](references/protocol.md)。
