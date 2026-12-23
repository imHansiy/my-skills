# 通义听悟协议登录

面向 `https://tingwu.aliyun.com/home` 的纯协议登录工具，不依赖浏览器、Playwright 或第三方 Python 包，只用 Python 3.10+ 标准库。

- 入口脚本：[scripts/login.py](../scripts/login.py)
- 纯 Python 二维码编码器：[scripts/qr.py](../scripts/qr.py)
- 单元测试：[tests/test_login.py](../tests/test_login.py)

## 快速开始

在 skill 目录下运行：

```bash
# 默认优先复用已保存的 cookie；有效时直接登录成功
python3 scripts/login.py login

# 扫码登录（已保存 cookie 有效时直接复用，不生成二维码）
python3 scripts/login.py qr --label default

# 强制重新扫码（忽略已保存的 cookie）
python3 scripts/login.py qr --label default --relogin

# 账号密码登录：密码从标准输入读取，避免出现在命令行历史
printf '%s\n' '你的阿里云登录密码' | python3 scripts/login.py password \
  --account '你的阿里云账号' --password-stdin --label default

# 或者交互输入密码
python3 scripts/login.py password --account '你的阿里云账号'

# 手机号短信登录（可能触发滑块/风控验证码）
python3 scripts/login.py sms --phone '13800000000'

# 校验已保存的登录态
python3 scripts/login.py check --label default

# 每日签到（复用已保存 cookie / ticket）
python3 scripts/login.py checkin
python3 scripts/login.py checkin --json

# 查看本地账号（不输出 cookie）
python3 scripts/login.py list

# 导出 Netscape cookie jar，供 curl / requests 使用
python3 scripts/login.py export --label default --out /tmp/tingwu.cookies.txt

# 扫码登录并额外输出机器可读的账号字段（0600 JSON）
python3 scripts/login.py qr --provision-out /tmp/tingwu-login.json

# 只探测登录页参数（RSA 公钥、csrf、接口列表），不登录
python3 scripts/login.py probe
```

## 复用已保存的 cookie

`qr`、`password`（别名 `pwd` / `login`）、`sms` 三个登录命令默认先复用
账号文件中同 `--label` 账号保存的 `COOKIES`：

1. 读取保存的 cookie 并调用听悟用户信息接口校验。
2. 校验通过：直接输出登录成功，刷新账号字段与 cookie，不发起扫码/密码/短信登录。
3. 校验失效或没有保存记录：自动继续原有的登录流程。
4. `--relogin`（或 `--force-login`）跳过复用，强制重新登录。
5. `--no-save` 时即使复用校验通过，也不会写回账号文件。

因此日常可以直接运行 `python3 scripts/login.py login` 或
`python3 scripts/login.py qr`；需要换号或刷新会话时再加 `--relogin`。

登录成功后：

- 默认写入 `~/.config/tingwu-protocol-login/accounts.json`（0600）；在仓库中运行时
  默认写入 `<repo>/accounts/tingwu.json`。
- 默认把 `login_aliyunid_ticket` 写入 `~/.tingwu/ticket.json`（0600），供
  `tingwu-python` SDK 直接使用；`--ticket-out FILE` 可指定其他路径，
  `--no-ticket-out` 可跳过写入。
- `--accounts-file FILE` 可指定账号文件，环境变量 `TINGWU_ACCOUNTS_FILE` 同样生效。
- `--cookie-jar FILE` 可额外导出 Netscape cookie jar。
- `--provision-out FILE` 可把账号字段（含 cookie）单独写入 0600 JSON，供其他程序读取。
- `--no-save` 只验证登录态，跳过写入账号文件。

账号与密码也可以通过环境变量传入：

| 变量 | 用途 |
| --- | --- |
| `TINGWU_ACCOUNT` / `ALIYUN_LOGIN_ID` | 阿里云账号（账号名、手机号或邮箱） |
| `TINGWU_PASSWORD` / `ALIYUN_PASSWORD` | 登录密码 |
| `TINGWU_ACCOUNTS_FILE` | 账号 JSON 文件路径 |

