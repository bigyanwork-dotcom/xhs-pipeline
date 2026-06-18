#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Config loader & first-run wizard for xhs-analysis-tool."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


# ── Defaults ─────────────────────────────────────────────────────

DEFAULT_CONTENT_DOMAINS = [
    {"name": "交房准备", "keywords": ["交房", "验房", "收房", "交付"]},
    {"name": "AI装修决策", "keywords": ["AI", "ai", "户型", "动线", "预算", "报价"]},
    {"name": "装修避坑监工", "keywords": ["避坑", "监工", "施工", "硬装", "材料", "插座", "用胶", "水电", "泥瓦"]},
    {"name": "家电家居", "keywords": ["家电", "家居", "居家", "好物", "水槽", "冰箱", "烟机", "洗碗机"]},
    {"name": "智能家居", "keywords": ["智能", "全屋智能"]},
    {"name": "空间布局", "keywords": ["布局", "空间", "小卧室", "床位"]},
    {"name": "其他", "keywords": []},
]

DEFAULT_SELECT_OPTIONS = {
    "time_window_options": ["48小时优先", "7天补足", "14天补充"],
    "evidence_options": ["已验证", "候选", "证据不足"],
    "selection_options": ["精选10", "深拆3"],
    "extraction_options": ["完整转写", "部分提取", "页面降级", "失败"],
    "reference_level_options": ["强烈建议借鉴", "部分可参考", "无借鉴意义"],
    "reference_direction_options": ["选题", "内容架构", "标题公式", "封面方向", "评论区钩子", "无"],
    "comment_signal_keywords": ["评论", "求", "资料", "链接", "方案", "清单", "争议", "痛点", "提问", "留言", "复刻"],
    "template_snippets": [
        "标题钩子", "展示装修痛点", "命中选题", "高频决策焦虑",
        "改成普通业主避坑任务", "页面取证阶段未完整展开评论",
    ],
    "deepdive_placeholders": ["需填写", "（填写", "| （填写） |"],
}

DEFAULT_FIELD_DEFINITIONS = [
    {"type": "text", "name": "笔记标题", "style": {"type": "plain"}},
    {"type": "datetime", "name": "采集日期", "style": {"format": "yyyy-MM-dd"}},
    {"type": "text", "name": "运行批次", "style": {"type": "plain"}},
    {"type": "text", "name": "笔记链接", "style": {"type": "url"}},
    {"type": "text", "name": "作者账号", "style": {"type": "plain"}},
    {"type": "text", "name": "发布时间", "style": {"type": "plain"}},
    {"type": "select", "name": "内容领域", "multiple": False,
     "options": [{"name": d["name"], "hue": "Blue", "lightness": "Lighter"}
                 for d in DEFAULT_CONTENT_DOMAINS]},
    {"type": "number", "name": "点赞数", "style": {"type": "plain", "precision": 0, "thousands_separator": True}},
    {"type": "number", "name": "收藏数", "style": {"type": "plain", "precision": 0, "thousands_separator": True}},
    {"type": "number", "name": "评论数", "style": {"type": "plain", "precision": 0, "thousands_separator": True}},
    {"type": "select", "name": "证据等级", "multiple": False,
     "options": [{"name": "已验证", "hue": "Green", "lightness": "Light"},
                 {"name": "候选", "hue": "Orange", "lightness": "Light"},
                 {"name": "证据不足", "hue": "Gray", "lightness": "Light"}]},
    {"type": "select", "name": "入选层级", "multiple": False,
     "options": [{"name": "精选10", "hue": "Blue", "lightness": "Light"},
                 {"name": "深拆3", "hue": "Purple", "lightness": "Light"}]},
    {"type": "select", "name": "视频提取状态", "multiple": False,
     "options": [{"name": "完整转写", "hue": "Green", "lightness": "Light"},
                 {"name": "部分提取", "hue": "Blue", "lightness": "Light"},
                 {"name": "页面降级", "hue": "Orange", "lightness": "Light"},
                 {"name": "失败", "hue": "Red", "lightness": "Light"}]},
    {"type": "text", "name": "热门评论摘要", "style": {"type": "plain"}},
    {"type": "text", "name": "证据说明", "style": {"type": "plain"}},
    {"type": "text", "name": "视频大纲", "style": {"type": "plain"}},
    {"type": "text", "name": "爆款原因", "style": {"type": "plain"}},
    {"type": "text", "name": "分析结论", "style": {"type": "plain"}},
    {"type": "select", "name": "借鉴等级", "multiple": False,
     "options": [{"name": "强烈建议借鉴", "hue": "Green", "lightness": "Light"},
                 {"name": "部分可参考", "hue": "Orange", "lightness": "Light"},
                 {"name": "无借鉴意义", "hue": "Red", "lightness": "Light"}]},
    {"type": "select", "name": "借鉴方向", "multiple": True,
     "options": [{"name": "选题", "hue": "Blue", "lightness": "Light"},
                 {"name": "内容架构", "hue": "Blue", "lightness": "Light"},
                 {"name": "标题公式", "hue": "Blue", "lightness": "Light"},
                 {"name": "封面方向", "hue": "Blue", "lightness": "Light"},
                 {"name": "评论区钩子", "hue": "Blue", "lightness": "Light"},
                 {"name": "无", "hue": "Gray", "lightness": "Light"}]},
    {"type": "text", "name": "口播文案", "style": {"type": "plain"}},
]

