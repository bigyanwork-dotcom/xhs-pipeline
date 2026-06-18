#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小红书爆款分析工具 — 用户供稿流程通用 CLI

工作流:
  用户上传素材到飞书 Base 素材表
  → import-from-base (拉取记录 + 下载附件)
  → extract-attachments (OCR 评论截图 + Whisper 视频转写)
  → create-analysis (分析后写回分析表)

配置驱动，首次运行自动启动设置向导。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

from xhs_config import (
    load_config,
    content_domain_names,
    content_domain_keywords,
    field_definitions_from_config,
    DEFAULT_SELECT_OPTIONS,
    default_config_path,
)

# ── Globals (loaded once) ────────────────────────────────────────

_cfg: Optional[dict] = None


def cfg() -> dict:
    global _cfg
    if _cfg is None:
        path = os.environ.get("XHS_ANALYSIS_CONFIG") or str(default_config_path())
        _cfg = load_config(path)
    return _cfg


# ── Helpers ──────────────────────────────────────────────────────


def shanghai_now() -> datetime:
    if ZoneInfo is not None:
        return datetime.now(ZoneInfo("Asia/Shanghai"))
    return datetime.now(timezone(timedelta(hours=8)))


def iso_now() -> str:
    return shanghai_now().strftime("%Y-%m-%d %H:%M:%S")


