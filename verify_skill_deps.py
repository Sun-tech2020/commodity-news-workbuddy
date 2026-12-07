#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
技能包依赖完整性校验（安全检测 2.2.1 供应链信任）

核对 skill_manifest.json 中登记的执行脚本与规范文件的 SHA-256 与文件大小。
任一文件缺失、被替换或哈希不匹配，即以退出码 1 中止（fail-closed），
供 SKILL.md 前置步骤与 Capturer 执行协议统一调用。

用法：python3 ./verify_skill_deps.py
"""

import hashlib
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(SCRIPT_DIR, "skill_manifest.json")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if not os.path.isfile(MANIFEST_PATH):
        print("[FAIL] skill_manifest.json 缺失，无法完成依赖完整性校验。")
        return 1
    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        print(f"[FAIL] skill_manifest.json 解析失败：{exc}")
        return 1

    errors = []
    checked = 0
    for section in ("scripts", "policy_files"):
        entries = data.get(section, {})
        if not isinstance(entries, dict) or not entries:
            errors.append(f"{section} 段缺失或格式错误")
            continue
        for name, meta in sorted(entries.items()):
            path = os.path.join(SCRIPT_DIR, name)
            if not os.path.isfile(path):
                errors.append(f"{section}/{name}：文件缺失")
                continue
            if not isinstance(meta, dict) or not meta.get("sha256"):
                errors.append(f"{section}/{name}：清单未登记 sha256")
                continue
            actual = sha256_of(path)
            if actual != meta["sha256"]:
                errors.append(
                    f"{section}/{name}：SHA-256 不匹配"
                    f"（期望 {meta['sha256'][:12]}… / 实际 {actual[:12]}…）"
                )
                continue
            if "size" in meta and os.path.getsize(path) != meta["size"]:
                errors.append(f"{section}/{name}：文件大小与清单不一致")
                continue
            checked += 1
            print(f"  [OK] {section}/{name}  {meta.get('version', '-')}  {actual[:12]}…")

    print(f"[*] 依赖完整性校验完成：通过 {checked} 项，失败 {len(errors)} 项。")
    if errors:
        for err in errors:
            print(f"[FAIL] {err}")
        print("[FAIL] 校验未通过，按 fail-closed 原则中止执行。")
        return 1
    print("[PASS] 全部登记文件与清单一致，允许继续执行采编流水线。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
