#!/usr/bin/env python3
"""
AI News Daily Emailer
每天早上抓取最新 AI 新闻，生成精美 HTML 邮件，通过 QQ 邮箱 SMTP 发送。

使用方法:
    python ai_news_emailer.py          # 使用默认 config.json
    python ai_news_emailer.py --test   # 测试模式，不实际发送邮件
    python ai_news_emailer.py --dry-run  # 仅抓取新闻并打印，不发送邮件
"""

import json
import os
import sys
import time
import logging
import argparse
import smtplib
import ssl
from datetime import datetime, timezone, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import feedparser
import requests

# ---------------------------------------------------------------------------
# 禁用系统代理（避免代理配置导致的连接失败）
# ---------------------------------------------------------------------------
os.environ["no_proxy"] = "*"
os.environ["NO_PROXY"] = "*"

# ---------------------------------------------------------------------------
# 日志配置
# ---------------------------------------------------------------------------
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "emailer.log")
# 强制 stdout 使用 UTF-8（Windows 兼容）
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("ai_news_emailer")

# ---------------------------------------------------------------------------
# 路径 & 配置
# ---------------------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.json")

DEFAULT_CONFIG = {
    "email": {
        "smtp_server": "smtp.qq.com",
        "smtp_port": 465,
        "sender_email": "你的QQ号@qq.com",
        "sender_name": "AI News Daily",
        "auth_code": "你的QQ邮箱SMTP授权码",
        "recipients": [
            "1305761849@qq.com",
            "1934633054@qq.com",
        ],
    },
    "news": {
        "max_articles": 15,
        "request_timeout": 15,
    },
    "ai": {
        "enabled": False,
        "provider": "deepseek",
        "api_key": "",
        "api_base": "https://api.deepseek.com",
        "model": "deepseek-chat",
    },
}


def load_config() -> dict:
    """加载配置文件，不存在则从默认配置创建。"""
    if not os.path.exists(CONFIG_PATH):
        log.info("config.json 不存在，正在创建默认配置文件…")
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
        log.info(f"请编辑 {CONFIG_PATH} 填入你的邮箱和 SMTP 授权码，然后重新运行。")
        sys.exit(0)

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)
    # 合并默认值（保证新增字段有默认值）
    merged = {**DEFAULT_CONFIG, **config}
    merged["email"] = {**DEFAULT_CONFIG["email"], **config.get("email", {})}
    merged["news"] = {**DEFAULT_CONFIG["news"], **config.get("news", {})}
    merged["ai"] = {**DEFAULT_CONFIG["ai"], **config.get("ai", {})}
    return merged


# ---------------------------------------------------------------------------
# 新闻源定义
# ---------------------------------------------------------------------------
NEWS_SOURCES = [
    {
        "name": "ArXiv cs.AI",
        "url": "http://export.arxiv.org/rss/cs.AI",
        "category": "tech",
        "lang": "en",
    },
    {
        "name": "ArXiv cs.CL",
        "url": "http://export.arxiv.org/rss/cs.CL",
        "category": "tech",
        "lang": "en",
    },
    {
        "name": "TechCrunch AI",
        "url": "https://techcrunch.com/category/artificial-intelligence/feed/",
        "category": "industry",
        "lang": "en",
    },
    {
        "name": "MIT Tech Review AI",
        "url": "https://www.technologyreview.com/feed/",
        "category": "tech",
        "lang": "en",
    },
    {
        "name": "VentureBeat AI",
        "url": "https://venturebeat.com/category/ai/feed/",
        "category": "industry",
        "lang": "en",
    },
    {
        "name": "机器之心",
        "url": "https://www.jiqizhixin.com/rss",
        "category": "china",
        "lang": "zh",
    },
    {
        "name": "量子位",
        "url": "https://www.qbitai.com/feed",
        "category": "china",
        "lang": "zh",
    },
]