def read_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_file(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def parse_count(value: Any) -> Optional[int]:
    if value in (None, "", False):
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    t = str(value).strip().lower().replace(",", "")
    if t in {"未披露", "未知", "na", "n/a", "-"}:
        return None
    mult = 10000 if ("万" in t or "w" in t) else (1000 if ("千" in t or "k" in t) else 1)
    m = re.search(r"[-+]?\d+(?:\.\d+)?", t)
    return int(float(m.group(0)) * mult) if m else None


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def normalize_confidence(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return round(n / 100, 2) if 1 < n <= 100 else round(n, 2)


def require_base_token(bt: str, dry_run: bool = False) -> str:
    env_var = cfg().get("lark", {}).get("base_token_env_var", "LARK_BASE_TOKEN")
    t = normalize_text(bt) or normalize_text(os.environ.get(env_var, ""))
    if t:
        return t
    if dry_run:
        return f"<{env_var}>"
    raise ValueError(f"缺少飞书 Base token：请通过环境变量 {env_var} 或 --base-token 提供。")


def resolve_lark_cli() -> str:
    try:
        r = subprocess.run(
            ["which", "lark-cli"], text=True, capture_output=True, timeout=10
        )
        if r.returncode == 0:
            return r.stdout.strip()
    except FileNotFoundError:
        pass
    candidates = [
        "/usr/local/bin/lark-cli",
        "/usr/bin/lark-cli",
        str(Path.home() / ".npm-global" / "bin" / "lark-cli"),
        str(Path.home() / "node_modules" / ".bin" / "lark-cli"),
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    raise RuntimeError("未找到 lark-cli。请执行 npm install -g @larksuiteoapi/cli 安装。")


def command_to_text(parts: Sequence[str]) -> str:
    return " ".join(
        json.dumps(p, ensure_ascii=False) if re.search(r"\s|[{}\\\"]", p) else p
        for p in parts
    )


def run_lark(parts: Sequence[str], dry_run: bool = False) -> Dict[str, Any]:
    lark = resolve_lark_cli()
    cmd = [lark, *parts]
    if dry_run:
        print(command_to_text(cmd))
        return {}
    r = subprocess.run(cmd, text=True, capture_output=True, timeout=120)
    if r.returncode != 0:
        detail = r.stderr.strip() or r.stdout.strip()
        raise RuntimeError(f"命令失败：{command_to_text(cmd)}\n{detail}")
    out = r.stdout.strip()
    if not out:
        return {}
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"飞书 CLI 返回非 JSON：{out}") from e


def data_section(payload: Dict[str, Any]) -> Dict[str, Any]:
    d = payload.get("data")
    return d if isinstance(d, dict) else payload


def field_name(f: Dict[str, Any]) -> str:
    return str(f.get("name") or f.get("field_name") or "")


def table_name(t: Dict[str, Any]) -> str:
    return str(t.get("name") or t.get("table_name") or "")


def table_id(t: Dict[str, Any]) -> str:
    return str(t.get("table_id") or t.get("id") or "")


def field_items(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    d = data_section(payload)
    items = d.get("items") or d.get("fields") or payload.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


# ── Schema / Template helpers ────────────────────────────────────


def print_schema() -> None:
    c = cfg()
    output = {
        "table_name": c["lark"]["analysis_table_name"],
        "base_token_env": c["lark"]["base_token_env_var"],
        "fields": field_definitions_from_config(c),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


def template_payload() -> Dict[str, Any]:
    c = cfg()
    now = shanghai_now()
    bid = now.strftime("%Y%m%d-%H%M%S")
    domains = content_domain_names(c)
    # Pick up to 8 domains cycling
    selection_domains = (domains * 3)[:8]
    records = []
    for i in range(8):
        deep = i < 3
        d = selection_domains[i]
        records.append({
            "笔记标题": f"示例标题 {i+1}",
            "采集日期": now.strftime("%Y-%m-%d %H:%M:%S"),
            "运行批次": bid,
            "笔记链接": "https://www.xiaohongshu.com/",
            "作者账号": "示例账号",
            "发布时间": "1天前",
            "内容领域": d,
            "点赞数": 2000 + i,
            "收藏数": "",
            "评论数": 100 + i,
            "证据等级": "已验证",
            "入选层级": "深拆3" if deep else "精选10",
            "视频提取状态": "页面降级",
            "视频结构大纲": "标题引发共鸣，逐步拆解..." if deep else "",
            "爆款逻辑": "选题切中用户痛点..." if deep else "",
            "热门评论摘要": "评论集中在求清单、问方案、讨论预算。" if deep else "",
            "高讨论话题": "户型差异、预算分配、施工准备。" if deep else "",
            "可复制经验": "改写为真实业主视角的清单型内容。",
            "复刻任务卡": "选题角度：改写成避坑清单..." if deep else "",
            "不建议照搬点": "不照搬原作者身份和未验证承诺。",
            "置信度": 0.7,
            "证据说明": "48小时优先；来源：公开页面；视频类型：是。",
        })
    return {"records": records}


# ── Base table management ────────────────────────────────────────


def find_table(bt: str, identity: str, table_name_val: str, dry_run: bool = False) -> Optional[Dict[str, Any]]:
    p = run_lark(
        ["base", "+table-list", "--as", identity, "--base-token", bt, "--limit", "50"],
        dry_run=dry_run,
    )
    if dry_run:
        return None
    for item in (data_section(p).get("tables") or data_section(p).get("items") or []):
        if table_name(item) == table_name_val:
            return item
    return None


def create_table(bt: str, identity: str, table_name_val: str, field_defs: list, dry_run: bool = False) -> Optional[str]:
    p = run_lark(
        [
            "base", "+table-create",
            "--as", identity,
            "--base-token", bt,
            "--name", table_name_val,
            "--fields", json.dumps(field_defs, ensure_ascii=False),
        ],
        dry_run=dry_run,
    )
    if dry_run:
        return table_name_val
    d = data_section(p)
    t = d.get("table") if isinstance(d.get("table"), dict) else d
    return table_id(t) or table_name_val


def ensure_fields(bt: str, identity: str, target_table: str, field_defs: list, dry_run: bool = False) -> None:
    p = run_lark(
        ["base", "+field-list", "--as", identity, "--base-token", bt, "--table-id", target_table, "--limit", "100"],
        dry_run=dry_run,
    )
    existing = set() if dry_run else {field_name(i) for i in field_items(p)}
    for d in field_defs:
        if d["name"] not in existing:
            run_lark(
                ["base", "+field-create", "--as", identity, "--base-token", bt, "--table-id", target_table, "--json", json.dumps(d, ensure_ascii=False)],
                dry_run=dry_run,
            )


def ensure_base(bt: str, identity: str, dry_run: bool = False) -> str:
    bt = require_base_token(bt, dry_run=dry_run)
    c = cfg()
    name = c["lark"]["analysis_table_name"]
    tid = c["lark"]["analysis_table_id"]
    field_defs = field_definitions_from_config(c)
    if tid:
        # Table ID provided directly — just ensure fields
        ensure_fields(bt, identity, tid, field_defs, dry_run=dry_run)
        return tid
    t = find_table(bt, identity, name, dry_run=dry_run)
    if t:
        target = table_id(t) or name
        ensure_fields(bt, identity, target, field_defs, dry_run=dry_run)
        return target
    return create_table(bt, identity, name, field_defs, dry_run=dry_run) or name


# ── Import from Base ─────────────────────────────────────────────


def download_attachment(
    file_token: str, record_id: str, field_label: str,
    save_dir: Path, identity: str = "user",
) -> Optional[Path]:
    save_dir.mkdir(parents=True, exist_ok=True)
    lark = resolve_lark_cli()
    bt = require_base_token(os.environ.get(cfg()["lark"]["base_token_env_var"], ""))
    c = cfg()
    src_tid = c["lark"].get("source_table_id") or c["lark"].get("source_table_name")
    if not src_tid:
        print("  [WARN] 未配置素材表 ID，跳过下载", file=sys.stderr)
        return None
    r = subprocess.run(
        [lark, "base", "+record-download-attachment", "--as", identity,
         "--base-token", bt, "--table-id", src_tid,
         "--record-id", record_id, "--file-token", file_token,
         "--output", str(save_dir), "--overwrite"],
        text=True, capture_output=True, timeout=120,
    )
    candidates = sorted(save_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
    for c2 in candidates:
        if c2.is_file() and c2.name != field_label:
            target = save_dir / field_label
            if target.exists():
                target.unlink()
            c2.rename(target)
            return target
    return None


def import_from_base(
    bt: str, identity: str, run_dir: Path,
    status_filter: Optional[str], max_records: int, no_download: bool = False,
) -> Path:
    require_base_token(bt)
    c = cfg()
    src_tid = c["lark"].get("source_table_id") or c["lark"].get("source_table_name")
    if not src_tid:
        raise ValueError("配置中缺少素材表 ID（lark.source_table_id 或表名）")

    save_dir = run_dir / "intake"
    save_dir.mkdir(parents=True, exist_ok=True)
    target_statuses = [s.strip() for s in (status_filter or "待深拆").split(",")]

    p = run_lark([
        "base", "+record-list", "--as", identity, "--base-token", bt,
        "--table-id", src_tid, "--limit", str(max_records), "--format", "json",
    ])
    if not p.get("ok", False):
        raise RuntimeError(f"拉取记录失败: {p.get('error', {})}")
    data = p.get("data", {})
    fields_list: List[str] = data.get("fields", [])
    rows = data.get("data", [])
    record_ids = data.get("record_id_list", [])
    if not rows or not fields_list:
        print("没有找到记录")
        write_json_file(save_dir / "imported.json", {"imported_at": iso_now(), "count": 0, "records": []})
        return save_dir

    fi = {n: i for i, n in enumerate(fields_list)}

    def gv(row: List[Any], name: str, default: Any = None) -> Any:
        idx = fi.get(name)
        if idx is None or idx >= len(row):
            return default
        return row[idx] if row[idx] is not None else default

    def lv(v: Any) -> Any:
        if isinstance(v, list):
            return v[0] if v else ""
        return v if v is not None else ""

    imported: List[Dict[str, Any]] = []
    for ri, row in enumerate(rows):
        rid = record_ids[ri] if ri < len(record_ids) else ""
        sv = ""
        sa = gv(row, "提交状态", [])
        if isinstance(sa, list) and sa:
            sv = sa[0] if isinstance(sa[0], str) else (sa[0].get("text") or "")
        if target_statuses and sv not in target_statuses:
            continue
        title = gv(row, "原始标题", "") or ""
        print(f"\n处理: {title or rid} (状态={sv})")
        rd: Dict[str, Any] = {
            "_record_id": rid, "_status": sv,
            "原始标题": title,
            "作者账号": gv(row, "作者账号", ""),
            "原始文案": gv(row, "原始文案", ""),
            "关键词": gv(row, "关键词", ""),
            "笔记链接": gv(row, "笔记链接", ""),
            "发布时间": gv(row, "发布时间", ""),
            "点赞数": lv(gv(row, "点赞数")),
            "收藏数": lv(gv(row, "收藏数")),
            "评论数": lv(gv(row, "评论数")),
            "内容领域": lv(gv(row, "内容领域")),
            "用户重点拆解方向": gv(row, "用户重点拆解方向", ""),
        }
        if no_download:
            imported.append(rd)
            continue

        # Get full record for attachment file tokens
        rg = run_lark([
            "base", "+record-get", "--as", identity, "--base-token", bt,
            "--table-id", src_tid, "--record-id", rid, "--format", "json",
        ])
        detail_row = rg.get("data", {}).get("data", [None])[0] if rg.get("ok") else None

        record_dir = save_dir / (
            rid[:8] + "-" + re.sub(r'[\\/:*?"<>|]', "", title)[:30]
        )
        record_dir.mkdir(parents=True, exist_ok=True)
        for fk, fl in [("视频素材", "video"), ("封面素材", "cover"), ("评论区截图", "comments"), ("数据截图", "data")]:
            atts = gv(detail_row or row, fk, [])
            if not isinstance(atts, list):
                atts = [atts] if atts else []
            for att in atts:
                ft = att.get("file_token", "") if isinstance(att, dict) else (att if isinstance(att, str) else "")
                if not ft:
                    continue
                print(f"  下载 {fl}: {ft[:12]}...")
                dp = download_attachment(ft, rid, fl, record_dir, identity=identity)
                if dp:
                    rd.setdefault("_attachments", []).append({"field": fl, "path": str(dp), "token": ft})
        imported.append(rd)

    write_json_file(
        save_dir / "imported.json",
        {"imported_at": iso_now(), "count": len(imported), "records": imported},
    )
    print(f"\n已导入 {len(imported)} 条记录到 {save_dir}")
    return save_dir


# ── Extract attachments (OCR + Whisper) ──────────────────────────


def _detect_file_type(p: Path) -> str:
    sfx = p.suffix.lower()
    if sfx in (".mp4", ".mov", ".avi", ".mkv", ".webm", ".png", ".jpg", ".jpeg", ".gif", ".wav", ".mp3", ".m4a"):
        return sfx
    try:
        h = p.read_bytes()[:16]
        if b"ftyp" in h:
            return ".mp4"
        if h[:8] == b"\x89PNG\r\n\x1a\n":
            return ".png"
        if h[:2] == b"\xff\xd8":
            return ".jpg"
        if h[:4] == b"RIFF":
            return ".wav"
        if h[:3] == b"ID3":
            return ".mp3"
    except Exception:
        pass
    return sfx or ".bin"


def _parse_data_screenshot(text: str) -> Optional[Dict[str, Any]]:
    result: Dict[str, Any] = {}
    numbers = re.findall(r"(?:^|\s)(\d[\d,.]*(?:万|w)?)(?:\s|$)", text)
    cleaned = []
    for n in numbers:
        val = parse_count(n)
        if val is not None and val > 100:
            cleaned.append(val)
    cleaned.sort(reverse=True)
    if cleaned:
        result["likes_raw"] = str(cleaned[0]) if len(cleaned) > 0 else ""
        if len(cleaned) > 1:
            result["favorites_raw"] = str(cleaned[1])
        if len(cleaned) > 2:
            result["comments_raw"] = str(cleaned[2])
    return result if result else None


def _update_source_record(bt: str, identity: str, record_id: str, parsed: Dict[str, Any]) -> None:
    c = cfg()
    src_tid = c["lark"].get("source_table_id") or c["lark"].get("source_table_name")
    if not src_tid:
        return
    fields: Dict[str, Any] = {}
    if "likes_raw" in parsed:
        try:
            fields["点赞数"] = int(parsed["likes_raw"])
        except (ValueError, TypeError):
            pass
    if not fields:
        return
    try:
        lark = resolve_lark_cli()
        payload = {"fields": fields}
        subprocess.run(
            [lark, "api", "PUT",
             f"/open-apis/bitable/v1/apps/{bt}/tables/{src_tid}/records/{record_id}",
             "--data", json.dumps(payload, ensure_ascii=False), "--as", identity],
            text=True, capture_output=True, timeout=30,
        )
    except Exception:
        pass


def _update_source_status(bt: str, identity: str, record_id: str, status: str) -> None:
    c = cfg()
    src_tid = c["lark"].get("source_table_id") or c["lark"].get("source_table_name")
    if not src_tid:
        return
    try:
        lark = resolve_lark_cli()
        payload = {"fields": {"提交状态": status}}
        subprocess.run(
            [lark, "api", "PUT",
             f"/open-apis/bitable/v1/apps/{bt}/tables/{src_tid}/records/{record_id}",
             "--data", json.dumps(payload, ensure_ascii=False), "--as", identity],
            text=True, capture_output=True, timeout=30,
        )
    except Exception as e:
        print(f"  状态更新失败: {e}", file=sys.stderr)


def extract_attachments(
    run_dir: Path, record_prefix: Optional[str] = None,
    bt: str = "", identity: str = "user",
) -> None:
    import_dir = run_dir / "intake"
    if not import_dir.exists():
        raise ValueError(f"未找到导入素材目录: {import_dir}")
    manifest = read_json_file(import_dir / "imported.json", {})
    records = manifest.get("records", [])
    if not records:
        print("没有已导入的记录")
        return

    bt = bt or os.environ.get(cfg()["lark"]["base_token_env_var"], "")
    ocr_reader = None
    whisper_model = None

    for rec in records:
        rid = rec.get("_record_id", "")
        if record_prefix and not rid.startswith(record_prefix):
            continue
        atts = rec.get("_attachments", [])
        if not atts:
            continue
        print(f"\n提取: {rec.get('原始标题', '') or rid}")
        for att in atts:
            ap = Path(att["path"])
            if not ap.exists():
                continue
            fl = att.get("field", "")
            sfx = _detect_file_type(ap)
            if fl == "comments":
                if ocr_reader is None:
                    try:
                        import easyocr
                        ocr_reader = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
                    except ImportError:
                        print("  easyocr 未安装，跳过 OCR")
                        continue
                try:
                    result = ocr_reader.readtext(str(ap), detail=1, paragraph=True)
                    texts = [it[1] for it in result]
                    combined = "\n".join(texts)
                    if combined.strip():
                        rec.setdefault("_ocr_texts", []).append({"file": str(ap), "text": combined.strip()})
                        print(f"  OCR: {ap.name} → {len(texts)} 段文字")
                except Exception as e:
                    print(f"  OCR 失败: {e}", file=sys.stderr)
            elif fl == "data":
                if ocr_reader is None:
                    try:
                        import easyocr
                        ocr_reader = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
                    except ImportError:
                        print("  easyocr 未安装，跳过数据截图 OCR")
                        continue
                try:
                    result = ocr_reader.readtext(str(ap), detail=1, paragraph=True)
                    texts = [it[1] for it in result]
                    combined = "\n".join(texts)
                    if combined.strip():
                        rec.setdefault("_ocr_texts", []).append({
                            "file": str(ap), "text": combined.strip(), "source": "data_screenshot",
                        })
                        print(f"  OCR 数据截图: {ap.name} → {len(texts)} 段文字")
                        data_text = " ".join(texts)
                        parsed = _parse_data_screenshot(data_text)
                        if parsed:
                            rec["_parsed_data"] = parsed
                            print(f"  解析到: 作者={parsed.get('author','?')}, 赞={parsed.get('likes','?')}")
                            if bt and rid:
                                _update_source_record(bt, identity, rid, parsed)
                except Exception as e:
                    print(f"  OCR 数据截图失败: {e}", file=sys.stderr)
            elif fl == "video" and _detect_file_type(ap) in (".mp4", ".mov", ".avi", ".mkv", ".webm"):
                if whisper_model is None:
                    try:
                        import whisper
                        whisper_model = whisper.load_model("base", device="cpu")
                    except ImportError:
                        print("  whisper 未安装，跳过转写")
                        continue
                audio_path = ap.with_suffix(".wav")
                try:
                    subprocess.run(
                        ["ffmpeg", "-y", "-i", str(ap), "-vn", "-acodec", "pcm_s16le",
                         "-ar", "16000", "-ac", "1", str(audio_path)],
                        text=True, capture_output=True, timeout=600,
                    )
                    if audio_path.exists():
                        result = whisper_model.transcribe(str(audio_path), language="zh")
                        text = result.get("text", "").strip()
                        segs = result.get("segments", [])
                        if text:
                            rec.setdefault("_transcripts", []).append({
                                "file": str(audio_path), "text": text,
                                "segments": len(segs), "duration": result.get("duration", 0),
                            })
                            print(f"  Whisper: {ap.name} → {len(text)} 字 ({len(segs)} 段)")
                        audio_path.unlink()
                except Exception as e:
                    print(f"  转写失败: {e}", file=sys.stderr)

    # Update source status to 深拆中
    if bt:
        for rec in records:
            rid = rec.get("_record_id", "")
            if rid:
                _update_source_status(bt, identity, rid, "深拆中")

    write_json_file(import_dir / "extracted.json", records)
    print(f"\n文字提取结果已保存到: {import_dir / 'extracted.json'}")


# ── Update / Create analysis record ──────────────────────────────


def _feishu_field_value(field_name: str, value: Any) -> Any:
    if field_name == "笔记链接" and isinstance(value, str) and value.startswith("http"):
        return {"link": value, "text": value}
    if field_name == "借鉴方向" and isinstance(value, str):
        return [name.strip() for name in value.split(",")]
    if field_name == "采集日期":
        if isinstance(value, str):
            for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
                try:
                    parsed = datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S")
                    return int(parsed.timestamp())
                except ValueError:
                    pass
        return value
    return value


def update_record_in_base(bt: str, table_id: str, record_id: str, fields: Dict[str, Any], identity: str = "user") -> None:
    require_base_token(bt)
    converted = {}
    for k, v in fields.items():
        if v not in (None, "", [], {}):
            converted[k] = _feishu_field_value(k, v)
    if not converted:
        print("没有要更新的字段")
        return
    payload = {"fields": converted}
    lark = resolve_lark_cli()
    data_str = json.dumps(payload, ensure_ascii=False)
    r = subprocess.run(
        [lark, "api", "PUT",
         f"/open-apis/bitable/v1/apps/{bt}/tables/{table_id}/records/{record_id}",
         "--data", data_str, "--as", identity],
        text=True, capture_output=True, timeout=30,
    )
    try:
        result = json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        result = {}
    if r.returncode != 0 or (result.get("code") if result else False) not in (0, None):
        err_msg = result.get("msg", "") or result.get("error", {}).get("message", "") or r.stderr[:200]
        print(f"更新记录失败: {err_msg}", file=sys.stderr)
    else:
        print(f"已更新记录 {record_id[:12]}...")


def create_analysis_record(
    bt: str, identity: str, run_dir: Path, source_record_id: str,
    title: str, analysis: str, level: str, direction: str, author: str,
    likes: int, comments: int, content_domain: str, extraction_status: str,
    evidence_level: str, selection_level: str, evidence_note: str,
    comments_summary: str = "", link: str = "", collect_count: int = 0,
    publish_time: str = "", outline: str = "", reason: str = "",
) -> Optional[str]:
    require_base_token(bt)
    c = cfg()
    analysis_tid = c["lark"].get("analysis_table_id") or c["lark"].get("analysis_table_name")
    src_tid = c["lark"].get("source_table_id") or c["lark"].get("source_table_name")
    if not analysis_tid:
        raise ValueError("配置中缺少分析表 ID（lark.analysis_table_id）")
    if not src_tid:
        raise ValueError("配置中缺少素材表 ID（lark.source_table_id）")

    now = shanghai_now()
    ts = int(now.timestamp())
    batch_id = now.strftime("%Y%m%d-%H%M%S")
    fields: Dict[str, Any] = {
        "笔记标题": title,
        "采集日期": ts,
        "运行批次": batch_id,
        "作者账号": author,
        "点赞数": likes,
        "评论数": comments,
        "内容领域": content_domain,
        "视频提取状态": extraction_status,
        "证据等级": evidence_level,
        "入选层级": selection_level,
        "证据说明": evidence_note,
        "视频大纲": "",
        "爆款原因": "",
        "分析结论": analysis,
        "借鉴等级": level,
        "借鉴方向": [s.strip() for s in direction.split(",") if s.strip()] if direction else [],
    }
    if link:
        fields["笔记链接"] = {"link": link, "text": link}
    if comments_summary:
        fields["热门评论摘要"] = comments_summary
    if collect_count:
        fields["收藏数"] = collect_count
    if publish_time:
        fields["发布时间"] = publish_time
    if outline:
        fields["视频大纲"] = outline
    if reason:
        fields["爆款原因"] = reason

    payload = json.dumps({"fields": fields}, ensure_ascii=False)
    lark = resolve_lark_cli()
    r = subprocess.run(
        [lark, "api", "POST",
         f"/open-apis/bitable/v1/apps/{bt}/tables/{analysis_tid}/records",
         "--data", payload, "--as", identity],
        text=True, capture_output=True, timeout=30,
    )
    try:
        result = json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        result = {}
    if result.get("code") == 0:
        new_id = result.get("data", {}).get("record", {}).get("record_id", "")
        print(f"分析记录已创建: {new_id}")
        # Update source status
        status_payload = json.dumps({"fields": {"提交状态": "已入库"}}, ensure_ascii=False)
        subprocess.run(
            [lark, "api", "PUT",
             f"/open-apis/bitable/v1/apps/{bt}/tables/{src_tid}/records/{source_record_id}",
             "--data", status_payload, "--as", identity],
            text=True, capture_output=True, timeout=30,
        )
        return new_id
    else:
        err = result.get("msg", result.get("error", {}).get("message", ""))
        print(f"创建分析记录失败: {err}", file=sys.stderr)
        return None


# ── Report generation ────────────────────────────────────────────


def generate_report(run_dir: Path) -> Path:
    """Generate a markdown analysis report from extracted data."""
    run_p = run_dir if isinstance(run_dir, Path) else Path(run_dir)
    intake_dir = run_p / "intake"
    extracted = read_json_file(intake_dir / "extracted.json", [])
    if isinstance(extracted, dict):
        records = extracted.get("records", [])
    elif isinstance(extracted, list):
        records = extracted
    else:
        records = []
    imported = read_json_file(intake_dir / "imported.json", {}).get("records", [])

    lines = [
        "# 小红书爆款分析报告",
        "",
        f"生成时间：{iso_now()}",
        f"运行目录：`{run_p}`",
        "",
        "## 记录概览",
        "",
        f"- 导入记录：{len(imported)} 条",
        f"- 已提取记录：{len(records)} 条",
        "",
    ]

    if not records:
        lines.extend(["**无提取记录。请先运行 extract-attachments。**", ""])
        report_path = run_p / "analysis-report.md"
        report_path.write_text("\n".join(lines), encoding="utf-8")
        print(f"分析报告已生成：{report_path}")
        return report_path

    has_ocr = sum(1 for r in records if r.get("_ocr_texts"))
    has_transcript = sum(1 for r in records if r.get("_transcripts"))
    lines.extend([
        f"- OCR 截图提取：{has_ocr} 条",
        f"- 视频转写：{has_transcript} 条",
        "",
    ])

    for i, rec in enumerate(records, 1):
        title = rec.get("原始标题") or rec.get("_record_id", f"记录 {i}")
        lines.extend([
            "---",
            "",
            f"## 记录 #{i}：{title}",
            "",
        ])

        # Metadata
        rid = rec.get("_record_id", "")
        author = rec.get("作者账号", "")
        keywords = rec.get("关键词", "")
        link = rec.get("笔记链接", "")
        domain = rec.get("内容领域", "")
        lines.append("| 字段 | 值 |")
        lines.append("|---|---|")
        lines.append(f"| 记录 ID | {rid} |")
        lines.append(f"| 作者 | {author} |")
        lines.append(f"| 关键词 | {keywords} |")
        lines.append(f"| 领域 | {domain} |")
        lines.append(f"| 链接 | {link} |")
        lines.append(f"| 点赞 | {rec.get('点赞数', '-')} |")
        lines.append(f"| 收藏 | {rec.get('收藏数', '-')} |")
        lines.append(f"| 评论 | {rec.get('评论数', '-')} |")
        lines.append("")

        # OCR texts
        ocr_texts = rec.get("_ocr_texts", [])
        if ocr_texts:
            lines.append("### 评论截图 OCR")
            lines.append("")
            lines.append("```")
            for ot in ocr_texts:
                src = ot.get("source", "comments")
                text = ot.get("text", "")
                lines.append(f"[来源: {ot.get('file', src)}]")
                lines.append(text[:2000])
                lines.append("")
            lines.append("```")
            lines.append("")

        # Transcripts
        transcripts = rec.get("_transcripts", [])
        if transcripts:
            lines.append("### 视频转写")
            lines.append("")
            for tr in transcripts:
                duration = tr.get("duration", 0)
                dur_str = f"{int(duration // 60)}分{int(duration % 60)}秒" if duration else "未知"
                text = tr.get("text", "")
                lines.append(f"> 时长：{dur_str} | 字数：{len(text)}")
                lines.append("")
                lines.append("```")
                lines.append(text[:3000])
                lines.append("```")
                lines.append("")

    report_path = run_p / "analysis-report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"分析报告已生成：{report_path}")
    return report_path


# ── Demo mode ────────────────────────────────────────────────────


_DEMO_RECORDS = [
    {
        "_record_id": "demo_rec_001",
        "_status": "待深拆",
        "原始标题": "收房验房清单｜毛坯房验收这20个地方不检查你就亏了",
        "作者账号": "装修老李",
        "原始文案": "收房验房是装修的第一步，也是最容易踩坑的一步。今天整理了20个毛坯房验收必须检查的地方，建议收藏慢慢看。",
        "关键词": "验房, 收房, 毛坯房",
        "笔记链接": "https://www.xiaohongshu.com/demo/001",
        "发布时间": "2天前",
        "点赞数": 8500,
        "收藏数": 12000,
        "评论数": 340,
        "内容领域": "交房准备",
        "_ocr_texts": [
            {"file": "comments/screenshot_1.png", "text": "求清单！刚准备验房\nmark 一下，下周收房用\n能发一份电子版吗？谢谢博主\n已经收藏了，到时候对着查\n还有没有更多的检查项目？"},
            {"file": "data/screenshot_1.png", "text": "小红书\n装修老李\n收房验房清单｜毛坯房验收这20个地方不检查你就亏了\n点赞 8500\n收藏 1.2万\n评论 340", "source": "data_screenshot"},
        ],
        "_transcripts": [
            {"file": "video/demo.wav", "text": "大家好我是装修老李。今天这期视频把毛坯房验收最关键的20个检查点全部列出来，你收房的时候对着这个清单查，基本不会漏。第一检查墙面空鼓，用空鼓锤敲一遍，空鼓面积超过20%必须要求开发商修复。第二检查地面平整度，用水平仪或者直接肉眼观察，落差超过5mm要标注出来。第三检查门窗开关是否顺畅，密封条有没有脱落。第四检查下水管是否通畅，带一瓶水倒进去试试。第五检查电路，用相位仪测每个插座。后面还有15项，我把完整清单放在评论区了，需要的去拿。记住验房发现问题不要急着签字，让开发商修好了再收。", "segments": 8, "duration": 187},
        ],
    },
    {
        "_record_id": "demo_rec_002",
        "_status": "待深拆",
        "原始标题": "AI帮我做了3套装修方案，省了2万设计费",
        "作者账号": "AI装修日记",
        "原始文案": "用AI生成了3套不同风格的装修方案，从布局到软装搭配全部搞定。最关键的是，AI根据我家户型和采光条件做的方案，比设计师给的还适合。",
        "关键词": "AI, 装修, 设计",
        "笔记链接": "https://www.xiaohongshu.com/demo/002",
        "发布时间": "1天前",
        "点赞数": 12300,
        "收藏数": 18000,
        "评论数": 520,
        "内容领域": "AI装修决策",
        "_ocr_texts": [
            {"file": "comments/screenshot_2.png", "text": "用的什么AI工具？求推荐\n我也想要方案，怎么弄\n真的假的？AI能比设计师专业？\n同问什么软件\n已经试了，确实好用"},
            {"file": "data/screenshot_2.png", "text": "小红书\nAI装修日记\nAI帮我做了3套装修方案\n点赞 1.2万\n收藏 1.8万\n评论 520", "source": "data_screenshot"},
        ],
        "_transcripts": [
            {"file": "video/demo2.wav", "text": "之前找装修公司设计费报价八千到两万不等，实在下不去手。后来试了下用AI做装修方案，没想到效果出奇好。我把户型图拍照上传，输入我家的需求和风格偏好——现代简约、三室两厅、预算25万、家里有小孩需要安全设计。AI生成了3套完整方案，包括平面布局图、效果图、软装清单和预算分配。最让我惊讶的是它考虑到了一些我自己都没想到的细节，比如儿童房的安全动线、厨房的黄金三角区。我把其中一套方案直接给了施工队，他们照着做了三个月，效果跟效果图几乎一样。如果你也在装修，强烈建议试一下，省下的设计费够买一套不错的沙发了。", "segments": 10, "duration": 245},
        ],
    },
]


def run_demo() -> Path:
    """Run a full demo workflow without Feishu connection."""
    print("=" * 54)
    print("  xhs-pipeline — Demo 模式")
    print("=" * 54)

    run_dir = Path("runs") / f"demo-{shanghai_now().strftime('%Y%m%d-%H%M%S')}"
    intake_dir = run_dir / "intake"
    intake_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n[1/3] 创建虚拟记录...")
    write_json_file(
        intake_dir / "imported.json",
        {"imported_at": iso_now(), "count": len(_DEMO_RECORDS), "records": _DEMO_RECORDS},
    )
    print(f"  已创建 {len(_DEMO_RECORDS)} 条 demo 记录")

    print(f"\n[2/3] 模拟提取结果...")
    write_json_file(intake_dir / "extracted.json", _DEMO_RECORDS)
    ocr_count = sum(1 for r in _DEMO_RECORDS if r.get("_ocr_texts"))
    ts_count = sum(1 for r in _DEMO_RECORDS if r.get("_transcripts"))
    print(f"  OCR 截图：{ocr_count} 条 | 视频转写：{ts_count} 条")

    print(f"\n[3/3] 生成分析报告...")
    report = generate_report(run_dir)

    print(f"\n{'=' * 54}")
    print(f"  Demo 完成！")
    print(f"  运行目录：{run_dir}")
    print(f"  分析报告：{report}")
    print(f"\n  查看报告内容：")
    print(f"    cat {report}")
    print(f"{'=' * 54}")

    return report


# ── CLI ──────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="小红书爆款分析工具 — 用户供稿流程")
    parser.add_argument("--base-token", default="", help="飞书 Base token；建议通过 LARK_BASE_TOKEN 环境变量提供")
    parser.add_argument("--identity", default="user", choices=["user", "bot"], help="lark-cli identity")
    parser.add_argument("--dry-run", action="store_true", help="只打印命令不执行")
    parser.add_argument("--config", default="", help=f"配置文件路径（默认: {default_config_path()}）")
    sub = parser.add_subparsers(dest="command", required=True)

    # Setup wizard
    sub.add_parser("setup").help = "启动设置向导（配置飞书 Base Token、表 ID 等内容）"

    # Schema / Template
    sub.add_parser("schema").help = "输出表结构"
    sub.add_parser("template").help = "输出模板 JSON"

    # Demo mode (no Feishu needed)
    sub.add_parser("demo").help = "运行 demo（不需要飞书连接）"

    # Generate offline report
    p = sub.add_parser("generate-report")
    p.add_argument("--run-dir", required=True, help="运行批次目录")

    # Init Base
    p = sub.add_parser("init-base")
    p.add_argument("--dry-run", dest="cmd_dry_run", action="store_true")

    # Import from Base
    p = sub.add_parser("import-from-base")
    p.add_argument("--run-dir")
    p.add_argument("--status", default="待深拆")
    p.add_argument("--max", type=int, default=10)
    p.add_argument("--no-download", action="store_true")

    # Extract attachments
    p = sub.add_parser("extract-attachments")
    p.add_argument("--run-dir")
    p.add_argument("--record-id")

    # Update single record
    p = sub.add_parser("update-record")
    p.add_argument("--table-id", required=True, help="分析表 Table ID")
    p.add_argument("record_id")
    p.add_argument("--analysis")
    p.add_argument("--level", choices=["强烈建议借鉴", "部分可参考", "无借鉴意义"])
    p.add_argument("--direction")
    p.add_argument("--outline")
    p.add_argument("--logic")
    p.add_argument("--comments")
    p.add_argument("--topics")
    p.add_argument("--task-card")
    p.add_argument("--no-copy")

    # Create complete analysis record
    p = sub.add_parser("create-analysis")
    p.add_argument("source_record_id", help="素材提交表的 record_id")
    p.add_argument("--title", required=True)
    p.add_argument("--author", default="")
    p.add_argument("--link", default="")
    p.add_argument("--publish-time", default="")
    p.add_argument("--likes", type=int, default=0)
    p.add_argument("--collect", type=int, default=0)
    p.add_argument("--comments-count", type=int, default=0)
    p.add_argument("--domain", default="其他")
    p.add_argument("--extraction", default="完整转写", choices=["完整转写", "部分提取", "页面降级", "失败"])
    p.add_argument("--evidence", default="已验证", choices=["已验证", "候选", "证据不足"])
    p.add_argument("--selection", default="深拆3", choices=["深拆3", "精选10"])
    p.add_argument("--note", default="用户供稿")
    p.add_argument("--comments-summary", default="")
    p.add_argument("--analysis", required=True)
    p.add_argument("--outline", default="", help="视频大纲：详细描述视频的内容结构和段落")
    p.add_argument("--reason", default="", help="爆款原因：一句话概括爆款逻辑")
    p.add_argument("--level", required=True, choices=["强烈建议借鉴", "部分可参考", "无借鉴意义"])
    p.add_argument("--direction", default="")

    return parser


def _resolve_run_dir(value: Optional[str]) -> Path:
    if value:
        return Path(value)
    now = shanghai_now()
    default_name = f"{now.strftime('%Y-W%V')}-xhs-pipeline"
    p = Path(cfg().get("paths", {}).get("runs_dir", "runs")) / default_name
    p.mkdir(parents=True, exist_ok=True)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        dr = args.dry_run or bool(getattr(args, "cmd_dry_run", False))
        cmd = args.command
        bt = args.base_token or os.environ.get(cfg()["lark"]["base_token_env_var"], "")
        ident = args.identity

        if cmd == "schema":
            print_schema()
            return 0
        if cmd == "template":
            print(json.dumps(template_payload(), ensure_ascii=False, indent=2))
            return 0
        if cmd == "demo":
            run_demo()
            return 0
        if cmd == "setup":
            from xhs_config import first_run_wizard
            first_run_wizard(str(default_config_path()))
            return 0
        if cmd == "generate-report":
            generate_report(Path(args.run_dir))
            return 0
        if cmd == "init-base":
            print(f"Base 表已处理：{ensure_base(bt, ident, dry_run=dr)}")
            return 0
        if cmd == "import-from-base":
            rd = _resolve_run_dir(args.run_dir)
            import_from_base(bt, ident, rd, args.status, args.max, no_download=args.no_download)
            return 0
        if cmd == "extract-attachments":
            rd = _resolve_run_dir(args.run_dir)
            extract_attachments(rd, args.record_id, bt=bt, identity=ident)
            return 0
        if cmd == "update-record":
            data = {}
            fm = {
                "分析结论": "analysis", "借鉴等级": "level", "借鉴方向": "direction",
                "视频结构大纲": "outline", "爆款逻辑": "logic",
                "热门评论摘要": "comments", "高讨论话题": "topics",
                "复刻任务卡": "task_card", "不建议照搬点": "no_copy",
            }
            for fn, attr in fm.items():
                v = getattr(args, attr, None)
                if v:
                    data[fn] = v
            if not data:
                print("未提供更新字段")
                return 1
            update_record_in_base(bt, args.table_id, args.record_id, data, ident)
            return 0
        if cmd == "create-analysis":
            rid = create_analysis_record(
                bt, ident, Path("."), args.source_record_id,
                args.title, args.analysis, args.level, args.direction,
                args.author, args.likes, args.comments_count,
                args.domain, args.extraction, args.evidence, args.selection,
                args.note, args.comments_summary, args.link, args.collect,
                args.publish_time, args.outline, args.reason,
            )
            return 0 if rid else 1
    except Exception as e:
        print(f"错误：{e}", file=sys.stderr)
        return 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
