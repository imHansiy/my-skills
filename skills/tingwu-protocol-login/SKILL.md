---
name: tingwu-protocol-login
description: 通义听悟（tingwu.aliyun.com）协议登录、每日签到与 ticket 管理：支持扫码、阿里云账号密码、短信三种登录方式，默认复用已保存的 cookie，并把 login_aliyunid_ticket 写入 ~/.tingwu/ticket.json 供 tingwu-python 等技能使用；内置 checkin 每日签到命令。当用户要求登录听悟、获取或刷新 ticket、处理 CMN.NotLogin / 登录失效、扫码登录听悟，或执行听悟每日签到 / 查询连续签到天数时使用。
license: MIT
compatibility: Python 3.10+，仅标准库。需要访问 account.aliyun.com、passport.aliyun.com、tingwu.aliyun.com；会写入 ~/.config/tingwu-protocol-login/accounts.json 与 ~/.tingwu/ticket.json（0600）。
metadata:
  author: imHansiy
  version: "0.1.0"
---

# 通义听悟协议登录

纯协议登录 `tingwu.aliyun.com`，不依赖浏览器或 Playwright。登录成功后：

- 保存/复用账号 cookie 到 `~/.config/tingwu-protocol-login/accounts.json`（在仓库中运行时为 `accounts/tingwu.json`，权限 0600）。
- 默认把 `login_aliyunid_ticket` 写入 `~/.tingwu/ticket.json`，格式与 `tingwu-python` SDK 的 `Ticket` 一致，可直接使用 `tingwu-python` 的脚本与 SDK。

## 何时使用

- 用户要求登录通义听悟、获取或刷新 `login_aliyunid_ticket`。
- `tingwu-python` 或其他听悟接口返回 `CMN.NotLogin` / 登录失效。
- 用户需要扫码登录、账号密码登录或短信登录听悟。
- 用户要求听悟每日签到、查询连续签到天数或权益。
- 需要把听悟登录态导出给 `curl`、Python 或后续 AI 技能使用。

## 快速开始

在 skill 目录下运行：

```bash
# 1. 默认先复用已保存的 cookie；有效时直接成功并刷新 ticket
python3 scripts/login.py login

# 2. 复用失效或首次登录：扫码登录（推荐）
python3 scripts/login.py qr

# 3. 强制重新扫码（忽略已保存 cookie）
python3 scripts/login.py qr --relogin

# 4. 账号密码登录：密码通过环境变量或标准输入传入
TINGWU_PASSWORD='你的阿里云登录密码' python3 scripts/login.py pwd --account '你的阿里云账号'
printf '%s\n' '你的阿里云登录密码' | python3 scripts/login.py pwd \
  --account '你的阿里云账号' --password-stdin

# 5. 手机号短信登录（可能触发滑块/风控验证码）
python3 scripts/login.py sms --phone '13800000000'

# 6. 每日签到 / 校验 / 查看 / 导出 / 探测
python3 scripts/login.py checkin
python3 scripts/login.py checkin --json
python3 scripts/login.py check
python3 scripts/login.py list
python3 scripts/login.py export --label default --out /tmp/tingwu.cookies.txt
python3 scripts/login.py probe
```

常用参数：

| 参数 | 说明 |
| --- | --- |
| `--label NAME` | 账号标签，默认 `default` |
| `--relogin` / `--force-login` | 跳过已保存 cookie，强制重新登录 |
| `--accounts-file FILE` | 指定账号 JSON 文件 |
| `--ticket-out FILE` | ticket 输出路径，默认 `~/.tingwu/ticket.json` |
| `--no-ticket-out` | 跳过写入 ticket 文件 |
| `--no-save` | 跳过写入账号文件 |
| `--cookie-jar FILE` | 额外导出 Netscape cookie jar（curl 可直接使用） |
| `--provision-out FILE` | 输出账号字段 + cookie 的 0600 JSON |
| `--qr-out FILE` | 二维码 PNG 输出路径 |
| `--qr-timeout SEC` | 扫码等待超时，默认 180 秒 |
| `--timeout SEC` | HTTP 超时，默认 30 秒 |
| `--debug` | 输出请求 URL 调试信息 |

