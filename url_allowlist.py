#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
公开信源白名单校验与访问留痕模块 (Public Allowlist & Access Audit Logger)
- 仅允许访问公开可访问的官方交易所、监管机构及公开资讯页面；
- 显式拦截需付费墙/授权订阅或强反爬商业媒体域名；
- 每次请求前记录实际请求域名与 allowlist 判定结果，形成可审计日志。
"""

import json
import os
import urllib.parse
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# 显式禁止自动化采集的付费墙/授权/强反爬域名（改由人工定向查阅或官方授权渠道）
BLOCKED_PAYWALL_DOMAINS = {
    "bloomberg.com",
    "bnnbloomberg.ca",
    "bloomberglaw.com",
    "bloomberg.co.jp",
    "spglobal.com",
    "platts.com",
    "ft.com",
    "fnlondon.com",
    "wsj.com",
    "barrons.com",
    "economist.com",
    "business-standard.com",
    "marketscreener.com",
    "jse.co.za",
    "ncdex.com",
    "mcxindia.com",
    "bursamalaysia.com",
    "moex.com",
    "icexindia.com",
}

# 显式允许的公开可访问域名白名单（官方交易所、监管机构、行业协会及公开资讯聚合）
PUBLIC_ALLOWED_DOMAINS = {
    # 一类主责公开源
    "cftc.gov",
    "cmegroup.com",
    "ice.com",
    "lme.com",
    "fia.org",
    "dmist-standards.org",
    "newsnow.co.uk",
    "newsnow.com",
    "finance.yahoo.com",
    "yahoo.com",
    "nasdaq.com",
    "sebi.gov.in",
    "sec.gov",
    "fca.org.uk",
    "isda.org",
    "nfa.futures.org",
    "esma.europa.eu",
    "economictimes.indiatimes.com",
    "iosco.org",
    "fow.com",
    "mondovisione.com",
    # 二类公开源
    "bafin.de",
    "sfc.hk",
    "sc.com.my",
    "asic.gov.au",
    "apra.gov.au",
    "mas.gov.sg",
    "fsa.go.jp",
    "fsb.org",
    "bankofengland.co.uk",
    "leba.org.uk",
    "db.com",
    "flow.db.com",
    "world-exchanges.org",
    "borsaistanbul.com",
    "krx.co.kr",
    "global.krx.co.kr",
    "sgx.com",
    "m-x.ca",
    "boxoptions.com",
    "hkex.com.hk",
    "taifex.com.tw",
    "tradingview.com",
    "barchart.com",
    # 三类公开交易所源
    "euronext.com",
    "live.euronext.com",
    "eurex.com",
    "dbag.com",
    "lseg.com",
    "cboe.com",
    "ir.cboe.com",
    "miaxglobal.com",
    "nadex.com",
    "nodalexchange.com",
    "memx.com",
    "eex.com",
    "dubaimerc.com",
    "jpx.co.jp",
    "tfx.co.jp",
    "asx.com.au",
    "b3.com.br",
    "matbarofex.com.ar",
    "bseindia.com",
    "tfex.co.th",
    # 公开新闻检索 RSS 端点（仅用于公开新闻条目检索，不做任何编码直解）
    "bing.com",
    "news.google.com",
    "reuters.com",
    "cnbc.com",
    "prnewswire.com",
    "globenewswire.com",
    "businesswire.com",
    "fxstreet.com",
    "investing.com",
    "kitco.com",
    "oilprice.com",
    "rigzone.com",
    "agricensus.com",
    "fastmarkets.com",
    "mining.com",
    "hellenicshippingnews.com",
    "tradewindsnews.com",
    "splash247.com",
    "argusmedia.com",
    "enerdata.net",
}


def _extract_host(url: str) -> str:
    try:
        parsed = urllib.parse.urlparse(url.strip())
        if parsed.scheme.lower() not in ("http", "https"):
            return ""
        return parsed.netloc.lower().split(":")[0]
    except Exception:
        return ""


def _host_matches(host: str, domain_set: set) -> bool:
    if not host:
        return False
    for d in domain_set:
        if host == d or host.endswith("." + d):
            return True
    return False


def is_url_allowed(url: str) -> tuple[bool, str, str]:
    """校验 URL 是否属于公开白名单且不在付费墙拦截列表内。返回 (allowed, host, reason)。"""
    host = _extract_host(url)
    if not host:
        return False, "", "invalid_scheme_or_host"
    if _host_matches(host, BLOCKED_PAYWALL_DOMAINS):
        return False, host, "blocked_paywall_or_restricted_domain"
    if _host_matches(host, PUBLIC_ALLOWED_DOMAINS):
        return True, host, "allowed_public_domain"
    return False, host, "not_in_public_allowlist"


def validate_and_log_url(url: str, caller: str = "unknown", log_dir: str | None = None) -> bool:
    """校验 URL 并追加写入访问留痕日志 access_audit.jsonl。"""
    allowed, host, reason = is_url_allowed(url)
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "caller": caller,
        "domain": host,
        "url": url,
        "decision": "ALLOW" if allowed else "DENY",
        "reason": reason,
    }
    line = json.dumps(record, ensure_ascii=False)
    targets = [os.path.join(SCRIPT_DIR, "access_audit.jsonl")]
    if log_dir and os.path.isdir(log_dir):
        p = os.path.join(log_dir, "access_audit.jsonl")
        if os.path.abspath(p) != os.path.abspath(targets[0]):
            targets.append(p)
    for path in targets:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
    if not allowed:
        print(f"    [ALLOWLIST DENY] ({caller}) domain={host or 'N/A'} reason={reason} url={url}")
    return allowed
