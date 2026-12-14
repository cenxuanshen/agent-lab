"""CDP 采集骨架：连接用户自己登录的浏览器，低频采集公开可见岗位。

【合规与风险，务必先读】
- 默认关闭：必须显式设置 JOB_SCRAPING_ENABLED=1 才能运行，否则直接拒绝。
- 只连用户自己已登录的浏览器（CDP 端口），不破解、不绕过验证码、不伪造身份。
- 强制低频：每次请求之间固定 sleep，禁止并发，单次最多 N 条。
- 只采集公开可见的岗位展示信息，不采集他人隐私数据，不自动投递/打招呼。
- 仅用于个人求职研究；是否使用由用户自行判断并遵守目标网站的服务条款。
  本工具不对任何平台采取反制措施，也不提供绕过风控的能力。

技术说明：
  浏览器页面可能用字体加密显示薪资，直接抓 DOM 会得到错乱文本。
  因此方案是：在已登录会话里读取页面自身的 JSON 数据接口返回，
  再由本模块做字段规范化。接口路径/参数由使用者按页面实际情况配置，
  本骨架不内置任何站点专用端点，避免成为通用爬虫。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable

from job_config import Settings
from job_errors import ProviderError, ValidationError
from job_logging import log
from providers.base import Job

DATA = Path(__file__).resolve().parent.parent / "data"


class ScrapingDisabledError(ProviderError):
    code = "SCRAPING_DISABLED"


def _guard(settings: Settings) -> None:
    if os.getenv("JOB_SCRAPING_ENABLED", "0") != "1":
        raise ScrapingDisabledError(
            "站点采集默认关闭。如确需使用，请阅读本文件顶部合规说明后，"
            "自行设置 JOB_SCRAPING_ENABLED=1，并遵守目标网站条款。"
        )
    if not os.getenv("JOB_CDP_ENDPOINT"):
        raise ValidationError("缺少 JOB_CDP_ENDPOINT（用户自己浏览器的调试地址）")


class CDPJobCollector:
    """需要注入一个 fetch(url)->dict 的函数（由用户自己的 CDP 会话提供）。"""

    def __init__(self, settings: Settings, fetch: Callable[[str], dict]):
        _guard(settings)
        self.settings = settings
        self.fetch = fetch
        self.min_interval = float(os.getenv("JOB_SCRAPE_INTERVAL", "3"))
        self.max_items = int(os.getenv("JOB_SCRAPE_MAX", "20"))

    def collect(self, endpoint: str, title_hint: str = "") -> list[Job]:
        """从用户提供的 JSON 接口拉取并规范化；强制限速、限量。"""
        if not endpoint.startswith("http"):
            raise ValidationError("endpoint 必须是 http(s) 地址")
        log("scrape_start", "WARN", endpoint_host=endpoint.split("/")[2],
            interval=self.min_interval, max_items=self.max_items)
        time.sleep(self.min_interval)  # 强制限速，禁止并发调用
        payload = self.fetch(endpoint)
        items = payload.get("data") or payload.get("jobs") or []
        out: list[Job] = []
        for d in items[: self.max_items]:
            if not isinstance(d, dict):
                continue
            out.append(Job(
                company=str(d.get("company") or d.get("employer_name") or ""),
                title=str(d.get("title") or d.get("job_title") or title_hint),
                city=str(d.get("city") or ""),
                pay=str(d.get("pay") or "未标注"),
                deadline=str(d.get("deadline") or "未标注"),
                skills=tuple(d.get("skills") or []),
                url=str(d.get("url") or ""),
                source="cdp",
                raw_id=str(d.get("id") or ""),
            ))
        log("scrape_done", "WARN", count=len(out))
        return out