## 与 tingwu-python 集成

登录或复用成功后，默认写入 `~/.tingwu/ticket.json`：

```json
{
  "value": "<login_aliyunid_ticket>",
  "issued_at": null,
  "obtained_at": 1798000000.0,
  "source": "protocol-login-qr",
  "extra_cookies": {}
}
```

随后可直接运行 `tingwu-python` 的脚本验证：

```bash
cd ../tingwu-python/scripts
python3 whoami.py
```

返回 `登录有效 userId=...` 即表示 ticket 已被 SDK 接受。若 `tingwu-python` 报 `CMN.NotLogin`，回到本 skill 执行 `python3 scripts/login.py login`；复用失败时再执行 `qr` 或 `pwd`。

## AI 执行要点

1. **先复用再登录**：需要听悟登录态时，先运行 `python3 scripts/login.py login`。它会读取已保存 cookie 并调用听悟接口校验；有效时直接成功，避免重复扫码。
2. **扫码流程**：复用失败时运行 `python3 scripts/login.py qr`。脚本会生成二维码 PNG 并打印路径；把该 PNG 路径展示给用户（Markdown 图片），等待用户用阿里云 App / 支付宝 / 钉钉扫码确认。二维码约 3 分钟有效，超时后重新运行。
3. **密码与短信**：密码优先用 `TINGWU_PASSWORD` 环境变量或 `--password-stdin` 传入；短信登录可能触发阿里云风控验证码，遇到时改用扫码登录。
4. **输出隐私**：回复中只报告 `USER_ID`、`ALIYUN_UID`、状态与 ticket 路径，不展示 cookie、ticket 完整值或账号密码。
5. **强制刷新**：用户要求换号或刷新会话时，加 `--relogin`。
6. **验证闭环**：登录后运行 `python3 scripts/login.py check`；如果安装了 `tingwu-python`，再运行其 `scripts/whoami.py` 确认 SDK 可用。
7. **每日签到**：用户要求签到时运行 `python3 scripts/login.py checkin`；该接口幂等，返回 `isAlreadyGain: true` 表示今日已签到。没有账号文件时会自动回退读取 `~/.tingwu/ticket.json`。

## 登录方式

| 命令 | 协议 |
| --- | --- |
| `qr` | `/st/apply.htm` 申请 ST → 二维码 → `/st/validate.htm` 轮询 → `st_login.htm` 换取登录 cookie |
| `pwd` / `login` | havanaone 登录页解析 RSA 公钥与 `_csrf` → RSA PKCS#1 v1.5 加密密码 → `/havanaone/loginLegacy/password/login.do` → `login_aliyun.htm` |
| `sms` | `sendSms.do` + `sms/login.do` → `login_aliyun.htm` |
| `checkin` / `signin` | 复用已保存 cookie 或 ticket，调用 `/api/subscription/equity/gainEquity?c=web` 完成每日签到（幂等） |
| `check` | 读取保存的 cookie，调用 `/api/account/v2/user/info` 与 `/api/tingwu/account/info?isLogin` 校验 |
| `export` | 导出 Netscape cookie jar 或 JSON；会话 cookie 过期时间写为 `0`，兼容 curl |
| `probe` | 只探测登录页 RSA 公钥、CSRF 与接口列表 |

完整接口、字段与实测记录见 [references/protocol.md](references/protocol.md)。

## 文件说明

- `scripts/login.py`：登录 CLI 与协议实现
- `scripts/qr.py`：纯 Python 二维码编码器（PNG/SVG）
- `tests/test_login.py`：单元测试（RSA、解析、cookie、二维码、复用、ticket）
- `references/protocol.md`：协议细节、接口清单与实测记录

## 测试

```bash
python3 -m unittest discover -s tests -v
```
