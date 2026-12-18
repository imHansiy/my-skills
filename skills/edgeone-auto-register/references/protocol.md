# EdgeOne（edgeone.ai）全自动注册 + Makers API Key 脚本

纯标准库 Python 脚本，一条命令跑完：

```text
临时邮箱 → 发送验证码 → 收码 → RSA 加密密码 → RegisterCloudForSaaSIntl
→ CheckTokenValid → jumplogin 登录控制台 → 激活 EdgeOne Makers
→ 等待 workspace zone 就绪 → CreateAigApiKey → 写入 accounts/edgeone.json
```

**全流程协议实现，无需浏览器**（注册接口、控制台 `/cgi/capi` 均用 `urllib` 直接调用）。
最近验证：**2026-12-18**（新账号端到端实测成功，`--check` 同时验证 token 与 Makers Key）。

## 用法

```bash
# 环境预检（不创建账号）
python3 scripts/register.py --dry-run

# 一条命令：注册账号 + 激活 Makers + 创建 API Key
python3 scripts/register.py --prefix eoauto --label default

# 自定义 API Key 名称 / 指定 Makers zone
python3 scripts/register.py --makers-key-name my-key --makers-zone zone-xxxx

# 只注册账号，不激活 Makers、不建 Key
python3 scripts/register.py --no-makers-key

# 指定密码 / 国家 / 标签
python3 scripts/register.py --country SG --password 'YourPass!2026' --label _2

# 查看本地账号（不输出密码、token 与 Key）
python3 scripts/register.py --list

# 探活：CheckTokenValid + 确认 Makers Key 仍在对应 workspace
python3 scripts/register.py --check
```

参数：

| 参数 | 说明 |
| --- | --- |
| `--prefix PREFIX` | 临时邮箱前缀（小写字母数字；脚本自动追加 6 位随机后缀） |
| `--password PW` | 账号密码；省略时生成 16 位强密码（满足 8–20 位、字母、数字、特殊字符、无空格） |
| `--country US` | 国家/地区：`US` `CA` `GB` `DE` `FR` `SG` `JP` `KR` `AU` `IN` |
| `--label LABEL` | 在 `accounts/edgeone.json` 中的标签；默认 `default`，重复时自动 `_2`、`_3` |
| `--accounts-file PATH` | 账号文件路径，默认 `accounts/edgeone.json` |
| `--timeout N` | 等待邮件验证码的秒数，默认 `120` |
| `--poll-interval N` | 邮箱/workspace 轮询间隔秒数，默认 `3` |
| `--captcha-ticket / --captcha-randstr` | 可选 TCaptcha 票据；当前服务端接受空值（见下） |
| `--no-makers-key` | 跳过 Makers 激活与 API Key 创建（仅注册） |
| `--makers-key-name NAME` | Makers Models API Key 名称，默认 `default` |
| `--makers-zone ZONE` | 指定期望的 workspace zone；不属于当前账号时会报错（可避免建错账号） |
| `--makers-timeout N` | 等待 Makers workspace 初始化的秒数，默认 `120` |
| `--provision-out FILE` | 将新建账号字段（含 `MAKERS_API_KEY`）以 0600 JSON 写出，供其他 Skill 集成 |
| `--dry-run / --list / --check` | 预检 / 列出账号 / 探活（token + Makers Key） |

## 环境依赖（项目根 `.env`）

脚本沿用真实环境变量优先、项目 `.env` 兜底的约定：

```dotenv
CFTEMP_BASE_URL=https://mail.example.com
CFTEMP_ADMIN_AUTH=...          # cloudflare_temp_email 管理员密码（admin 模式，无验证码）
CFTEMP_SITE_PASSWORD=...       # 可选，站点开了 x-custom-auth 时
# EDGEONE_ENV_FILE=...         # 可选，指定其他 .env 路径
```

临时邮箱使用自建 cloudflare_temp_email 的 admin API：

- `POST /admin/new_address` 创建地址并直接拿到 Address JWT
- `GET /api/parsed_mails` 读取解析后的邮件（含 `subject` / `text` / `html`）

当前 `.env` 里的 `MAIL_PROVIDER=gptmail` 对 EdgeOne 流程不适用（GPTMail key 实测 401），
因此脚本固定使用 `cftemp` admin 模式。

## 流程与接口

### 1. 账号注册（edgeone.ai）

