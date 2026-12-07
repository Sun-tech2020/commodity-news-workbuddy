#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wave 3 Manifest Merger & Harmonizer (v6.2.0 合规门禁与人工审核适配版)
自动扫描并合并由策略 A (Direct)、策略 B (Cross-Search) 产出的所有 raw manifest：
1. 自动读取目标目录下的所有 manifest_strategy_*_raw.json 文件；
2. 动态感知当前目录下的真实物理 PDF（完美支持用户人工在文件夹中随手删除不满意文章）；
3. 依据三大板块智能判定规则校准分类：
   一、交易所动态
   二、市场动态
   三、监管动态
4. 多维严格排序：三大板块权重 (1/2/3) -> 业务优先级 (P1/P2/P3) -> 机构名称；
5. 全局连续递增编号 [1]~[N]，两阶段安全重命名（杜绝文件名非法字符）；
6. 生成最终标准 download_manifest.json，为后续翻译出报提供 100% 确定性的输入；
7. 自动维护全局历史去重索引库 .downloaded_history.json。
"""

import os
import sys
import json
import time
import re
import hashlib
import shutil
import argparse
import pypdf

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

def _log_merger_audit(target_dir, event):
    audit_path = os.path.join(target_dir, "security_audit.jsonl")
    try:
        from datetime import datetime, timezone
        payload = {"ts": datetime.now(timezone.utc).isoformat(), "module": "manifest_merger", **event}
        with open(audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass

def _quarantine_pdf(target_dir, file_path_or_name, reason):
    """将淘汰或冲突的 PDF 移入 _quarantine 隔离区并登记待删清单与审计日志，禁止静默物理删除。"""
    src = file_path_or_name if os.path.isabs(file_path_or_name) else os.path.join(target_dir, file_path_or_name)
    if not os.path.exists(src):
        return
    fname = os.path.basename(src)
    quarantine_dir = os.path.join(target_dir, "_quarantine")
    os.makedirs(quarantine_dir, exist_ok=True)
    dst = os.path.join(quarantine_dir, fname)
    if os.path.exists(dst):
        stem, ext = os.path.splitext(fname)
        dst = os.path.join(quarantine_dir, f"{stem}_{int(time.time()*1000)}{ext}")
    shutil.move(src, dst)
    pending_path = os.path.join(quarantine_dir, "pending_delete_list.json")
    pending = []
    if os.path.exists(pending_path):
        try:
            with open(pending_path, "r", encoding="utf-8") as pf:
                pending = json.load(pf).get("pending_files", [])
        except Exception:
            pending = []
    dst_name = os.path.basename(dst)
    if dst_name not in pending:
        pending.append(dst_name)
    try:
        with open(pending_path, "w", encoding="utf-8") as pf:
            json.dump({"pending_files": sorted(pending), "requires_user_confirm": True}, pf, indent=2, ensure_ascii=False)
    except Exception:
        pass
    _log_merger_audit(target_dir, {"action": "QUARANTINE_PDF", "file": fname, "quarantined_as": dst_name, "reason": reason})


def _check_pdf_magic(pdf_path):
    try:
        with open(pdf_path, "rb") as f:
            return f.read(5).startswith(b"%PDF-")
    except Exception:
        return False

CATEGORY_PRIORITY = {
    "一、交易所动态": 1,
    "二、市场动态": 2,
    "三、监管动态": 3
}

def clean_site_name(site):
    """清洗机构名中的斜杠和非法路径字符"""
    clean = re.sub(r'[/\\:*?"<>|]', '-', site).strip()
    return re.sub(r'-+', '-', clean)

def clean_filename_title(title):
    clean = "".join([c for c in title if c.isalnum() or c in (" ", "-", "_")]).strip()
    clean = re.sub(r'\s+', ' ', clean)
    return clean[:55]

def find_actual_pdf_file(target_dir, raw_filename, site, clean_title):
    """鲁棒查找目录中的真实物理 PDF 文件"""
    if raw_filename and os.path.exists(os.path.join(target_dir, raw_filename)):
        return os.path.join(target_dir, raw_filename)
        
    files = [f for f in os.listdir(target_dir) if f.endswith(".pdf") and not f.startswith("__temp_swap_")]
    
    # 优先匹配 raw_filename 前缀
    if raw_filename:
        parts = raw_filename.split("_")
        if len(parts) >= 3:
            prefix = parts[0] + "_" + parts[1] + "_" + parts[2]
            for f in files:
                if f.startswith(prefix):
                    return os.path.join(target_dir, f)
        elif len(parts) >= 2:
            prefix = parts[0] + "_" + parts[1]
            for f in files:
                if f.startswith(prefix):
                    return os.path.join(target_dir, f)
                    
    # 匹配标题核心词
    core_kw = clean_title[:20].lower()
    if len(core_kw) >= 5:
        for f in files:
            if core_kw in f.lower():
                return os.path.join(target_dir, f)
                
    return None

def update_global_downloaded_history(final_items):
    """自动将本次成功合并落盘的所有 URL 和标题记录到全局历史索引库中"""
    global_hist_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".downloaded_history.json")
    history_data = {"last_updated": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "urls": [], "items": []}
    
    if os.path.exists(global_hist_path):
        try:
            with open(global_hist_path, "r", encoding="utf-8") as f:
                history_data = json.load(f)
        except Exception:
            pass
            
    existing_urls = set(history_data.get("urls", []))
    for item in final_items:
        u = item.get("source_url")
        if u and u not in existing_urls:
            existing_urls.add(u)
            history_data["urls"].append(u)
            history_data["items"].append({
                "tier": item.get("tier"),
                "strategy": item.get("strategy"),
                "site": item.get("site"),
                "title": item.get("original_title"),
                "url": u,
                "date": item.get("publish_date")
            })
            
    history_data["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    with open(global_hist_path, "w", encoding="utf-8") as f:
        json.dump(history_data, f, indent=2, ensure_ascii=False)
    print(f"[*] Updated global deduplication history ({len(history_data['urls'])} total records).")

def classify_item_category(title, site, orig_cat=None):
    """
    三大板块严格判定决策树（基于业务属性智能判定）：
    1. 监管动态（优先）：SEC, CFTC, FCA, ESMA, IOSCO, OSC, BaFin, ASIC, ACER, SEBI, BCSC, 执法诉讼, 罚款, 欺诈, 克隆, 吹哨人, 豁免令, 规则废止, 审查指引, 国会法案, 监管声明等
    2. 交易所动态：核心主体为交易所/行业组织（CME, ICE, LME, Eurex, Cboe, SGX, HKEX, FIA, ISDA, DMIST 等）且涉及合约、成交量、做市商、持仓限额、清算规则、结算等
    3. 市场动态：宏观经济（美联储 FOMC、通胀、利率、降息、ETF 资金流）、大宗商品现货供需、产销库存、天气地缘等
    """
    title_lower = title.lower()
    site_lower = site.lower()
    
    # 1. 监管机构与合规/执法判定（包含新闻中报道监管事件）
    reg_official_sites = [
        "美国证券交易委员会", "sec", "美国商品期货交易委员会", "cftc",
        "欧洲证券及市场管理局", "esma", "英国金融行为监管局", "fca",
        "国际证监会组织", "iosco", "安大略省证券委员会", "osc",
        "印度证券交易委员会", "sebi", "bafin", "asic", "bcsc"
    ]
    if any(s in site_lower for s in reg_official_sites) and not any(m in site_lower for m in ["mondo", "yahoo", "newsnow"]):
        return "三、监管动态"
        
    reg_keywords = [
        r"\bsec\b", r"\bcftc\b", r"\bfca\b", r"\besma\b", r"\biosco\b", r"\bnfa\b", r"\bosc\b", r"\bbafin\b", r"\basic\b", r"\bacer\b", r"\bsebi\b", r"\bbcsc\b",
        r"\bsecurities and exchange commission\b", r"\bcommodity futures trading commission\b",
        r"\bfinancial conduct authority\b", r"\bontario securities commission\b", r"\beuropean securities and markets authority\b",
        r"\bwhistleblower\b", r"\benforcement\b", r"\blawsuit\b", r"\blawsuits\b", r"\bfine\b", r"\bfines\b", r"\bpenalty\b", r"\bpenalties\b", r"\brestitution\b",
        r"\bfraud\b", r"\bclone\b", r"\bcloned\b", r"\bwarning\b", r"\bscam\b", r"\billegal\b", r"\bunauthorized\b",
        r"\bexemptive relief\b", r"\brule rescission\b", r"\brule 14a-8\b", r"\bshareholder proposal\b", r"\bshareholder proposals\b", r"\bproxy solicitation\b",
        r"\bstatement on\b", r"\bcompliance\b", r"\bexamination\b", r"\bexaminations\b", r"\bkeith cassidy\b", r"\bpaul atkins\b", r"\bhester peirce\b", r"\bmark uyeda\b",
        r"\bsenate\b", r"\bcongress\b", r"\bcrypto bill\b", r"\bmarket structure act\b", r"\blegislation\b", r"\blawmakers\b",
        r"\binsider reports\b", r"\btariffs largely compliant\b", r"\bregulatory\b", r"\bregulator\b",
        "监管", "合规", "处罚", "诉讼", "调查", "声明", "指引", "审查", "欺诈", "克隆", "警示", "废止", "豁免", "吹哨人", "法案"
    ]
    for p in reg_keywords:
        if re.search(p, title_lower):
            return "三、监管动态"

    # 2. 交易所主体与业务判定
    exch_official_sites = [
        "芝商所", "cme", "洲际交易所", "ice", "伦敦金属交易所", "lme",
        "欧洲期货交易所", "eurex", "香港交易所", "hkex", "新加坡交易所", "sgx",
        "大阪交易所", "ose", "多伦多交易所", "tmx", "fia", "isda", "dmist", "期货业协会"
    ]
    if any(s in site_lower for s in exch_official_sites) and not any(m in site_lower for m in ["mondo", "yahoo", "newsnow"]):
        return "一、交易所动态"
        
    exch_entities = [
        r"\bcme\b", r"\bice\b", r"\blme\b", r"\beurex\b", r"\bcboe\b", r"\bsgx\b", r"\bhkex\b",
        r"\bose\b", r"\bjpx\b", r"\btmx\b", r"\beuronext\b", r"\bb3\b", r"\beex\b", r"\bmiax\b", r"\btfex\b", r"\bdtcc\b",
        r"\bnasdaq\b", r"\blseg\b", r"\blondon stock exchange\b",
        r"\bcme group\b", r"\bintercontinental exchange\b", r"\blondon metal exchange\b", r"\bchicago mercantile exchange\b",
        r"\bosaka exchange\b", r"\bjapan exchange group\b", r"\btmx group\b", r"\bdeutsche börse\b", r"\bdeutsche boerse\b",
        r"\bclearinghouse\b", r"\bclearing house\b"
    ]
    exch_actions = [
        r"\blaunch\b", r"\blaunches\b", r"\blaunching\b", r"\blisting\b", r"\blisted\b", r"\bnew contract\b", r"\bnew futures\b", r"\bnew options\b",
        r"\btrading volume\b", r"\badv\b", r"\baverage daily volume\b", r"\bopen interest\b", r"\brecord volume\b",
        r"\bmarket maker\b", r"\bincentive\b", r"\bposition limit\b", r"\bposition management\b", r"\bclearing\b", r"\bsettlement\b",
        r"\bmargin requirement\b", r"\btrading hours\b", r"\bmatching engine\b", r"\bdata feed\b", r"\bappoints\b", r"\bchief executive\b", r"\bceo\b",
        r"\bbond offering\b", r"\bsenior notes\b", r"\bdebenture\b", r"\boffering\b", r"\bprivate placement\b", r"\brefinery\b", r"\brefiner\b", r"\bmaintenance\b",
        r"\btokenization member\b", r"\bpartner\b", r"\bpartnership\b",
        r"\bshares\b", r"\bshare repurchase\b", r"\btransaction in own shares\b", r"\bcfo\b", r"\bevp\b", r"\bpresent\b", r"\bpresentation\b", r"\bconference\b",
        "交易所", "新合约", "挂牌", "上市", "做市商", "日均交易量", "成交量", "持仓量", "交割", "清算", "交易时段", "任命", "发债", "债券", "代币化", "回购", "峰会"
    ]
    
    has_exch_entity = any(re.search(e, title_lower) for e in exch_entities)
    has_exch_action = any(re.search(a, title_lower) for a in exch_actions)
    
    if has_exch_entity and has_exch_action:
        return "一、交易所动态"
    if has_exch_entity and ("exchange" in title_lower or "derivatives" in title_lower):
        return "一、交易所动态"
        
    # 3. 市场动态判定（兜底）
    return "二、市场动态"

def merge_and_finalize_manifest(target_dir, update_history=True):
    print(f"[*] Scanning target directory for raw manifests: {target_dir}")
    
    raw_files = [f for f in os.listdir(target_dir) if f.startswith("manifest_") and f.endswith("_raw.json")]
    
    all_raw_items = []
    for rf in sorted(raw_files):
        rf_path = os.path.join(target_dir, rf)
        try:
            with open(rf_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                items = data.get("items", [])
                if items:
                    print(f"    Loaded {len(items)} items from {rf}")
                    all_raw_items.extend(items)
        except Exception as e:
            print(f"[!] Error reading {rf}: {e}")
            
    if not all_raw_items:
        dl_path = os.path.join(target_dir, "download_manifest.json")
        if os.path.exists(dl_path):
            try:
                with open(dl_path, "r", encoding="utf-8") as f:
                    dl_data = json.load(f)
                    raw_fallback = dl_data.get("items", []) if isinstance(dl_data, dict) else []
                    verified_fallback = []
                    for it in raw_fallback:
                        lf = it.get("local_filename", "")
                        full_p = os.path.join(target_dir, lf) if lf else ""
                        if full_p and os.path.exists(full_p) and _check_pdf_magic(full_p):
                            it["fallback_source"] = "download_manifest.json"
                            it["requires_manual_confirm"] = True
                            it["binary_verified"] = True
                            verified_fallback.append(it)
                    all_raw_items = verified_fallback
                    if all_raw_items:
                        _log_merger_audit(target_dir, {
                            "action": "FALLBACK_LOAD_DOWNLOAD_MANIFEST",
                            "count": len(all_raw_items),
                            "requires_manual_confirm": True,
                        })
                        print(f"    [!] Loaded {len(all_raw_items)} verified items from download_manifest.json fallback (需人工确认来源)")
            except Exception as e:
                print(f"[!] Error reading download_manifest.json fallback: {e}")
                
    if not all_raw_items:
        # 仅在无任何 raw manifest 时从目录内物理 PDF 重建，严禁写死日期或伪造来源 URL
        print("    [!] Scanning physical .pdf files in directory (逆向重建 / 来源未校验，需人工确认)...")
        m_dir_date = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(os.path.abspath(target_dir)))
        inferred_dir_date = m_dir_date.group(1) if m_dir_date else ""
        pdf_files = [f for f in os.listdir(target_dir) if f.endswith(".pdf") and not f.startswith("__temp_swap_")]
        for pf in sorted(pdf_files):
            full_p = os.path.join(target_dir, pf)
            magic_ok = _check_pdf_magic(full_p)
            if not magic_ok:
                print(f"    [!] Skip invalid PDF (missing %PDF- magic): {pf}")
                continue
            clean_name = pf[:-4]
            site = "待人工核验来源"
            title = clean_name
            if clean_name.startswith("[") and "]" in clean_name:
                after_bracket = clean_name.split("]", 1)[1].strip()
                if "-" in after_bracket:
                    parts = after_bracket.split("-", 1)
                    site = parts[0].strip()
                    title = parts[1].strip()
                else:
                    title = after_bracket
            all_raw_items.append({
                "tier": "P1" if ("Mondo" in site or "FOW" in site) else "P2" if any(s in site for s in ["CFTC", "CME", "ICE", "LME", "FIA", "FCA", "雅虎", "NewsNow", "SEC", "ISDA", "DMIST", "SEBI", "ESMA", "Nasdaq", "NFA", "IOSCO", "ETimes"]) else "P3",
                "strategy": "B" if ("Mondo" in site or "FOW" in site) else "A",
                "site": site,
                "category": "",
                "original_title": title,
                "publish_date": inferred_dir_date,
                "source_url": "",
                "source_note": "逆向重建 / 来源未校验",
                "requires_manual_confirm": True,
                "local_filename": pf,
                "file_size_bytes": os.path.getsize(full_p),
                "status": "NEEDS_MANUAL_CONFIRM",
                "binary_verified": magic_ok
            })
        if all_raw_items:
            _log_merger_audit(target_dir, {
                "action": "REVERSE_RECONSTRUCT_FROM_PDF",
                "count": len(all_raw_items),
                "requires_manual_confirm": True,
            })
        print(f"    Reconstructed {len(all_raw_items)} items from physical PDF files (来源未校验，须人工确认).")
                
    print(f"[*] Total raw items collected: {len(all_raw_items)}")
    
    def normalize_event_signature(title):
        clean = re.sub(r"[^\w\s]", " ", title.lower())
        clean = re.sub(r"\b(mondo visione|reuters|fow insights)\b", "", clean)
        words = [w for w in clean.split() if w not in ["the", "a", "an", "for", "to", "in", "on", "at", "of", "and", "with", "by", "as", "from"]]
        return " ".join(words[:6]) if len(words) >= 6 else " ".join(words)

    def is_same_event(title1, title2):
        synonym_map = {
            "futures": "derivatives", "options": "derivatives", "swap": "derivatives", "swaps": "derivatives",
            "eight": "8", "sanctions": "sanction", "charges": "sanction", "rules": "rule",
            "tokenisation": "tokenization", "digital": "crypto"
        }
        def extract_core_features(t):
            t_clean = re.sub(r"[^\w\s]", " ", t.lower())
            words = [w for w in t_clean.split() if len(w) > 2 and w not in [
                "the", "for", "and", "with", "from", "that", "this", "about", "into", "update",
                "joins", "push", "launches", "launch", "reports", "report", "plans", "says", "announces"
            ]]
            return set(synonym_map.get(w, w) for w in words)
            
        tok1 = extract_core_features(title1)
        tok2 = extract_core_features(title2)
        if not tok1 or not tok2:
            return False
            
        inter = tok1.intersection(tok2)
        union = tok1.union(tok2)
        jaccard = len(inter) / len(union) if union else 0
        
        # 常见关键机构锚点
        institutions = ["cftc", "sec", "ice", "cme", "cboe", "lseg", "nasdaq", "eba", "esma", "fca", "kalshi", "isda", "fia"]
        shared_inst = [inst for inst in institutions if inst in tok1 and inst in tok2]
        
        # 1. 相同机构且有 2 个以上关键词交集（如 ice + wind + derivatives）
        if shared_inst and len(inter) >= 2:
            return True
            
        # 2. Jaccard 相似度达标
        if jaccard >= 0.45:
            return True
            
        return False

    # URL 去重、跨源同事件去重、分类校准与物理文件存在性复核
    seen_urls = set()
    deduped_items = []
    strat_rank = {"A": 1, "C": 2, "B": 3}
    
    for item in all_raw_items:
        url = item.get("source_url") or item.get("public_url") or item.get("fow_url")
        if not item.get("source_url") and url:
            item["source_url"] = url
        if not item.get("local_filename") and item.get("pdf_filename"):
            item["local_filename"] = item.get("pdf_filename")
            
        if not url or url in seen_urls:
            continue
            
        item_title = item.get("original_title", "")
        strat = item.get("strategy", "B")
        
        # 跨源同事件去重逻辑：检查是否与已收录条目为同一事件报道
        duplicate_idx = None
        for prev_idx, prev_item in enumerate(deduped_items):
            prev_title = prev_item.get("original_title", "")
            if is_same_event(item_title, prev_title):
                duplicate_idx = prev_idx
                break
                
        if duplicate_idx is not None:
            prev_item = deduped_items[duplicate_idx]
            prev_rank = strat_rank.get(prev_item.get("strategy", "B"), 3)
            curr_rank = strat_rank.get(strat, 3)
            
            if curr_rank < prev_rank:
                # 高优先级策略替换低优先级策略（A 优于 C 优于 B）
                print(f"    [*] 跨源事件去重：用高优先级 [{item.get('site')} / 策略{strat}] 替代低优先级 [{prev_item.get('site')} / 策略{prev_item.get('strategy')}]: {item_title[:45]}")
                old_pdf = prev_item.get("local_filename")
                if old_pdf and os.path.exists(os.path.join(target_dir, old_pdf)):
                    try:
                        _quarantine_pdf(target_dir, old_pdf, "cross_source_dedup_replaced_by_higher_priority")
                    except Exception:
                        pass
                item["category"] = classify_item_category(item_title, item.get("site", ""), item.get("category"))
                deduped_items[duplicate_idx] = item
                seen_urls.add(url)
            else:
                print(f"    [*] 跨源事件去重：跳过低优先级重复报道 [{item.get('site')} / 策略{strat}]: {item_title[:45]}")
                curr_pdf = item.get("local_filename")
                if curr_pdf and os.path.exists(os.path.join(target_dir, curr_pdf)):
                    try:
                        _quarantine_pdf(target_dir, curr_pdf, "cross_source_dedup_skipped_lower_priority")
                    except Exception:
                        pass
            continue
            
        seen_urls.add(url)
        item["category"] = classify_item_category(item_title, item.get("site", ""), item.get("category"))
        deduped_items.append(item)
            
    # 排序：板块 (1/2/3) -> 优先级 (P1: 1, P2: 2, P3: 3) -> 机构名称
    tier_order = {"P1": 1, "P2": 2, "P3": 3}
    def sort_key(item):
        cat_weight = CATEGORY_PRIORITY.get(item.get("category", ""), 99)
        tier_weight = tier_order.get(item.get("tier"), 4)
        return (cat_weight, tier_weight, item.get("site", ""))
        
    sorted_items = sorted(deduped_items, key=sort_key)
    
    # 两阶段安全重命名（只处理当前目录中真实存在的物理 PDF）
    temp_file_map = []
    swap_counter = 0
    for item in sorted_items:
        site = item.get("site", "官方新闻")
        title = item.get("original_title", "News")
        clean_title = clean_filename_title(title)
        raw_filename = item.get("local_filename")
        
        current_file_path = find_actual_pdf_file(target_dir, raw_filename, site, clean_title)
        if not current_file_path or not os.path.exists(current_file_path):
            print(f"    [!] Skipping item (deleted/not present): {title[:35]}")
            continue
            
        swap_counter += 1
        temp_path = os.path.join(target_dir, f"__temp_swap_{swap_counter}_{int(time.time()*1000)}.pdf")
        os.rename(current_file_path, temp_path)
            
        temp_file_map.append({
            "item": item,
            "temp_path": temp_path,
            "clean_title": clean_title,
            "site": site,
            "title": title
        })
        
    final_items = []
    for idx, info in enumerate(temp_file_map, 1):
        item = info["item"]
        site = info["site"]
        clean_title = info["clean_title"]
        title = info["title"]
        temp_path = info["temp_path"]
        
        safe_site = clean_site_name(site)
        target_filename = f"[{idx}] {safe_site}-{clean_title}.pdf"
        target_path = os.path.join(target_dir, target_filename)
        
        if temp_path and os.path.exists(temp_path):
            if os.path.exists(target_path):
                _quarantine_pdf(target_dir, target_path, "rename_collision_existing_target")
            os.rename(temp_path, target_path)
            print(f"    [{idx}] Synchronized PDF: -> {target_filename}")
        else:
            continue
            
        file_size = 0
        sha256 = ""
        word_count = item.get("extracted_word_count", 0)
        
        if os.path.exists(target_path):
            file_size = os.path.getsize(target_path)
            with open(target_path, "rb") as f:
                content_bytes = f.read()
                sha256 = hashlib.sha256(content_bytes).hexdigest()
                if not content_bytes.startswith(b"%PDF"):
                    print(f"    [!] Error: {target_filename} does not have %PDF magic header!")
            try:
                reader = pypdf.PdfReader(target_path)
                full_text = "\n".join([p_el.extract_text() for p_el in reader.pages if p_el.extract_text()])
                word_count = len(full_text.split())
            except Exception:
                pass
                
        final_items.append({
            "id": idx,
            "tier": item.get("tier", "P1"),
            "strategy": item.get("strategy", "A"),
            "category": item.get("category", "二、市场动态"),
            "site": site,
            "original_title": title,
            "publish_date": item.get("publish_date", time.strftime("%Y-%m-%d")),
            "source_url": item.get("source_url", ""),
            "local_filename": target_filename,
            "file_size_bytes": file_size,
            "sha256": sha256,
            "extracted_word_count": word_count,
            "status": "SUCCESS",
            "binary_verified": True
        })
        
    final_manifest = {
        "run_id": f"{time.strftime('%Y-%m-%d')}-daily-run-final",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "target_directory": target_dir,
        "export_mode": "OPTION_1_CLEAN_HIGH_FIDELITY_PRINT_TO_PDF",
        "total_captured": len(final_items),
        "items": final_items
    }
    
    manifest_path = os.path.join(target_dir, "download_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(final_manifest, f, indent=2, ensure_ascii=False)
        
    # 更新全局跨日去重历史库（测试模式可跳过）
    if update_history:
        update_global_downloaded_history(final_items)
    else:
        print("[*] Testing mode: Skipped updating global deduplication history.")
        
    print(f"\n[OK] Successfully merged and generated download_manifest.json with {len(final_items)} synchronized items!")
    return final_manifest

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Merge raw manifests into final download_manifest.json")
    parser.add_argument("--dir", type=str, default=None, help="Target directory")
    parser.add_argument("--no-history-update", action="store_true", help="Skip updating global deduplication history for isolated testing")
    args = parser.parse_args()
    
    try:
        from config_loader import get_target_dir
        target_dir = get_target_dir(time.strftime("%Y-%m-%d"), cli_dir=args.dir)
    except Exception:
        target_dir = args.dir if args.dir else os.path.expanduser(f"~/Documents/Obsidian Vault/工作/新闻/{time.strftime('%Y-%m-%d')} 新闻")
    merge_and_finalize_manifest(target_dir, update_history=not args.no_history_update)