## 账号文件

```json
{
  "branch": "feat/tingwu-protocol-login",
  "updated_at": "2026-12-23T14:00:00+08:00",
  "services": {
    "tingwu": {
      "accounts": [
        {
          "label": "default",
          "fields": {
            "USER_ID": "...",
            "ACCOUNT_USER_ID": "...",
            "ACCOUNT_ID": "...",
            "ACCOUNT_TYPE": "...",
            "ALIYUN_UID": "...",
            "SHOW_NAME": "...",
            "AVATAR_URL": "...",
            "LOGIN_METHOD": "qr",
            "STATUS": "active",
            "UPDATED_AT": "2026-12-23T14:00:00+08:00",
            "COOKIES": [],
            "COOKIE_HEADER": "..."
          }
        }
      ]
    }
  }
}
```

`COOKIES` 保存完整 cookie（含 domain/path/expires），`check` 和 `export` 都从这里恢复登录态。
不要把账号文件、cookie 或二维码 URL 粘贴到聊天、日志或提交说明里。

## 协议说明

### 1. 登录入口

`tingwu.aliyun.com/home` 页面加载：

- `https://g.alicdn.com/dawn/assets-loader/scripts/fast-login.js?tenantName=tingwu`
- 配置接口：`POST https://account.aliyun.com/login/fast_login_config?from=null`
  （实测返回 `{"jsVersion":"0.0.51"}`）
- 登录组件：`https://account.aliyun.com/login/mini_login_embedder.htm`
  页面里 `window.context.CSRF_TOKEN` 与 cookie `login_aliyunid_csrf` 相同。

FastLogin 的租户参数：

```json
{
  "tenantName": "tingwu",
  "login": {
    "password": { "appName": "gpt", "appEntrance": "tingwu" },
    "mobile": { "appName": "gpt", "appEntrance": "tingwu_sms" }
  }
}
```

### 2. 账号密码登录（havanaone）

1. 打开登录页（`passport.aliyun.com/havanaone/login/login.htm`）：

   - `appName=gpt`
   - `appEntrance=tingwu`
   - `returnUrl=https://account.aliyun.com/login/login_aliyun?resType=html&boxEntrance=mini&loginScene=fastLogin&...&bizPassParams=...`
   - `redirectType=iframeRedirect`

2. 从页面解析：

   - `window.viewConfig.rsaModulus` / `rsaExponent`（2048-bit，指数 `10001`）
   - `window.viewConfig.api`：各登录接口路径
   - `window.viewData.loginFormData`：`_csrf`、`bizName`、`bizEntrance`、`returnUrl`、`bizPassParams` 等
   - `<meta name="eagleeye-trace" content="...">` 作为 `pageTraceId`
   - cookie `XSRF-TOKEN`，POST 时放到请求头 `X-XSRF-TOKEN`

3. POST `/havanaone/loginLegacy/password/login.do`（`application/x-www-form-urlencoded`），字段包括：

   - `loginId`、`password2`（RSA PKCS#1 v1.5 加密后的密码十六进制，按 JSEncrypt 方式输出）、`keepLogin`
   - `isIframe=true`、`banThirdPartyCookie=false`、`documentReferer`、`ua`、`umidGetStatusVal`
   - `screenPixel`、`navlanguage`、`navUserAgent`、`navPlatform`
   - `loginFormData` 的全部字段（含 `_csrf`、`returnUrl`、`bizPassParams`）
   - `umidToken`、`umidTag=NOT_INIT`、`weiBoMpBridge`、`ssoParams`、`deviceId`、`pageTraceId`

   返回示例（账号不存在时，HTTP 200）：

   ```json
   {
     "hasError": false,
     "content": {
       "status": 0,
       "data": {
         "titleMsg": "该账号不存在",
         "apiResult": true,
         "resultCode": 100,
         "useClientType": "pc"
       }
     }
   }
   ```