所有业务请求都发往 `POST https://api.edgeone.ai/common/login`，JSON 信封为
`{Action, Service:"account", Version:"2018-12-25", Region:"ap-singapore", Data}`，
请求头带 `Origin: https://edgeone.ai`、`Referer: https://edgeone.ai/register`、
`EO-X-Attest-Action`（普通 action 为 `Default`，注册为 `RegisterCloudForSaaSIntl`）。

1. **创建邮箱**：cftemp admin 建址（`<prefix><6位随机>@<domain>`）。
2. **`CheckAccountExists`**：`Data={Account:email, Type:"mail", Platform:"intlSaaSTrtc"}`，
   返回 `Response.Exist`。
3. **`SendEmailVerifyCodeForSaaS`**：
   ```json
   {"Email":"...","UserIP":"127.0.0.1","Lang":"en",
    "CaptchaAppId":"188965611","Ticket":"","Random":""}
   ```
   站点前端用 `TCaptcha-global.js` 获取 `Ticket/Random`，但 2026-12-18 实测服务端不校验
   空票据；若将来收紧，可用 `--captcha-ticket/--captcha-randstr` 传入。
   腾讯云发信：`Tencent Cloud <cloud_noreply@tencent.com>`，主题 `Verify Your Account`，
   正文 `Your verification code is 123456.`，5 分钟有效。
4. **轮询收码**：解析 `subject/text/html` 中 6 位验证码。
5. **`RegisterCloudForSaaSIntl`**：
   - 密码用站点 JSEncrypt 的 1024-bit 公钥做 PKCS#1 v1.5 加密后 base64（公钥嵌在脚本中，
     纯标准库实现的 DER 解析 + RSA 加密）。
   - `Data` 关键字段：`ClientUA`、`Platform:"intlSaaSTrtc"`、`RegisterType:"mail"`、
     `Lang:"en"`、`Area:2`、`ChannelType:"register"`、`ChannelId:""`、
     `Time:"YYYY-MM-DD HH:mm:ss"`、`UserType:1`、`Email`、`Password`、
     `EmailVerifyCode`、`FullName:email`、`CompanyName:""`、
     `TradeName/TradeOne:"kghy_09"`、`TradeTwo:"kghy_0910"`、
     `CountryCode/CountryName/CountryFullName`（如 `1 / US / United States`）、
     `token:""`（**小写**，前端在键名转大写之后才附加）、`marketingStatus:0`、
     `station:"edgeone"`。
   - 成功返回：`Response={Uin, Key, ExpiredTime, Sid, RequestId}`；`Key` 即 SaaS token。
6. **`CheckTokenValid`**（`Service:"cam"`, `Version:"2019-01-16"`）：
   `Data={SaaSToken:Key, Platform:"intlSaaSTrtc", TokenUin:Uin, TokenOwnerUin:Uin, ClientUA}`；
   返回 `code:0` 表示有效。token 过期返回 `ResourceUnavailable.TokenExpires`。

### 2. 控制台登录与 Makers API Key（console.tencentcloud.com）

7. **登录控制台**：用 SaaS token 请求
   `https://www.tencentcloud.com/account/login/saas/jumplogin?platform=intlSaaSTrtc&s_url=...&clientUA=...&SaaSToken=...&uin=...&sid=...&ownerUin=...`，
   cookie jar 会拿到 `skey` / `uin` / `ownerUin` 等 Cookie。
8. **控制台签名**：控制台请求 `POST https://console.tencentcloud.com/cgi/capi`（`action=delegate`、
   `serviceType=teo`、`version=3`、`dictId=2841`、`secure=1`、`sts=1`、`withLanguage=1`），
   查询参数带 `uin` / `ownerUin` / `t` / `csrfCode`。`csrfCode` 就是控制台
   `getACSRFToken()` 对 `skey` 的哈希：
   `t=5381; for c in skey: t += (t<<5)+ord(c); csrfCode = t & 0x7fffffff`。
   请求体为 `{regionId:9, serviceType:"teo", cmd, data}`。
9. **检查/激活 Makers**：
   - 查询：`cmd=DescribeOpenEdgeResources`，`data={Version:"2022-09-01", Region:"ap-singapore",
     Interface:"pages:DescribePagesService", Payload:"{}"}`；
     未开通返回 `{"Status":"UnActivated","ZoneId":null,...}`。
   - 激活：`cmd=ModifyOpenEdgeResources`，
     `Interface:"pages:OpenPagesService"`，`Payload:"{}"`。
   - 轮询 `DescribePagesService`，直到返回
     `{"Status":"Normal","UpgradeStatus":2,"ZoneId":"zone-...","ZoneName":"makers-workspace","ZoneStatus":"Success"}`。