# Hacker News 通过 Algolia API 搜索 AI 相关内容
HN_SEARCH_QUERIES = [
    "artificial intelligence",
    "large language model",
    "OpenAI",
    "GPT",
    "machine learning",
]


def fetch_hackernews_ai(timeout: int = 15) -> list[dict]:
    """通过 Algolia HN API 搜索 AI 相关的热门帖子。"""
    articles = []
    seen_ids = set()

    for query in HN_SEARCH_QUERIES:
        try:
            url = "https://hn.algolia.com/api/v1/search"
            params = {
                "query": query,
                "tags": "story",
                "hitsPerPage": 5,
                "numericFilters": "created_at_i>{}".format(
                    int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp())
                ),
            }
            resp = requests.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()

            for hit in data.get("hits", []):
                object_id = hit.get("objectID")
                if object_id in seen_ids:
                    continue
                seen_ids.add(object_id)

                title = hit.get("title", "")
                if not title:
                    continue

                hn_url = f"https://news.ycombinator.com/item?id={object_id}"
                article_url = hit.get("url") or hn_url
                articles.append({
                    "title": title,
                    "summary": f"HN Points: {hit.get('points', 0)} | Comments: {hit.get('num_comments', 0)}",
                    "url": article_url,
                    "source": "Hacker News",
                    "category": "industry",
                    "lang": "en",
                    "published": hit.get("created_at", ""),
                })
        except Exception as e:
            log.warning(f"Hacker News 搜索 '{query}' 失败: {e}")

    # 去重，按热度排序
    articles.sort(key=lambda a: int(a["summary"].split("Points: ")[-1].split(" ")[0]) if "Points: " in a["summary"] else 0, reverse=True)
    return articles[:8]


def fetch_rss_source(source: dict, timeout: int = 15) -> list[dict]:
    """抓取单个 RSS 源，返回文章列表。"""
    articles = []
    try:
        # 使用 requests 获取内容（更好地处理 SSL），然后交给 feedparser 解析
        resp = requests.get(
            source["url"],
            headers={"User-Agent": "AI-News-Emailer/1.0"},
            timeout=timeout,
            verify=True,
        )
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
        if feed.bozo and not feed.entries:
            log.warning(f"RSS 解析警告 [{source['name']}]: {feed.bozo_exception}")
            return articles

        for entry in feed.entries[:8]:
            title = entry.get("title", "").strip()
            if not title:
                continue

            summary = ""
            if hasattr(entry, "summary"):
                summary = _strip_html(entry.summary)[:200]
            elif hasattr(entry, "description"):
                summary = _strip_html(entry.description)[:200]

            published = entry.get("published", "") or entry.get("updated", "")

            articles.append({
                "title": title,
                "summary": summary,
                "url": entry.get("link", ""),
                "source": source["name"],
                "category": source["category"],
                "lang": source["lang"],
                "published": published,
            })
    except Exception as e:
        log.warning(f"抓取 {source['name']} 失败: {e}")

    return articles


def _strip_html(text: str) -> str:
    """去除 HTML 标签，保留纯文本。"""
    import re
    clean = re.compile(r"<[^>]+>")
    return clean.sub("", text).strip()


def fetch_all_news(config: dict) -> list[dict]:
    """并发抓取所有新闻源，返回合并后的文章列表。"""
    timeout = config["news"].get("request_timeout", 15)
    all_articles = []

    # 并发抓取 RSS 源
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {
            executor.submit(fetch_rss_source, src, timeout): src["name"]
            for src in NEWS_SOURCES
        }
        # 额外加入 Hacker News
        futures[executor.submit(fetch_hackernews_ai, timeout)] = "Hacker News"

        for future in as_completed(futures):
            name = futures[future]
            try:
                result = future.result()
                all_articles.extend(result)
                log.info(f"  [OK] {name}: {len(result)} 条")
            except Exception as e:
                log.warning(f"  ✗ {name}: {e}")

    # 去重（基于 URL）
    seen_urls = set()
    unique = []
    for a in all_articles:
        if a["url"] and a["url"] not in seen_urls:
            seen_urls.add(a["url"])
            unique.append(a)
        elif not a["url"]:
            unique.append(a)

    log.info(f"共获取 {len(unique)} 条去重后的新闻")
    return unique


