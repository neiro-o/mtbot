# diaoxin_bot

基于 NcatBot 的 QQ 群题库机器人。支持 `/search {keyword}`、小美分享链接上传、图片 OCR + 视觉解析搜题，并使用引用回复关联原消息。

## 配置

1. 将根目录 `config.example.yaml` 复制为 `config.yaml`，填写本机 NapCat 的 QQ 号、管理员 QQ 号、WebSocket 地址和令牌。`config.yaml` 已被 Git 忽略，不要提交真实令牌。
2. 编辑 `plugins/diaoxin/config.yaml`，将允许使用机器人的 QQ 群号加入 `group_whitelist`。空列表会拒绝所有群消息。
3. 将 `.env.example` 复制为项目根目录的 `.env`，配置 `DIAOXINXIN_USERNAME`、`DIAOXINXIN_PASSWORD` 和图片解析所需的 `OPENROUTER_API_KEY`。插件启动时会明确加载该文件。
4. 安装 `requirements.txt` 后运行 `python main.py` 启动项目；也可以使用 NcatBot CLI 执行 `ncatbot run`。开发模式使用 `ncatbot dev`。

机器人会回复 QQ 好友私聊；群临时会话等非好友私聊不会回复。不在白名单内的群消息也会直接忽略。
