---
name: edgeone-auto-register
description: 自动注册腾讯 EdgeOne（edgeone.ai）账号并创建 EdgeOne Makers Models API Key，全流程纯协议实现，无需浏览器。适用于需要新 EdgeOne 账号、新 Makers API Key，或现有 Key 额度耗尽/失效需要自动补号的场景；也供 zhuque-ai-detect-skill 在缺少 Key 或朱雀检测额度用尽时自动调用。
license: AGPL-3.0
compatibility: Python 3.10+ (standard library only). Requires a configured cloudflare_temp_email admin API for disposable mailboxes.
metadata:
  author: rea-workspace
  version: "1.0"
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

## 与 zhuque-ai-detect-skill 集成

`zhuque-ai-detect-skill` 已内置一份注册脚本作为回退，单独安装朱雀 Skill
即可自动注册。若同时安装本 Skill 与朱雀 Skill 到同一 skills 目录（如
`~/.claude/skills/`、`~/.agents/skills/`），朱雀脚本会优先发现：

```text
<skills-root>/edgeone-auto-register/scripts/register.py
```

也可以通过 `ZHUQUE_AUTO_REGISTER_SCRIPT`（或 `EDGEONE_REGISTER_SCRIPT`）
显式指定该脚本路径。

朱雀 Skill 在以下情况会自动调用本 Skill：

1. 未配置 `MAKERS_MODELS_KEY` / 配置无效；
2. 检测返回 401（`authentication`）或 402/额度用尽（`quota`）。

自动流程为：注册新 EdgeOne 账号 → 激活 Makers → 创建新 API Key →
写入 `~/.config/zhuque-detect/credentials.json` → 用新 Key 重试当前检测。
可用 `ZHUQUE_AUTO_REGISTER=0` 临时关闭自动补号。

## 接口说明

协议细节、请求字段、控制台 `csrfCode` 计算和已验证记录见
[references/protocol.md](references/protocol.md)。
