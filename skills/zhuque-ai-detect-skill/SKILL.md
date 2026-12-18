---
name: zhuque-ai-detect-skill
description: 用腾讯朱雀检测 AI 生成特征。文本默认走 EdgeOne Makers API，支持分段评分、批量查稿和两版对照；未配置 Key、Key 失效或额度耗尽时自动调用 edgeone-auto-register 注册新 EdgeOne 账号并换用新 API Key。企业 Pro 支持文本和图片。需要网页版或视频检测时提供朱雀官网链接，供用户手动操作。
---

# 朱雀 AI 检测

先确定用户要检测的内容和通道。只提交用户指定的材料。检测需要将这些材料发给腾讯。

| 请求 | 通道 |
| --- | --- |
| 文本、分段评分、批量文本、两版稿件对照 | 默认走普通 [Makers API](references/api.md)。未配置 Key、Key 无效或额度/鉴权失败时，脚本会自动调用 `edgeone-auto-register` 技能注册新 EdgeOne 账号、创建新 Makers API Key 并重试。也可在已安装的 Skill 目录打开终端运行 `python3 scripts/zhuque.py setup` 手动配置固定 Key，Windows PowerShell 使用 `py -3 .\scripts\zhuque.py setup`。配置有问题时用 `doctor` 查看原因 |
| 明确指定官网或浏览器 | 提供[文本检测](https://matrix.tencent.com/ai-detect/ai_gen_txt)或[图片与视频检测](https://matrix.tencent.com/ai-detect/ai_gen)链接，由用户手动检测 |
| 图片或视频，未指定企业 Pro | 提供[官网手动检测链接](https://matrix.tencent.com/ai-detect/ai_gen) |
| 明确指定企业 Pro | [Pro API](references/api.md)，支持同步检测文本和图片，可逐项批量。这个通道按次计费 |

网页版只提供链接。不调用浏览器工具，不代填、上传、点击或提交。API 提交失败时说明状态，由用户决定是否重试或手动检测。

## 自动补号（EdgeOne Makers）

普通 Makers 通道自带自动补号，无需先运行 `setup`：

- 自动注册逻辑已内置于本 skill 的 `scripts/edgeone_register.py`，安装本 skill 即可使用；
  也可以另装独立的 `edgeone-auto-register` skill，脚本会优先使用同级
  `<skills-root>/edgeone-auto-register/scripts/register.py`（常见 skills 根目录包括
  `~/.claude/skills/`、`~/.agents/skills/`、`~/.cursor/skills/`、`~/.codex/skills/`）。
  也可用环境变量 `ZHUQUE_AUTO_REGISTER_SCRIPT` 或 `EDGEONE_REGISTER_SCRIPT`
  指定注册脚本的绝对路径。
- 自动注册需要临时邮箱环境变量（环境变量或项目 `.env`）：
  `CFTEMP_BASE_URL`、`CFTEMP_ADMIN_AUTH`，可选 `CFTEMP_SITE_PASSWORD`。
- 触发条件与行为：
  1. 未配置 `MAKERS_MODELS_KEY` 或本地配置无效（`missing_config` / `invalid_config`）：
     首次提交前自动注册新账号并创建 Makers Key。
  2. 检测请求返回 `authentication`（HTTP 401 / API Key 无效）或 `quota`
     （HTTP 402 / 额度或余额不可用）：自动注册新账号、获取新 Key，写入
     `~/.config/zhuque-detect/credentials.json` 的 `MAKERS_MODELS_KEY`，
     然后用新 Key 重试当前稿件。
  3. 批量检测中途换 Key 后继续处理剩余稿件；每次进程最多自动补号 2 次。
- 设置 `ZHUQUE_AUTO_REGISTER=0` 可关闭自动补号（恢复为原始报错行为）。
- 环境变量 `MAKERS_MODELS_KEY` 仍然优先于本地配置文件；自动补号会同步更新当前进程的
  环境变量与本机配置文件。若新开的终端仍被旧环境变量覆盖，请更新或取消该环境变量。
- 自动注册失败时报告 `auto_register_failed` / `auto_register_unavailable`，不展示子进程日志或凭据。不要把 Key、密码或 token 写进回复、日志或提交信息。

## 处理输入与结果

- 从本 Skill 目录定位 `scripts/zhuque.py`。Agent 在其他目录运行时，用脚本的绝对路径，并保留用户文件路径的原始指向。
- API 文本从标准输入或用户指定的 TXT、Markdown、DOCX 读取。保留原文和顺序。需要分段得分时加 `--paragraphs`，对照两版时用 `batch --compare`。
- 批量先用 `batch --dry-run` 检查明确列出的文件和数量，再逐项提交。报告中区分成功、失败与未提交。
- 标明来源。API 分开报告人工、AI 和疑似 AI 的内容占比，以及朱雀返回的分段标签和置信度。用户提供网页结果时，可根据其中可见的指标整理或对比。整体分数、段落置信度与内容占比是不同的指标。
- 默认不显示原文或段落摘录。报告可导出为 Markdown 或 JSON。将检测结论用作复核线索，结合其他证据判断来源。