# The 内容领域 field uses dynamic options from content_domains in config,
# but we write the base structure here; the wizard rewrites that field.
DEFAULT_FIELD_DEFINITIONS_FOR_TEMPLATE = [
    *[f for f in DEFAULT_FIELD_DEFINITIONS if f["name"] != "内容领域"],
]


def script_dir() -> Path:
    return Path(__file__).resolve().parent


def default_config_path() -> Path:
    return script_dir() / "xhs_config.json"


def build_config(
    lark: dict,
    paths: dict,
    content_domains: list,
    select_options: dict,
) -> dict:
    """Build a complete config dict with field_definitions derived from content_domains."""
    domain_options = [{"name": d["name"], "hue": "Blue", "lightness": "Lighter"}
                      for d in content_domains]
    field_defs = []
    for f in DEFAULT_FIELD_DEFINITIONS:
        if f["name"] == "内容领域":
            field_defs.append({**f, "options": domain_options})
        else:
            field_defs.append(f)
    return {
        "version": "1.0",
        "lark": lark,
        "paths": paths,
        "content_domains": content_domains,
        "select_options": select_options,
        "field_definitions": field_defs,
    }


def field_definitions_from_config(cfg: dict) -> list:
    """Regenerate field definitions so 内容领域 options match content_domains."""
    domains = cfg.get("content_domains", DEFAULT_CONTENT_DOMAINS)
    domain_options = [{"name": d["name"], "hue": "Blue", "lightness": "Lighter"}
                      for d in domains]
    src = cfg.get("field_definitions") or DEFAULT_FIELD_DEFINITIONS
    field_defs = []
    for f in src:
        if f["name"] == "内容领域":
            field_defs.append({**f, "options": domain_options})
        else:
            field_defs.append(f)
    return field_defs


def content_domain_names(cfg: dict) -> list[str]:
    return [d["name"] for d in cfg.get("content_domains", [])]


def content_domain_keywords(cfg: dict) -> list[tuple[str, list[str]]]:
    return [(d["name"], d.get("keywords", [])) for d in cfg.get("content_domains", [])]


