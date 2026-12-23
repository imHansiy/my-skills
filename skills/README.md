# Skills Index

当前技能：

- `my-template-skill`：模板技能，可复制后改名扩展。
- `hailing-illustrations`：中文文章、博客、教程和业务知识生成/整理时自动规划并生成“海灵”风格正文配图。
- `odoo-dev-assistant`：Odoo 开发与运维总入口技能。当前已包含四个 workflow：
  - 重置 Odoo 登录用户 `admin` 密码
  - 生成或维护 Odoo 模块文档与 `static/description/index.html`
  - 恢复 Odoo.sh 备份并配置 `odoo.conf`
- `qwen3-tts-daggr-ui`：HuggingFace Space `Qwen3-TTS-Daggr-UI` 的声音克隆 / 语音合成 / 音色设计 / 音频转写。该 Space 不是 Gradio，走自定义 WebSocket 节点图协议，封装为 `scripts/qwen3tts.py` CLI。
- `edgeone-auto-register`：纯协议自动注册腾讯 EdgeOne 账号并开通 Makers、创建 Models API Key，支持查询/探活与 `--provision-out` 供其他技能集成；同时提供官方 `zhuque-ai-detect-skill` 的无侵入自动补号包装脚本 `scripts/zhuque_auto.py`（官方 skill 保持原样、可随时更新）。
- `tingwu-python`：通义听悟非官方 Python SDK / CLI 与脚本集，覆盖上传转写、导出、文件夹、实时记录、翻译、AI 实验室、文本润色、收藏、分享、回收站、记录与 OpenAPI。
- `tingwu-protocol-login`：通义听悟（tingwu.aliyun.com）纯协议登录与每日签到，支持扫码、阿里云账密与短信登录；默认复用已保存 cookie，并把 `login_aliyunid_ticket` 写入 `~/.tingwu/ticket.json` 供 `tingwu-python` 使用。