# ---------------------------------------------------------------------------
# AI 摘要（支持 Claude / DeepSeek / OpenAI 兼容 API）
# ---------------------------------------------------------------------------
def summarize_with_ai(articles: list[dict], config: dict) -> list[dict]:
    """使用 AI 对新闻进行智能筛选、翻译和摘要。

    支持 Anthropic Claude API 和 OpenAI 兼容 API（DeepSeek 等）。
    如果未启用 AI 或 API key 为空，则直接返回原始文章。
    """
    ai_config = config.get("ai", {})
    if not ai_config.get("enabled") or not ai_config.get("api_key"):
        return articles

    try:
        # 构建 prompt
        articles_text = "\n\n".join(
            f"[{i+1}] 标题: {a['title']}\n"
            f"来源: {a['source']}\n"
            f"原文摘要: {a['summary'][:200]}\n"
            f"链接: {a['url']}\n"
            f"语言: {a['lang']}"
            for i, a in enumerate(articles[:40])
        )

        system_prompt = """你是一位资深 AI 新闻编辑，负责为中文读者制作每日 AI 新闻早报。"""

        user_prompt = f"""从以下今日 AI 新闻列表中，精选 **10-15 条最重要** 的新闻，进行中文翻译和深度总结。

## 要求
1. **标题翻译**: 英文标题翻译成简洁的中文标题；中文标题保留原样或稍作润色
2. **详细摘要**: 用 100-200 字写一段完整的摘要，包含：
   - 发生了什么（事件核心）
   - 为什么重要（背景和影响）
   - 关键数字/数据（如果有）
   - 涉及的公司/人物/技术
3. **保留原始信息**: 保留英文原标题（title_en）、原文链接（url）、来源（source）
4. **分类**: industry（行业动态）、tech（技术前沿）、china（国内资讯）
5. **去重**: 同一事件的重复报道只保留一条
6. **重要性排序**: 最重磅的排前面

## 输出格式（严格 JSON 数组，不要其他文字）
[
  {{
    "title_cn": "中文标题",
    "title_en": "Original English Title",
    "summary_cn": "100-200字的详细中文摘要，包含事件核心、背景影响、关键信息",
    "url": "原文链接",
    "source": "来源名称",
    "category": "industry/tech/china"
  }}
]

## 今日新闻列表
{articles_text}"""

        provider = ai_config.get("provider", "claude")
        if provider == "deepseek" or provider == "openai":
            result = _call_openai_compatible(ai_config, system_prompt, user_prompt)
        else:
            result = _call_anthropic(ai_config, system_prompt, user_prompt)

        if result:
            return result

    except Exception as e:
        log.warning(f"AI 摘要失败，使用原始新闻: {e}")

    return articles


def _call_anthropic(ai_config: dict, system_prompt: str, user_prompt: str) -> list[dict] | None:
    """调用 Anthropic Claude API。"""
    api_base = ai_config.get("api_base", "https://api.anthropic.com")
    resp = requests.post(
        f"{api_base}/v1/messages",
        headers={
            "x-api-key": ai_config["api_key"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": ai_config.get("model", "claude-haiku-4-5-20251001"),
            "max_tokens": 16384,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        },
        timeout=90,
    )
    resp.raise_for_status()
    data = resp.json()
    content = data["content"][0]["text"]
    return _parse_json_response(content)


def _call_openai_compatible(ai_config: dict, system_prompt: str, user_prompt: str) -> list[dict] | None:
    """调用 OpenAI 兼容 API（DeepSeek 等）。"""
    api_base = ai_config.get("api_base", "https://api.deepseek.com")
    resp = requests.post(
        f"{api_base}/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {ai_config['api_key']}",
            "Content-Type": "application/json",
        },
        json={
            "model": ai_config.get("model", "deepseek-chat"),
            "max_tokens": 16384,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        },
        timeout=90,
    )
    resp.raise_for_status()
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    return _parse_json_response(content)