4. 成功时 `content.data` 含 `st` / `action` / `stEncrypt`（或 `iframeRedirectUrl` / `redirectUrl` 等）。
   按 `fe-fast-login` 的 `pp()` 逻辑访问：

   ```text
   https://account.aliyun.com/login/login_aliyun.htm
     ?bizPassParams={"isDialogReg":true}
     &action=login
     &st=<st>&stEncrypt=<stEncrypt>
     &havanaSt=<st>&havanaStEncrypt=<stEncrypt>
     &<登录结果中的其余字段>
   ```

   跟随 HTTP 302、JS `location.replace`/`location.href` 与 JS `document.cookie`，
   完成 `.aliyun.com` 登录 cookie 下发。

5. 用 `https://tingwu.aliyun.com/api/account/v2/user/info` 校验登录态，同时可解析首页
   `window._USER_`（`userId` / `aliyunUid` / `showName` / `avatarUrl`）。

### 3. 扫码登录

1. 打开 `mini_login_embedder.htm` 获取 `login_aliyunid_csrf` cookie 与 CSRF token。
2. `POST https://account.aliyun.com/st/apply.htm`，表单 `_csrf_token_=<csrf>`：

   ```json
   {"code":"SUCCESS","data":{"qrShortLink":true,"st":"...","status":"UNAUTHORIZED"}}
   ```

3. 二维码内容（与前端 `fe-fast-login` 拼出的 URL 一致）：

   ```text
   https://account.aliyun.com/login/uni_qr_login.htm
     ?check_ua=&yst=<st>&isTracing=true&ft=m_alipay_qr
     &version=...&type=one_login&uuid=...&cssUrl=...&footerComs=yunpan
     &forceInitTab=mobile_login&yunpanLoginUrl=...
     &ignoreRam=true
   ```

   脚本用内置二维码编码器生成 PNG/SVG（默认在 `~/.cache/tingwu-protocol-login/`）。
   手机用阿里云 App、支付宝或钉钉扫码并确认。

4. 轮询 `POST https://account.aliyun.com/st/validate.htm`，
   表单 `_csrf_token_=<csrf>&yst=<st>&needLoginTicket=1`：

   | status | 含义 |
   | --- | --- |
   | `UNAUTHORIZED` | 尚未扫码 |
   | `AUTHORIZING` | 已扫码，等待手机确认 |
   | `SUCCESS` / `AUTHORIZED` | 确认成功 |
   | `INVALID` / `ILLEGAL_ST` / `CONCURRENT_CONTROL` / `USER_IP_CHECK_FAILED` / `FAILED` | 失败，停止轮询 |

5. 成功后访问
   `https://account.aliyun.com/login/st_login.htm?yst=<st>&oauth_callback=https%3A%2F%2Ftingwu.aliyun.com%2Fhome`，
   跟随重定向/JS 跳转拿到 `.aliyun.com` 登录 cookie，再调用 tingwu 用户信息接口校验。

### 4. 短信登录

1. 用 `appEntrance=tingwu_sms`、`login_method=sms_login`、`register_method=mobile_login2reg`
   打开 havanaone 登录页。
2. `POST /havanaone/loginLegacy/sms/sendSms.do`（`phoneCode=86`、`countryCode=CN`、`loginId`、`codeLength=6`）。
3. `POST /havanaone/loginLegacy/sms/login.do`（追加 `smsCode`、`smsToken`）。
4. 后续与密码登录相同（`st` → `login_aliyun.htm` → 校验）。

阿里云可能对密码/短信接口弹出滑块或 `baxia` 风控验证；脚本会在服务端返回错误提示时直接报出该提示。
遇到风控时优先使用扫码登录。

### 5. 每日签到

```text
POST https://tingwu.aliyun.com/api/subscription/equity/gainEquity?c=web
Content-Type: application/json
Cookie: login_aliyunid_ticket=<ticket>

{"equityType":"daily_sign_in","equityCode":"every_day"}
```

- 接口幂等：当天已签到时返回 `isAlreadyGain: true`。
- 响应字段：`count`（连续签到天数）、`gainDate` / `lastGainDate`、`isAlreadyGain`、
  `maxTimeFlow`（时长上限，秒）、`timeFlow`、`exceedMaxTimeFlow`。
