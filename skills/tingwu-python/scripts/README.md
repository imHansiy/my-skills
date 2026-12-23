# scripts 目录

开箱即用的命令行工具。每个脚本自己处理 SDK 路径、ticket 加载、登录态检查、
UTF-8 输出，直接跑就行，不用先写 Python。

```bash
cd ~/.claude/skills/tingwu-python/scripts
python <脚本>.py [参数]
```

多数脚本支持 `--json`（结构化输出）和 `--sdk PATH`（覆盖 SDK 路径）。

## 共享模块

`_bootstrap.py` —— 公共引导层。自己写新脚本时：

```python
from _bootstrap import client, out, die, add_common, apply_sdk_arg
```

- `client()` 返回**已验证登录态**的 `TingwuClient`（ticket 失效直接退出并提示）
- `out(data, as_json=)` 统一输出
- `die(msg)` 打印错误并退出 1
- `add_common(parser)` 加 `--json` / `--sdk`

## 脚本清单

| 脚本 | 作用 | 读写 |
|---|---|---|
| `set_ticket.py` | **用浏览器复制的 ticket 登录（通用，不需抓包软件）** | 写 |
| `refresh_ticket.py` | 从 anything-analyzer 抓包库恢复（仅该环境） | 写 |
| `whoami.py` | 登录态 + 剩余时长 | 读 |
| `list_dirs.py` | 文件夹与 dirId（供 upload `--dir`） | 读 |
| `dir.py` | **文件夹增删改 + 移动记录到文件夹** | 写 |
| `list_trans.py` | 转写记录列表 | 读 |
| `search.py` | 按名称搜记录 | 读 |
| `get_result.py` | 取全文 / SRT / VTT / MD，可写文件 | 读 |
| `video.py` | **上传视频 → 等转写 → 字幕 + AI 总结一条命令** | 写 |
| `trash.py` | 回收站：列表 / 还原 / 彻底删除 / 清空 | 读写 |
| `upload.py` | **上传音视频，可选等完直接导出** | 写 |
| `wait_trans.py` | 等转写完成，可选随后导出 | 读 |
| `export.py` | 导出 docx / pdf / srt / md | 写 |
| `batch_export.py` | 批量导出（自动避开频控） | 写 |
| `delete_trans.py` | 删除记录（软删，进回收站） | 写 |
| `meeting.py` | 实时记录：创建 / 状态 / 停止 / 改名 | 写 |
| `netsource.py` | 播客链接转写 | 写 |
| `probe_action.py` | 探测未封装的 action 能否用 | 读 |
| `translate.py` | 翻译：目标语言 / 文件 / AI / 段落 / 发现页内容 | 写 |
| `polish.py` | 文本润色：读取 / 触发 / 等待 | 写 |
| `lab.py` | AI 实验室：速览 / 关键词 / PPT / 问答 | 读写 |
| `collect.py` | 收藏夹：列表 / 收藏 / 取消收藏 | 读写 |
| `share.py` | 分享：配置 / 分享给用户 / 取消 / 历史 / 海报 / 载体 | 读写 |
| `dingtodo.py` | 钉钉待办：详情 / 历史 / UnionId / 发送（当前接口 404） | 读写 |
| `records.py` | 搜索历史 / 操作记录 / 客户端记录 | 读写 |
| `openapi.py` | OpenAPI OAuth 授权与 `/openapi/v1/*` 调用 | 读写 |

## 新增功能脚本

```bash
# 翻译
python translate.py langs <transId>
python translate.py open <transId> --source cn --target en
python translate.py get <transId> --target en --kind file

# 文本润色
python polish.py get <transId> --wait
python polish.py open <transId> --wait

# AI 实验室
python lab.py info <transId>
python lab.py questions <transId>
python lab.py ppt <transId>
python lab.py key-status <transId>
python lab.py ask <transId> "这次会议的主要结论是什么？"

# 收藏夹
python collect.py list
python collect.py add <contentId>
python collect.py remove <contentId>

# 分享
python share.py list-info
python share.py config <transId>
python share.py sync <transId> --status 1 --allow-save 1
python share.py to-users <transId> <identifier> <userCO>
python share.py cancel <transId> <userCO>
python share.py history <userId>
python share.py poster <transId>

# 回收站（写操作）
python trash.py --restore <trashId>
python trash.py --delete <trashId> --yes
python trash.py --empty --yes

# 钉钉待办（当前线上接口返回 404）
python dingtodo.py details <transId>
python dingtodo.py history

# 搜索历史 / 操作记录 / 客户端记录
python records.py search-history <transId>
python records.py search-history-update <transId> --co '{"key":"value"}'
python records.py search-history-clear <transId>
python records.py op-get <transId> --doc-type 0
python records.py op-sync <transId> --doc-type 0 --play-progress 1000
python records.py client-get --key EmptyMeetingCancel
python records.py client-sync --value 1 --key SharePrivacyReminder --type 1 --bind-id <transId>

# OpenAPI / OAuth2
python openapi.py authorize --client-id <clientId> --scope user:base
python openapi.py user-info --token <transToken> --fields aliyunUid
python openapi.py result --token <transToken> --trans-id <transId>
python openapi.py status --token <transToken> --trans-id <transId>
```

## 文件夹管理

```bash
python dir.py create 项目A                  # 根目录新建
python dir.py create 子目录 --parent 工作     # 在某文件夹下新建（名字/路径/dirId 都行）
python dir.py rename 工作/odoo odoo18
python dir.py delete 382553                 # 会二次确认，其下记录一并删除
python dir.py move TRANS_ID --to 工作/odoo   # 记录移到文件夹（0=默认文件夹）
```

`dir.py` 的 `--parent` / `dir` / `--to` 都接受**文件夹名、路径或 dirId**，
找不到会报错而不是静默落到根目录。

## 典型组合

**登录失效 —— 用浏览器复制的 ticket 恢复**（通用）：

```bash
python whoami.py                    # 1 检查（退出码非 0 = 失效）
python set_ticket.py "<ticket值>"   # 2 写入并验证
python whoami.py                    # 3 再确认
```

ticket 从 F12 → Application → Cookies → `login_aliyunid_ticket` 的 Value 取；
也可以粘整段 `Cookie:` 头，或用 `@文件` 读。

**仅限装了 anything-analyzer 的环境**：`python refresh_ticket.py` 可全自动。
细节见 [../references/AUTH.md](../references/AUTH.md)。
细节见 [../references/AUTH.md](../references/AUTH.md)。

**上传视频 → 转写 → 字幕 + 总结**（一条命令）：

```bash
python video.py 会议.mp4 --out-dir ./out
# 生成：会议_原文.srt / .md、会议_summary.md / _summary.json
```

**上传视频 → 转写 → 拿 SRT**（一条命令）：

```bash
python upload.py 会议.mp4 --dir "工作/odoo" --wait --format srt --out-dir ./out
```

**已有记录批量导出字幕**：

```bash
python search.py 周会            # 先找 ID
python batch_export.py ID1 ID2 ID3 --format srt --out-dir ./out
```

## 注意

- `upload.py --dir` 找不到文件夹会**报错**，不会静默落到根目录
- `delete_trans.py` 只能软删（服务端拒绝永久删除）
- `batch_export.py` 每条之间默认等 8 秒，避开 `EPO.RequestTooFast`
- `meeting.py create` 会建**真实会议**并开始录音，用完必须 `stop`
- `export.py` 报「未返回文件」通常是导出物还没生成，隔半分钟重跑即可
- `refresh_ticket.py` 只读打开抓包库，只打印 ticket 前 8 位