10. **创建 API Key**：
    `cmd=CreatePagesResources`，
    `data={Version:"2022-09-01", Region:"ap-singapore",
    Interface:"gateway:CreateAigApiKey",
    Payload:"{\"Name\":\"default\",\"ExpiredAt\":null}",
    ZoneId:"zone-..."}`。
    返回 `Result`（JSON 字符串）：
    `{Id, ApiKey, ApiKeyPrefix, Name, ExpiredAt, CreatedAt}`，`ApiKey`（`sk-...`，62 位）
    **只在创建时返回一次**。
11. **确认 Key 列表**：`cmd=DescribePagesResources`，
    `Interface:"gateway:DescribeAigApiKeys"`，`Payload:"{\"Limit\":50,\"Offset\":0}"`，
    `ZoneId` 同上；核对新 Key 的 `Id` 存在。

常见错误码：`OperationDenied.VerifyCodeNotMatch`、`LimitExceeded.VerifyCodeOverErrorLimit`
（验证码错误/尝试超限）、`FailedOperation.UserExist`（邮箱已注册）、
`FailedOperation.SaaSAccountIllegal` / `InvalidParameter`（邮箱非法/参数错误）。
若指定了不属于当前账号的 zone，控制台返回
`InvalidParameter.Security: You do not have permission to access this ZoneId`。

## 账号存储

脚本默认写入：

- 在仓库检出中：`<repo>/accounts/edgeone.json`（遵循分支账号约定，0600）
- Skill 独立安装：`~/.config/edgeone-auto-register/accounts.json`（0600）
- 可用 `--accounts-file` 或 `EDGEONE_ACCOUNTS_FILE` 覆盖。

文件格式（示例省略真实凭据）：

```json
{
  "branch": "feat/edgeone-auto-register",
  "updated_at": "2026-12-18T11:09:07+08:00",
  "services": {
    "edgeone": {
      "accounts": [
        {
          "label": "default",
          "fields": {
            "EMAIL": "...",
            "PASSWORD": "...",
            "UIN": "4502...",
            "SAAS_OWNER_UIN": "4502...",
            "SAAS_TOKEN": "...",
            "SAAS_SID": "...",
            "EXPIRED_AT": "2026-12-20T10:19:57+08:00",
            "MAIL_PROVIDER": "cftemp",
            "STATUS": "active",
            "CREATED_AT": "...",
            "MAKERS_ZONE_ID": "zone-...",
            "MAKERS_WORKSPACE_NAME": "makers-workspace",
            "MAKERS_API_KEY": "sk-...",
            "MAKERS_API_KEY_ID": "ak-...",
            "MAKERS_API_KEY_PREFIX": "sk-XXXX****XXXX",
            "MAKERS_API_KEY_NAME": "default",
            "MAKERS_API_KEY_CREATED_AT": "2026-12-18T02:38:10Z",
            "MAKERS_API_KEY_EXPIRES_AT": "",
            "MAKERS_API_KEY_STATUS": "active"
          }
        }
      ]
    }
  }
}
```

`STATUS` 可为 `active`（token 探活通过）、`expired`、`unverified`（注册成功但当时探活失败）、
`error`（`--check` 请求异常）。`MAKERS_API_KEY_EXPIRES_AT` 为空表示 Permanent。

## 实测记录（2026-12-18）

- `--dry-run`：RSA 公钥解析、EdgeOne API、cftemp admin API 三项全部 `[OK]`。
- 全新账号端到端实测（`--prefix eofull --label auto2 --makers-key-name full-auto`）：
  1. 注册成功，`CheckTokenValid` 返回有效。
  2. 纯协议登录控制台，调用 `pages:OpenPagesService` 激活 Makers。
  3. 自动等待 workspace 初始化完成，得到 `zone-3yqw77crwwyc`。
  4. 调用 `gateway:CreateAigApiKey` 创建 Key（`ak-e84512a99a1d`，前缀 `sk-Vd03****ylOg`）。
  5. `DescribeAigApiKeys` 列表确认存在，`--check` 对账号 token 与 Makers Key 均返回 `[OK]`。
- 首个手工验证账号 `default` 同样通过 `--check`（zone `zone-3yqux72horf8`，
  Key `ak-ed5ae93f8706`）。
- 前端/接口来源：`edgeone.ai` 注册页 bundle（模块 414018 / 4550 / 149363 / 8331），
  控制台 bundle `edgeone.en.*.js` 与 `qcconsole/web/en/*`（`getACSRFToken`、Makers 路由）。