def _parse_json_response(text: str) -> list[dict] | None:
    """从 AI 回复中提取 JSON 数组。"""
    import re
    json_match = re.search(r"\[.*\]", text, re.DOTALL)
    if json_match:
        result = json.loads(json_match.group())
        log.info(f"AI 摘要完成，精选出 {len(result)} 条新闻")
        return result
    log.warning("AI 回复中未找到有效 JSON")
    return None


# ---------------------------------------------------------------------------
# 邮件 HTML 模板
# ---------------------------------------------------------------------------
EMAIL_CSS = """
<style>
  body { margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif; background: #f5f5f5; color: #333; }
  .container { max-width: 640px; margin: 0 auto; background: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
  .header { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); padding: 32px 24px; text-align: center; }
  .header h1 { margin: 0; color: #fff; font-size: 26px; font-weight: 700; }
  .header .date { color: rgba(255,255,255,0.85); font-size: 14px; margin-top: 8px; }
  .body { padding: 24px; }
  .section-title { font-size: 18px; font-weight: 700; margin: 24px 0 12px; padding-bottom: 8px; border-bottom: 2px solid #eee; }
  .section-title:first-child { margin-top: 0; }
  .article { padding: 14px 0; border-bottom: 1px solid #f0f0f0; }
  .article:last-child { border-bottom: none; }
  .article .title { font-size: 15px; font-weight: 600; line-height: 1.5; }
  .article .title a { color: #333; text-decoration: none; }
  .article .title a:hover { color: #667eea; }
  .article .title-en { font-size: 12px; color: #999; margin-top: 2px; font-style: italic; }
  .article .summary { font-size: 13px; color: #666; margin-top: 4px; line-height: 1.6; }
  .article .meta { font-size: 12px; color: #999; margin-top: 6px; }
  .article .meta .source { color: #667eea; font-weight: 500; }
  .article .tag { display: inline-block; font-size: 11px; padding: 2px 8px; border-radius: 10px; margin-left: 8px; color: #fff; }
  .tag-industry { background: #f59e0b; }
  .tag-tech { background: #3b82f6; }
  .tag-china { background: #ef4444; }
  .footer { background: #fafafa; padding: 20px 24px; text-align: center; font-size: 12px; color: #999; line-height: 1.8; }
  .footer a { color: #667eea; }
  .stats { padding: 12px 24px; background: #f0f4ff; font-size: 13px; color: #555; text-align: center; }
</style>
"""

CATEGORY_ICONS = {
    "industry": "📊",
    "tech": "🔬",
    "china": "🇨🇳",
    "top": "🔥",
}

CATEGORY_LABELS = {
    "industry": "行业动态",
    "tech": "技术前沿",
    "china": "国内资讯",
    "top": "今日头条",
}

TAG_CLASS = {
    "industry": "tag-industry",
    "tech": "tag-tech",
    "china": "tag-china",
}


