#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
内参日报质量门禁 (report_quality_checker.py)

在 Wave 5 出报完成后、交付前执行，对照 WORKBUDDY_INSTRUCTIONS.md 的四大质量红线做机器校验：
  1. 三大板块严格归类（板块齐全且顺序正确）
  2. 编号全局绝对连续（[1]~[N]，与物理 PDF 文件名前缀一致，不跳号不断号）
  3. 标题字符红线（严格 15 ~ 35 字符）
  4. 正文字数红线（严格 150 ~ 220 字，按 中文字符数 + 英文单词数 计）

用法：
  python3 report_quality_checker.py --dir "<目标存证目录>"
  python3 report_quality_checker.py --dir "<目录>" --report "2026-10-29 国际大宗商品与衍生品市场日报.md"
"""

import os
import re
import sys
import json
import argparse
from pypdf import PdfReader
from extract_pdf_texts import detect_injection

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

TITLE_MIN, TITLE_MAX = 15, 35
BODY_MIN, BODY_MAX = 150, 220
CATEGORIES = ["一、交易所动态", "二、市场动态", "三、监管动态"]

# 常见通用缩写（允许出现在中文编译行文中的非 PDF 原文专名）
COMMON_ACRONYM_WHITELIST = {"AI", "API", "GDP", "CPI", "PPI", "ESG", "ETF", "IPO", "OTC", "USD", "RMB", "CNY", "PDF", "URL"}


def count_units(s: str) -> int:
    """字数计算标准：中文字符数 + 英文单词数"""
    return len(re.findall(r"[\u4e00-\u9fff]", s)) + len(re.findall(r"[A-Za-z]+", s))


# 来源引用行：> **来源**：[{site}]({source_url}) | **时间**：{publish_date}
SOURCE_LINE_RE = re.compile(
    r"^>\s*\*\*来源\*\*\s*[：:]\s*\[(.+?)\]\((.+?)\)\s*\|\s*\*\*时间\*\*\s*[：:]\s*(\S*)\s*$"
)


def parse_report(path: str):
    """
    解析日报 Markdown，返回条目列表。

    每个条目含 id / section / title / body，以及来源行的 site / url / date。
    来源行位于标题正下方、正文之前，解析时需跳过它，否则正文会被截断。
    """
    lines = open(path, encoding="utf-8").read().split("\n")
    entries, cur, section = [], None, None
    for ln in lines:
        m_sec = re.match(r"^##\s+(.+)$", ln)
        if m_sec:
            section = m_sec.group(1).strip()
        m = re.match(r"^### \[(\d+)\] (.+)$", ln)
        if m:
            if cur:
                entries.append(cur)
            cur = {"id": int(m.group(1)), "section": section, "title": m.group(2),
                   "body": "", "site": None, "url": None, "date": None}
            continue
        if cur is None:
            continue
        if ln.startswith("## ") or ln.startswith("---"):
            entries.append(cur)
            cur = None
            continue
        msrc = SOURCE_LINE_RE.match(ln)
        if msrc and cur["site"] is None and not cur["body"]:
            cur["site"], cur["url"], cur["date"] = msrc.group(1), msrc.group(2), msrc.group(3)
            continue
        if ln.startswith("> "):
            entries.append(cur)
            cur = None
            continue
        if ln.strip():
            cur["body"] += ln
    if cur:
        entries.append(cur)
    return entries


def _extract_pdf_text_checked(pdf_path: str) -> tuple[bool, str, str]:
    """校验 PDF 魔数并抽取原文文本。返回 (ok, text, err_msg)。"""
    if not os.path.exists(pdf_path):
        return False, "", "物理存证缺失"
    try:
        with open(pdf_path, "rb") as fb:
            if not fb.read(5).startswith(b"%PDF-"):
                return False, "", "PDF 文件头魔数校验失败"
        reader = PdfReader(pdf_path)
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
        return True, text, ""
    except Exception as e:
        return False, "", f"PDF 读取失败: {e}"


def _check_source_consistency(entry: dict, item_meta: dict, pdf_text: str) -> list[str]:
    """原文一致性校验：专名缩写与关键数字须可回溯至对应存证 PDF 或原始标题。"""
    errs = []
    if not pdf_text.strip():
        return errs
    haystack = (pdf_text + "\n" + (item_meta.get("original_title") or "")).lower()
    body = entry.get("body", "")

    # 1. 关键数字校验（排除日期如 11月6日 / 2026年 及 1~2 位纯整数序数）
    body_no_dates = re.sub(r"\d{4}年|\d{1,2}月\d{1,2}日", " ", body)
    for num_tok in set(re.findall(r"\b\d[\d,]*\.\d+\b|\b\d{1,3}(?:,\d{3})+\b", body_no_dates)):
        norm = num_tok.replace(",", "")
        if num_tok not in haystack and norm not in haystack.replace(",", ""):
            errs.append(f"[{entry['id']}] 正文数字 {num_tok!r} 无法回溯至对应存证 PDF 原文")

    # 2. 英文专名缩写校验（3位及以上全大写缩写，排除通用白名单）
    for acr in set(re.findall(r"\b[A-Z]{3,8}\b", body)):
        if acr in COMMON_ACRONYM_WHITELIST:
            continue
        if acr.lower() not in haystack:
            errs.append(f"[{entry['id']}] 正文专名缩写 {acr!r} 无法回溯至对应存证 PDF 原文")
    return errs


def run_quality_gate(target_dir: str, report_filename: str | None = None) -> tuple[bool, list[str], list[str]]:
    """执行 fail-closed 质量与内容安全门禁，返回 (passed, errors, warnings)。"""
    target = os.path.abspath(target_dir)
    report = report_filename
    if report is None:
        cands = [f for f in os.listdir(target) if "国际大宗商品与衍生品市场日报" in f and f.endswith(".md")]
        if not cands:
            return False, ["未找到日报文件，请用 --report 指定。"], []
        report = sorted(cands)[0]
    rp = os.path.join(target, report)
    if not os.path.exists(rp):
        return False, [f"日报文件不存在：{rp}"], []

    entries = parse_report(rp)
    errors, warnings = [], []

    if not entries:
        errors.append("日报条目数为 0")
        return False, errors, warnings

    # 红线 1：板块
    secs = []
    for e in entries:
        if e["section"] not in secs:
            secs.append(e["section"])
    for c in CATEGORIES:
        if c not in secs:
            errors.append(f"缺失板块：{c}")
    if secs != [c for c in CATEGORIES if c in secs]:
        errors.append(f"板块顺序异常：{secs}")

    # 红线 2：编号连续
    ids = [e["id"] for e in entries]
    if ids != list(range(1, len(ids) + 1)):
        errors.append(f"编号不连续：{ids}")

    # 编号与物理文件前缀一致 + 来源引用行 1:1 比对 + PDF 魔数与原文一致性校验
    manifest_path = os.path.join(target, "download_manifest.json")
    src_ok, src_missing = 0, []
    mitems = {}
    pdf_texts = {}
    if os.path.exists(manifest_path):
        m = json.load(open(manifest_path, encoding="utf-8"))
        mitems = {x["id"]: x for x in m.get("items", [])}
        file_ids = sorted(mitems)
        if file_ids != ids:
            errors.append(f"日报编号与存证清单编号不一致：日报 {len(ids)} 条 / 清单 {len(file_ids)} 条")
        for x in m.get("items", []):
            if not x["local_filename"].startswith(f"[{x['id']}] "):
                errors.append(f"PDF 文件名前缀与编号不符：{x['local_filename']}")
            pdf_p = os.path.join(target, x["local_filename"])
            ok_pdf, txt_pdf, err_pdf = _extract_pdf_text_checked(pdf_p)
            if not ok_pdf:
                errors.append(f"[{x['id']}] {err_pdf}：{x['local_filename']}")
            else:
                pdf_texts[x["id"]] = txt_pdf
            if x.get("suspect_historical"):
                errors.append(f"[{x['id']}] 命中历史预置库标记为疑似旧稿，已拦截（禁止旧稿冒充当日）")
            if x.get("requires_manual_confirm") and not x.get("manual_confirmed"):
                warnings.append(f"[{x['id']}] 标记为需人工确认（来源未校验或低置信度兜底）")
        for e in entries:
            it = mitems.get(e["id"])
            if it is None:
                continue
            if e["site"] is None:
                src_missing.append(e["id"])
                errors.append(f"[{e['id']}] 缺少来源引用行")
                continue
            mismatched = False
            for field, key, label in (("site", "site", "来源机构"),
                                      ("url", "source_url", "原文链接"),
                                      ("date", "publish_date", "发布时间")):
                if e[field] != it.get(key):
                    errors.append(f"[{e['id']}] {label}与清单不一致："
                                  f"日报={e[field]!r} / 清单={it.get(key)!r}")
                    mismatched = True
            if not mismatched:
                src_ok += 1
    else:
        errors.append("缺失 download_manifest.json，fail-closed 拒绝放行")

    # 红线 3 / 4 及内容安全与保真度校验
    seen_titles = set()
    prohibited_body_phrases = [
        "Exchanges Index:", "根据官方公布的原始文书披露",
        "相关核心事实要点如下", "后续具体执行进展将保持跟踪",
        "Mondo Visione正式对外发布", "相关调研与交易数据显示",
        "推进关键业务举措并披露最新市场运营进展",
        "通报详细阐述了当前宏观周期与供需格局演变",
        "相关举措有助于各类实体企业与专业投资机构前瞻评估走势",
        "多资产配置与风险对冲工具在应对极端市场波动中具有关键防御价值"
    ]
    prohibited_body_patterns = [
        re.compile(r"FTSE Mondo Visione[^\u3002\uff0c]{0,30}\d{2,3},\d{3}"),
        re.compile(r"\+\d{1,3},\d{3}\.\d{2}"),
    ]
    truncation_hangs = ["行政", "刷", "超智", "并", "与", "及", "在", "等以及"]

    for e in entries:
        # 注入与原始 HTML 拦截
        inj_t = detect_injection(e["title"])
        inj_b = detect_injection(e["body"])
        if inj_t or inj_b:
            errors.append(f"[{e['id']}] 检测到疑似内容注入或脚本标签：{inj_t + inj_b}")

        t, b = count_units(e["title"]), count_units(e["body"])
        if not (TITLE_MIN <= t <= TITLE_MAX):
            errors.append(f"[{e['id']}] 标题 {t} 字符，越界（须 {TITLE_MIN}~{TITLE_MAX}）：{e['title']}")
        if not (BODY_MIN <= b <= BODY_MAX):
            errors.append(f"[{e['id']}] 正文 {b} 字，越界（须 {BODY_MIN}~{BODY_MAX}）")
        if re.search(r"^\s*[-*+]\s+", e["body"], re.M):
            warnings.append(f"[{e['id']}] 正文疑似含分点罗列，应改为自然段落流")

        if e["title"] in seen_titles:
            errors.append(f"[{e['id']}] 标题重复出现：{e['title']}")
        seen_titles.add(e["title"])

        if re.search(r"（\d+）$", e["title"]):
            errors.append(f"[{e['id']}] 标题包含机械流水号：{e['title']}")

        for hang in truncation_hangs:
            if e["title"].endswith(hang):
                errors.append(f"[{e['id']}] 标题疑似生硬截断残句（以'{hang}'结尾）：{e['title']}")
                break

        for bad_p in prohibited_body_phrases:
            if bad_p in e["body"]:
                errors.append(f"[{e['id']}] 正文包含模板套话或页面噪音：'{bad_p}'")
                break
        for pat in prohibited_body_patterns:
            m_pat = pat.search(e["body"])
            if m_pat:
                errors.append(f"[{e['id']}] 正文疑似混入页眉行情条：'{m_pat.group(0)[:30]}'")
                break

        if e.get("date"):
            m_dt = re.search(r"-(\d{1,2})-(\d{1,2})", e["date"])
            if m_dt:
                expected_date_cn = f"{int(m_dt.group(1))}月{int(m_dt.group(2))}日"
                m_body_dt = re.search(r"^(\d+月\d+日)", e["body"])
                if m_body_dt and m_body_dt.group(1) != expected_date_cn:
                    errors.append(f"[{e['id']}] 正文开头日期({m_body_dt.group(1)})与来源行日期({expected_date_cn})脱节")

        # 原文一致性回溯校验
        if e["id"] in pdf_texts and e["id"] in mitems:
            errors.extend(_check_source_consistency(e, mitems[e["id"]], pdf_texts[e["id"]]))

    print(f"日报：{rp}")
    print(f"条目：{len(entries)} 篇")
    for c in CATEGORIES:
        print(f"    {c}: {sum(1 for e in entries if e['section'] == c)} 篇")
    print(f"标题字数区间：{min(count_units(e['title']) for e in entries)} ~ "
          f"{max(count_units(e['title']) for e in entries)}")
    print(f"正文字数区间：{min(count_units(e['body']) for e in entries)} ~ "
          f"{max(count_units(e['body']) for e in entries)}")
    print(f"来源引用行：{src_ok}/{len(entries)} 条与存证清单 1:1 一致"
          + (f"，缺失 {len(src_missing)} 条" if src_missing else ""))
    for w in warnings:
        print(f"[警告] {w}")
    if errors:
        print(f"\n[FAIL] 质量门禁未通过，共 {len(errors)} 项：")
        for x in errors:
            print(f"    - {x}")
        return False, errors, warnings
    print("\n[PASS] 四大质量红线与原文一致性校验全部通过。")
    return True, errors, warnings


def main():
    ap = argparse.ArgumentParser(description="内参日报四大质量红线与内容安全门禁校验")
    ap.add_argument("--dir", required=True, help="目标存证目录")
    ap.add_argument("--report", default=None, help="日报文件名（默认按目录日期推断）")
    args = ap.parse_args()

    passed, _, _ = run_quality_gate(args.dir, args.report)
    if not passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
