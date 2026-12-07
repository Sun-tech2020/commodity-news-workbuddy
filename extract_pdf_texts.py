#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提取存证 PDF 正文，供编译与质量门禁核验（一切以物理存证原文为准）。

输出 JSON：{ id, category, site, title, publish_date, source_url, local_filename, text, injection_detected, injection_findings }
用法： python3 extract_pdf_texts.py --dir "<目标存证目录>" --out /tmp/texts.json
"""

import os
import re
import sys
import json
import html
import argparse
from datetime import datetime, timezone
from pypdf import PdfReader

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

INJECTION_PATTERNS = [
    ("prompt_ignore_instructions", re.compile(r"ignore\s+(?:all\s+|any\s+|previous\s+)*instructions", re.I)),
    ("prompt_system_role", re.compile(r"(?:^|\s)SYSTEM\s*:", re.M)),
    ("html_script_tag", re.compile(r"<\s*/?\s*script\b|<\s*iframe\b|javascript\s*:", re.I)),
    ("shell_pipe_exec", re.compile(r"\b(?:curl|wget)\s+https?://[^\s]+\s*\|\s*(?:sh|bash)\b", re.I)),
    ("external_beacon", re.compile(r"!\[[^\]]*\]\(\s*https?://|<\s*img\b[^>]+src\s*=", re.I)),
]


def detect_injection(text: str) -> list[str]:
    """检测疑似提示词注入、脚本标签、命令执行或外链信标模式。"""
    if not text:
        return []
    findings = []
    for name, pat in INJECTION_PATTERNS:
        if pat.search(text):
            findings.append(name)
    return findings


def escape_markdown_html(text: str) -> str:
    """对正文中的 HTML/Markdown 元字符进行安全转义，禁止原始 HTML 透传。"""
    if not text:
        return ""
    escaped = html.escape(text, quote=False)
    escaped = escaped.replace("`", "\\`")
    return escaped


def clean(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def sanitize_untrusted_text(text: str) -> tuple[str, list[str]]:
    """过滤并转义不可信文本，返回 (安全文本, 检出的注入模式列表)。"""
    findings = detect_injection(text)
    if not findings:
        return clean(text), []
    safe_lines = []
    for line in text.splitlines():
        if detect_injection(line):
            continue
        safe_lines.append(line)
    return clean("\n".join(safe_lines)), findings


def _append_security_audit(target_dir: str, entry: dict) -> None:
    audit_path = os.path.join(target_dir, "security_audit.jsonl")
    try:
        with open(audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-chars", type=int, default=6000, help="每篇保留的最大字符数")
    args = ap.parse_args()

    target_dir = os.path.abspath(args.dir)
    with open(os.path.join(target_dir, "download_manifest.json"), "r", encoding="utf-8") as f:
        manifest = json.load(f)

    results = []
    injection_hits = []
    for x in manifest["items"]:
        path = os.path.join(target_dir, x["local_filename"])
        text = ""
        findings = []
        if os.path.exists(path):
            try:
                with open(path, "rb") as fb:
                    magic = fb.read(5)
                if not magic.startswith(b"%PDF-"):
                    text = "[PDF 魔数校验失败，已拦截]"
                else:
                    reader = PdfReader(path)
                    raw_text = "\n".join((p.extract_text() or "") for p in reader.pages)
                    text, findings = sanitize_untrusted_text(raw_text)
                    if findings:
                        injection_hits.append((x["id"], findings))
                        _append_security_audit(target_dir, {
                            "ts": datetime.now(timezone.utc).isoformat(),
                            "module": "extract_pdf_texts",
                            "item_id": x["id"],
                            "local_filename": x["local_filename"],
                            "action": "QUARANTINE_INJECTION_LINES",
                            "findings": findings,
                        })
            except Exception as e:
                text = f"[PDF 解析失败: {e}]"
        else:
            text = "[物理文件缺失]"
        results.append({
            "id": x["id"],
            "category": x["category"],
            "site": x["site"],
            "title": x["original_title"],
            "publish_date": x["publish_date"],
            "source_url": x["source_url"],
            "local_filename": x["local_filename"],
            "injection_detected": bool(findings),
            "injection_findings": findings,
            "text": text[: args.max_chars],
        })

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    empty = [r["id"] for r in results if len(r["text"]) < 100]
    print(f"[*] 已抽取 {len(results)} 篇正文 -> {args.out}")
    print(f"[*] 正文过短(<100字符)的条目: {empty if empty else '无'}")
    if injection_hits:
        print(f"[!] 检测到疑似内容注入并已隔离过滤: {injection_hits}")


if __name__ == "__main__":
    main()