def build_html_email(articles: list[dict], date_str: str) -> str:
    """构建 HTML 邮件内容。"""
    # 按分类分组
    groups: dict[str, list[dict]] = {"top": [], "industry": [], "tech": [], "china": []}
    for a in articles:
        cat = a.get("category", "tech")
        if cat not in groups:
            cat = "tech"
        groups[cat].append(a)

    # 每个分类取前几条作为"头条"
    top_picks = []
    for cat in ["industry", "tech", "china"]:
        top_picks.extend(groups[cat][:1])
    groups["top"] = top_picks
    for cat in ["industry", "tech", "china"]:
        groups[cat] = groups[cat][1:] if len(groups[cat]) > 1 else []

    def render_article(a: dict) -> str:
        # AI 摘要模式：中文标题 + 英文副标题 + 中文摘要
        title_cn = a.get("title_cn") or a.get("title", "Untitled")
        title_en = a.get("title_en") or ("" if a.get("title_cn") else "")
        # 如果没有 AI 摘要，fallback 到原始标题
        if not a.get("title_cn") and not a.get("title_en"):
            title_cn = a.get("title", "Untitled")
            title_en = ""

        summary = a.get("summary_cn") or a.get("summary", "")
        url = a.get("url", "#")
        source = a.get("source", "")
        cat = a.get("category", "tech")
        if cat not in TAG_CLASS:
            cat = "tech"
        tag_label = CATEGORY_LABELS.get(cat, cat)
        tag_cls = TAG_CLASS.get(cat, "")

        # 标题行：中文标题 + 分类标签
        title_html = f'<a href="{url}" target="_blank" rel="noopener">{_escape_html(title_cn)}</a>'
        title_html += f'<span class="tag {tag_cls}">{tag_label}</span>'

        # 英文副标题（如果存在且与中文标题不同）
        subtitle_html = ""
        if title_en and title_en.lower() != title_cn.lower():
            subtitle_html = f'<div class="title-en">{_escape_html(title_en)}</div>'

        return f"""
        <div class="article">
          <div class="title">{title_html}</div>
          {subtitle_html}
          {"<div class='summary'>" + _escape_html(summary) + "</div>" if summary else ""}
          <div class="meta">📰 <span class="source">{_escape_html(source)}</span>{" — <a href='" + _escape_html(url) + "' target='_blank' rel='noopener' style='color:#999;'>阅读原文</a>" if url else ""}</div>
        </div>"""

    html_parts = [EMAIL_CSS]
    html_parts.append('<div class="container">')

    # Header
    html_parts.append(f"""
    <div class="header">
      <h1>🤖 AI 新闻早报</h1>
      <div class="date">{date_str}</div>
    </div>""")

    # Stats
    total = sum(len(v) for v in groups.values())
    html_parts.append(f'<div class="stats">今日精选 <strong>{total}</strong> 条 AI 新闻，涵盖行业动态、技术前沿与国内资讯</div>')

    # Body
    html_parts.append('<div class="body">')
    for cat in ["top", "industry", "tech", "china"]:
        items = groups[cat]
        if not items:
            continue
        icon = CATEGORY_ICONS.get(cat, "📌")
        label = CATEGORY_LABELS.get(cat, cat)
        html_parts.append(f'<div class="section-title">{icon} {label}</div>')
        for a in items:
            html_parts.append(render_article(a))
    html_parts.append("</div>")

    # Footer
    html_parts.append(f"""
    <div class="footer">
      本邮件由 AI News Emailer 自动生成<br>
      数据来源: ArXiv, TechCrunch, Hacker News, MIT Tech Review, VentureBeat, 机器之心, 量子位<br>
      如有问题请联系发件人 | <a href="https://github.com">View on GitHub</a>
    </div>""")

    html_parts.append("</div>")
    return "\n".join(html_parts)


def _escape_html(text: str) -> str:
    """转义 HTML 特殊字符。"""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ---------------------------------------------------------------------------
