# 🤖 AI News Daily Emailer

每天早上自动抓取最新 AI 新闻，生成精美邮件，发送到你和你朋友的 QQ 邮箱。

## 功能特性

- 📡 **多源抓取**: ArXiv、TechCrunch、Hacker News、MIT Tech Review、VentureBeat、机器之心、量子位
- 🤖 **AI 智能摘要**: 可选接入 Claude API，自动筛选和生成中文摘要
- 🎨 **精美 HTML 邮件**: 按分类整理，支持桌面和移动端邮件客户端
- ⏰ **定时发送**: 每天早 8:00 通过 Windows 计划任务自动执行
- 📝 **完整日志**: 记录每次运行状态，方便排查问题

## 快速开始

### 1. 获取 QQ 邮箱 SMTP 授权码

> ⚠️ **必须先完成此步骤，否则无法发送邮件！**

1. 登录 [QQ 邮箱](https://mail.qq.com)
2. 点击 **设置** → **账户**
3. 找到 **POP3/IMAP/SMTP/Exchange/CardDAV/CalDAV服务**
4. 点击 **SMTP 服务** 旁边的「开启」
5. 按照提示发送短信验证
6. 复制生成的 **16 位授权码**（例如：`abcdefghijklmnop`）

### 2. 配置邮箱信息

编辑 `config.json`，填入以下信息：

```json
{
  "email": {
    "sender_email": "你的QQ号@qq.com",
    "auth_code": "你刚才获取的16位授权码",
    ...
  }
}
```

`recipients` 已经填好了两个收件人地址，无需修改。

### 3. 安装 Python 依赖

```powershell
pip install -r requirements.txt
```

### 4. 测试运行

```powershell
# 仅抓取新闻，不发送邮件（查看抓取效果）
python ai_news_emailer.py --dry-run

# 抓取新闻并生成 HTML 预览，不实际发送
python ai_news_emailer.py --test

# 正式发送邮件
python ai_news_emailer.py
```

### 5. 设置每天 8:00 定时任务

以**管理员身份**打开 PowerShell，运行：

```powershell
cd C:\Users\13057\ai-news-emailer
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
.\setup_scheduler.ps1
```

## 文件说明

```
ai-news-emailer/
├── ai_news_emailer.py    # 主程序
├── config.json           # 配置文件（邮箱、AI API等）
├── requirements.txt      # Python 依赖
├── setup_scheduler.ps1   # Windows 计划任务一键配置
└── README.md             # 本文件
```

运行时生成：
- `emailer.log` — 运行日志
- `email_preview.html` — 邮件预览（测试模式）
- `scheduler_run.log` — 计划任务运行日志

## 可选：启用 AI 智能摘要

如果你有 Claude API Key，可以在 `config.json` 中配置：

```json
{
  "ai": {
    "enabled": true,
    "provider": "claude",
    "api_key": "sk-ant-xxx你的API密钥",
    "model": "claude-haiku-4-5-20251001"
  }
}
```

启用后，Claude 会自动：
- 从所有新闻中筛选最重要的 10-15 条
- 为每条新闻生成精炼的中文摘要
- 按类别整理

不启用 AI 也没关系，脚本会直接使用 RSS 原文的标题和摘要。

## 管理计划任务

```powershell
# 查看任务
Get-ScheduledTask "AI News Daily Emailer"

# 手动运行一次
Start-ScheduledTask -TaskName "AI News Daily Emailer"

# 查看最近运行结果
Get-ScheduledTaskInfo -TaskName "AI News Daily Emailer"

# 删除任务
Unregister-ScheduledTask -TaskName "AI News Daily Emailer" -Confirm:$false
```

也可通过 `taskschd.msc` 图形界面管理。

## 常见问题

**Q: 邮件发送失败，提示认证错误？**
A: 检查 `auth_code` 是否是 QQ 邮箱的 SMTP 授权码（不是 QQ 密码！），授权码是 16 位英文字母。

**Q: 计划任务没有运行？**
A: 检查 `scheduler_run.log` 日志文件，确认 Python 路径和脚本路径正确。确保电脑在设定时间是开机/唤醒状态。

**Q: 某些 RSS 源抓取失败？**
A: 部分 RSS 源可能被墙或暂时不可用。脚本会自动跳过失败的源，不影响其他源的抓取和邮件发送。