def load_config(path: Optional[str] = None) -> dict:
    p = Path(path) if path else default_config_path()
    if not p.exists():
        print("[INFO] 未找到配置文件，使用默认配置（schema/template/demo 无需配置即可运行）", file=sys.stderr)
        # Return a minimal viable config built from defaults
        return build_config(
            lark={
                "base_token_env_var": "LARK_BASE_TOKEN",
                "default_identity": "user",
                "analysis_table_id": "",
                "analysis_table_name": "小红书爆款分析日报",
                "source_table_id": "",
                "source_table_name": "06_小红书爆款素材提交",
            },
            paths={"runs_dir": "runs"},
            content_domains=DEFAULT_CONTENT_DOMAINS,
            select_options=DEFAULT_SELECT_OPTIONS,
        )
    raw = json.loads(p.read_text(encoding="utf-8"))
    errors = validate_config(raw)
    if errors:
        print("配置校验失败:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    # Ensure field_definitions are up-to-date with content_domains
    raw["field_definitions"] = field_definitions_from_config(raw)
    return raw
    raw = json.loads(p.read_text(encoding="utf-8"))
    errors = validate_config(raw)
    if errors:
        print("配置校验失败:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    # Ensure field_definitions are up-to-date with content_domains
    raw["field_definitions"] = field_definitions_from_config(raw)
    return raw


def validate_config(cfg: dict) -> list[str]:
    errors = []
    if "lark" not in cfg:
        errors.append("缺少 lark 段")
    else:
        lk = cfg["lark"]
        if not lk.get("analysis_table_id") and not lk.get("analysis_table_name"):
            errors.append("lark.analysis_table_id 和 lark.analysis_table_name 至少填一个")
        if not lk.get("source_table_id") and not lk.get("source_table_name"):
            errors.append("lark.source_table_id 和 lark.source_table_name 至少填一个")
    if "content_domains" not in cfg or not cfg["content_domains"]:
        errors.append("缺少 content_domains，至少需要一个领域")
    else:
        names = [d["name"] for d in cfg["content_domains"] if d.get("name")]
        if not names:
            errors.append("content_domains 中每个领域需有 name")
    return errors


# ── First-run wizard ─────────────────────────────────────────────


def check_command(cmd: str) -> Optional[str]:
    path = shutil.which(cmd)
    if path:
        return path
    # Extra known paths
    for c in [
        "/usr/local/bin/" + cmd,
        "/opt/homebrew/bin/" + cmd,
        str(Path.home() / ".npm-global" / "bin" / cmd),
        str(Path.home() / "node_modules" / ".bin" / cmd),
    ]:
        if Path(c).exists():
            return c
    return None


def prompt(default: str, label: str) -> str:
    val = input(f"  {label} [{default}]: ").strip()
    return val or default


def prompt_optional(label: str, hint: str = "") -> str:
    hint_str = f" ({hint})" if hint else ""
    val = input(f"  {label}{hint_str}: ").strip()
    return val


def first_run_wizard(output_path: str) -> None:
    print("=" * 54)
    print("  小红书爆款分析工具 — 首次运行设置")
    print("=" * 54)

    # ── Step 1: Dependency check ──
    print("\n[1/5] 依赖检查")
    lark_path = check_command("lark-cli")
    if lark_path:
        print(f"  [OK] lark-cli: {lark_path}")
    else:
        print("  [WARN] lark-cli 未安装。后续飞书操作将不可用。")
        print(f"         安装: npm install -g @larksuiteoapi/cli")

    # ── Step 2: Base Token ──
    print("\n[2/5] 飞书 Base 认证")
    default_token = os.environ.get("LARK_BASE_TOKEN", "")
    if default_token:
        print(f"  检测到环境变量 LARK_BASE_TOKEN（已设置）")
    else:
        print("  未设置 LARK_BASE_TOKEN 环境变量。")
        print("  Base Token 可通过三种方式提供：")
        print("    1) 设置环境变量: export LARK_BASE_TOKEN=<token>")
        print("    2) 命令行参数: --base-token <token>")
        print("    3) 无需 Base 操作（仅用模板/表结构命令）")
        print()
    token = prompt_optional("lark-cli 的 Base Token（回车跳过）")

    lark_cfg = {
        "base_token_env_var": "LARK_BASE_TOKEN",
        "default_identity": "user",
        "analysis_table_id": "",
        "analysis_table_name": "小红书爆款分析日报",
        "source_table_id": "",
        "source_table_name": "06_小红书爆款素材提交",
    }
    print()

    # ── Step 3: Probe Base ──
    print("[3/5] 表 ID 探测")
    bt = token or os.environ.get("LARK_BASE_TOKEN", "")
    if bt and lark_path:
        print("  正在连接飞书 Base 并探测表 ID...")
        try:
            r = subprocess.run(
                [lark_path, "base", "+table-list", "--as", "user",
                 "--base-token", bt, "--limit", "50"],
                text=True, capture_output=True, timeout=15,
            )
            if r.returncode == 0:
                data = _parse_lark_tables(r.stdout)
                for table in data:
                    name = table.get("name", "")
                    tid = table.get("table_id", "")
                    if name == lark_cfg["analysis_table_name"]:
                        lark_cfg["analysis_table_id"] = tid
                        print(f"  [OK] 分析表「{name}」→ {tid}")
                    elif name == lark_cfg["source_table_name"]:
                        lark_cfg["source_table_id"] = tid
                        print(f"  [OK] 素材表「{name}」→ {tid}")
                if not lark_cfg["analysis_table_id"]:
                    print(f"  [WARN] 未找到分析表「{lark_cfg['analysis_table_name']}」")
                if not lark_cfg["source_table_id"]:
                    print(f"  [WARN] 未找到素材表「{lark_cfg['source_table_name']}」")
            else:
                print(f"  [WARN] 连接失败: {r.stderr[:200]}")
        except Exception as e:
            print(f"  [WARN] 探测异常: {e}")
    else:
        print("  跳过（无 Base Token 或 lark-cli）")

    # Allow manual override
    print()
    if not lark_cfg["analysis_table_id"]:
        tid = prompt_optional(
            f"分析表 Table ID（留空则用表名「{lark_cfg['analysis_table_name']}」匹配）"
        )
        if tid:
            lark_cfg["analysis_table_id"] = tid
    if not lark_cfg["source_table_id"]:
        tid = prompt_optional(
            f"素材表 Table ID（留空则用表名「{lark_cfg['source_table_name']}」匹配）"
        )
        if tid:
            lark_cfg["source_table_id"] = tid

    # ── Step 4: Content domains ──
    print("\n[4/5] 内容领域配置")
    print("  默认领域：")
    for d in DEFAULT_CONTENT_DOMAINS:
        kws = ", ".join(d["keywords"]) if d["keywords"] else "（兜底）"
        print(f"    - {d['name']}  [{kws}]")
    modify = input("  修改领域配置？(y/N): ").strip().lower()
    domains = list(DEFAULT_CONTENT_DOMAINS)
    if modify == "y":
        domains = _edit_domains(domains)

    # ── Step 5: Generate config ──
    print("\n[5/5] 生成配置")
    cfg = build_config(
        lark=lark_cfg,
        paths={"runs_dir": "runs"},
        content_domains=domains,
        select_options=DEFAULT_SELECT_OPTIONS,
    )
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"  配置已保存到: {out}")

    # Verify
    print()
    if lark_path and bt:
        print("  正在验证连接...")
        try:
            r = subprocess.run(
                [lark_path, "base", "+table-list", "--as", "user",
                 "--base-token", bt, "--limit", "10"],
                text=True, capture_output=True, timeout=15,
            )
            if r.returncode == 0:
                print("  [OK] 飞书 Base 连接正常")
            else:
                print(f"  [WARN] 连接验证失败: {r.stderr[:100]}")
        except Exception:
            pass

    print()
    print("  配置完成！你现在可以运行:")
    print(f"    python3 {script_dir() / 'xhs_analysis_sop.py'} --help")
    print("  或查看 SETUP.md 获取完整使用指南。")
    print()


def _parse_lark_tables(stdout: str) -> list[dict]:
    """Parse lark-cli table-list output to extract table names and IDs."""
    try:
        data = json.loads(stdout)
        items = data.get("data", {}).get("items", [])
        if items and isinstance(items[0], dict) and "name" in items[0]:
            return items
        tables = data.get("data", {}).get("tables", [])
        if tables:
            return tables
    except (json.JSONDecodeError, AttributeError):
        pass
    return []


def _edit_domains(domains: list) -> list:
    """Interactive domain editing."""
    new_list = []
    for i, d in enumerate(domains):
        new_name = input(f"\n  领域 #{i+1}: 名称 [{d['name']}]: ").strip()
        if not new_name:
            new_name = d["name"]
        kw_input = input(f"  关键词（逗号分隔）[{','.join(d['keywords'])}]: ").strip()
        kws = [k.strip() for k in kw_input.split(",") if k.strip()] if kw_input else list(d["keywords"])
        new_list.append({"name": new_name, "keywords": kws})

    while True:
        more = input("\n  添加新领域？(y/N): ").strip().lower()
        if more != "y":
            break
        name = input("  新领域名称: ").strip()
        if not name:
            continue
        kw_input = input("  关键词（逗号分隔）: ").strip()
        kws = [k.strip() for k in kw_input.split(",") if k.strip()]
        new_list.append({"name": name, "keywords": kws})

    return new_list


# ── CLI (direct execution for wizard) ────────────────────────────


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else str(default_config_path())
    first_run_wizard(path)