# 邮件发送
# ---------------------------------------------------------------------------
def send_email(html_content: str, config: dict, date_str: str) -> bool:
    """通过 QQ SMTP 发送 HTML 邮件。"""
    email_cfg = config["email"]

    sender = email_cfg["sender_email"]
    auth_code = email_cfg["auth_code"]
    sender_name = email_cfg.get("sender_name", "AI News Daily")
    recipients = email_cfg.get("recipients", [])

    if not recipients:
        log.error("没有配置收件人，请在 config.json 中设置 email.recipients")
        return False

    if "你的QQ号" in sender or "你的QQ邮箱" in auth_code:
        log.error("请先在 config.json 中配置正确的邮箱地址和 SMTP 授权码")
        return False

    # 构建邮件
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"🤖 AI 新闻早报 | {date_str}"
    msg["From"] = f"{sender_name} <{sender}>"
    msg["To"] = ", ".join(recipients)

    # 纯文本备用
    plain_text = f"AI 新闻早报 - {date_str}\n\n请使用支持 HTML 的邮件客户端查看。\n"
    msg.attach(MIMEText(plain_text, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(
            email_cfg["smtp_server"], email_cfg["smtp_port"], context=context, timeout=30
        ) as server:
            server.login(sender, auth_code)
            server.sendmail(sender, recipients, msg.as_string())
        log.info(f"邮件发送成功 → {', '.join(recipients)}")
        return True
    except smtplib.SMTPAuthenticationError:
        log.error("SMTP 认证失败！请检查 QQ 邮箱地址和 SMTP 授权码是否正确。")
        log.error("授权码获取: QQ邮箱 → 设置 → 账户 → POP3/SMTP服务 → 开启 → 获取授权码")
        return False
    except Exception as e:
        log.error(f"邮件发送失败: {e}")
        return False


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    global CONFIG_PATH

    parser = argparse.ArgumentParser(description="AI News Daily Emailer")
    parser.add_argument("--test", action="store_true", help="测试模式：抓取新闻但不发送邮件")
    parser.add_argument("--dry-run", action="store_true", help="仅抓取并打印新闻，不发送邮件")
    parser.add_argument("--config", default=CONFIG_PATH, help="配置文件路径")
    args = parser.parse_args()

    CONFIG_PATH = args.config

    log.info("=" * 60)
    log.info("AI News Daily Emailer 启动")

    # 加载配置
    config = load_config()

    # 获取今天的日期字符串
    tz = timezone(timedelta(hours=8))  # 北京时间
    now = datetime.now(tz)
    date_str = now.strftime("%Y年%m月%d日 %A")

    # 抓取新闻
    log.info("正在抓取最新 AI 新闻…")
    articles = fetch_all_news(config)

    if not articles:
        log.warning("没有抓到任何新闻，请检查网络连接或 RSS 源是否可用。")
        # 即使没有新闻也发送一封通知邮件
        articles = [{
            "title": "今日暂无新闻更新",
            "summary": "可能由于网络问题或 RSS 源暂时不可用，请稍后重试。",
            "url": "",
            "source": "System",
            "category": "top",
            "lang": "zh",
            "published": now.isoformat(),
        }]

    # AI 智能摘要（可选）
    if config.get("ai", {}).get("enabled"):
        log.info("正在使用 AI 进行智能筛选和摘要…")
        articles = summarize_with_ai(articles, config)

    # 限制数量
    max_articles = config["news"].get("max_articles", 15)
    articles = articles[:max_articles]

    # 生成 HTML 邮件
    html = build_html_email(articles, date_str)

    if args.dry_run:
        log.info("=== DRY RUN: 以下是将要发送的新闻 ===")
        for i, a in enumerate(articles, 1):
            log.info(f"  [{i}] [{a.get('category','?')}] {a.get('title_cn') or a.get('title', 'Untitled')} — {a.get('source','')}")
        log.info("=== DRY RUN 结束 ===")
        return

    if args.test:
        log.info("=== TEST MODE: 邮件内容已生成，但不会实际发送 ===")
        # 保存 HTML 预览
        preview_path = os.path.join(SCRIPT_DIR, "email_preview.html")
        with open(preview_path, "w", encoding="utf-8") as f:
            f.write(html)
        log.info(f"HTML 预览已保存到: {preview_path}")
        return

    # 发送邮件
    success = send_email(html, config, date_str)

    if success:
        log.info("任务完成！")
    else:
        log.error("任务失败，请检查日志。")
        sys.exit(1)


if __name__ == "__main__":
    main()