- 脚本 `checkin` 命令优先使用账号文件中的 cookie；没有账号文件时回退读取
  `~/.tingwu/ticket.json`，只带 `login_aliyunid_ticket` cookie 即可调用。

## 接口一览

| 接口 | 用途 |
| --- | --- |
| `POST https://account.aliyun.com/login/fast_login_config?from=null` | 获取 FastLogin JS 版本 |
| `GET https://account.aliyun.com/login/mini_login_embedder.htm` | 获取 CSRF token / cookie |
| `GET https://passport.aliyun.com/havanaone/login/login.htm` | 账号密码 / 短信登录页 |
| `POST https://passport.aliyun.com/havanaone/loginLegacy/password/login.do` | 密码登录 |
| `POST https://passport.aliyun.com/havanaone/loginLegacy/sms/sendSms.do` | 发送短信验证码 |
| `POST https://passport.aliyun.com/havanaone/loginLegacy/sms/login.do` | 短信登录 |
| `POST https://account.aliyun.com/st/apply.htm` | 申请扫码 ST |
| `POST https://account.aliyun.com/st/validate.htm` | 轮询扫码状态 |
| `GET https://account.aliyun.com/login/st_login.htm` | 扫码成功换登录 cookie |
| `GET https://account.aliyun.com/login/login_aliyun.htm` | 密码/短信成功换登录 cookie |
| `GET https://tingwu.aliyun.com/api/account/v2/user/info` | 校验登录态 / 用户信息 |
| `POST https://tingwu.aliyun.com/api/subscription/equity/gainEquity?c=web` | 每日签到 / 连续签到天数 |
| `GET https://tingwu.aliyun.com/home` | 首页 `window._USER_` |

## 实测记录

2026-12-23 使用真实账号完成扫码登录全链路：

1. `/st/apply.htm` 返回 `st`，二维码 PNG 经 jsQR 解码得到登录 URL。
2. `/st/validate.htm` 状态从 `UNAUTHORIZED` → `AUTHORIZING` → `AUTHORIZED`。
3. 访问 `st_login.htm?yst=<st>&oauth_callback=https%3A%2F%2Ftingwu.aliyun.com%2Fhome`
   后拿到 `.aliyun.com` 登录 cookie。
4. `GET https://tingwu.aliyun.com/api/account/v2/user/info` 与
   `GET https://tingwu.aliyun.com/api/tingwu/account/info?isLogin` 均返回 `success: true`。
5. `accounts/tingwu.json` 保存成功，`check` 返回登录态有效；导出的 Netscape cookie jar
   用 `curl -b` 访问上述接口同样成功。

实测 cookie 观察：

- `login_aliyunid_ticket` 是核心登录票据；去掉该 cookie 后接口返回 `CMN.NotLogin`，
  其余 cookie 单独保留仍能通过校验。
- `login_aliyunid_ticket`、`login_aliyunid`、`login_aliyunid_csrf`、`hssid`、`hsite`
  是会话 cookie（响应头没有 `Expires`）；`login_aliyunid_pk`、`login_current_pk`、
  `login_aliyunid_pks`、`account_info_switch` 的过期时间为登录后约 365 天，
  `aliyun_country`、`aliyun_lang` 约 30 天。
- 脚本会把会话 cookie 一并保存在 `COOKIES` 中并继续发送；`export` 写出的 Netscape
  文件中会话 cookie 的过期时间写为 `0`，保证 `curl` 能正常读取并发送。
- 每日签到接口实测返回 `count=68`、`isAlreadyGain=true`、`maxTimeFlow=1440000`（400 小时）。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

测试覆盖 RSA PKCS#1 v1.5 加密回环、登录页解析、JS 跳转/JS cookie 解析、cookie 序列化、
URL 构造、用户字段提取，本地 HTTP 服务模拟的登录跳转与 cookie 下发，
以及二维码编码器与固定矩阵向量的回归校验。
