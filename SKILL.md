---
name: xhs-pipeline
description: 小红书爆款分析工具。用户上传素材到飞书 Base → 自动 OCR 评论截图 + Whisper 转写视频 → 分析结论写回飞书。配置驱动，可复刻到任意飞书 Base。
trigger:
  - 分析新爆款
  - 检查新素材
  - 深拆素材
  - 跑一遍分析流水线
  - 处理待分析笔记
  - xhs 深拆
  - xhs 素材分析
runtime: [claude-code, codex, openclaw]
---

# 小红书爆款分析工具 — 自动分析流水线

用户上传笔记素材到飞书 Base 后，工具自动跑完后续所有步骤：拉取记录 → 下载附件 → OCR 评论截图 → Whisper 转写视频 → 分析结论写回 Base。

## 首次安装：配置引导

**如果你是第一次运行这个工具，先走配置流程，不要直接开始分析。**

### 步骤一：运行设置向导

```bash
python3 xhs_analysis_sop.py setup
```

设置向导会交互式完成 5 步：依赖检查 → 飞书 Base 认证 → 表 ID 探测 → 内容领域配置 → 生成 `xhs_config.json`。

**Agent 职责：** 运行向导后，引导用户逐项完成输入。用户不清楚 Base Token 在哪获取时，告知：
- 打开 https://open.feishu.cn/app
- 找到有权限的应用
- 在应用的安全设置里获取 Base Token

### 步骤二：验证配置

```bash
# 查看表结构（确认飞书连接正常）
python3 xhs_analysis_sop.py schema

# 初始化/校验分析表字段
python3 xhs_analysis_sop.py init-base

# 跑一次 demo，看工具能产出什么（不需飞书连接）
python3 xhs_analysis_sop.py demo
```

## 快速开始

```bash
# 先跑一次 demo，看工具能产出什么（不需飞书连接）
python3 xhs_analysis_sop.py demo

# 查看所有命令
python3 xhs_analysis_sop.py --help
```

## 标准工作流

### Step 1: 导入素材

素材表记录状态必须为 `待深拆`（默认，可用 `--status` 指定其他值）。

```bash
python3 xhs_analysis_sop.py import-from-base --status 待深拆
```

产出物：
- 附件下载到 `runs/<batch>/intake/<record_id>/`
- 导入清单：`runs/<batch>/intake/imported.json`

检查点：目录有 `imported.json` 且 `count > 0` 才可进入下一步。

### Step 2: 提取文字

```bash
python3 xhs_analysis_sop.py extract-attachments
```

产出物：
- OCR 评论文字 + Whisper 转写稿
- 提取结果：`runs/<batch>/intake/extracted.json`

检查点：`extracted.json` 存在且有记录含 `_ocr_texts` 或 `_transcripts`。

### Step 3: 分析后写回

```bash
python3 xhs_analysis_sop.py create-analysis <source_record_id> \
  --title "笔记标题" \
  --author "作者" \
  --analysis "分析结论" \
  --level 强烈建议借鉴
```

### 备选：先跑离线报告再看

```bash
# 导入 + 提取完后，不连飞书也能生成分析报告
python3 xhs_analysis_sop.py generate-report --run-dir runs/<batch>
```

产出 `runs/<batch>/analysis-report.md`，可直接发给团队审阅。

## 首次配置

1. 直接跑任意命令 → 自动启动设置向导，生成 `xhs_config.json`
2. 设置 `LARK_BASE_TOKEN` 环境变量（飞书 Base token）
3. 向导会探测表 ID，也可在配置中手动填写

## 环境要求

- Python 3.9+
- Node.js + `@larksuiteoapi/cli`（飞书 Base 访问）
- Pip 包：`openai-whisper easyocr tzdata`
- 可选：`ffmpeg`（Whisper 需要）

## 失败模式

| 场景 | 现象 | 处理方式 |
|------|------|----------|
| 飞书 Token 未设置 | `缺少飞书 Base token` | 设 `LARK_BASE_TOKEN` 或用 `--base-token` |
| lark-cli 未安装 | `未找到 lark-cli` | `npm install -g @larksuiteoapi/cli` |
| 素材表无待处理记录 | `没有找到记录` | 检查素材表状态字段是否为"待深拆" |
| easyocr 未安装 | `easyocr 未安装，跳过 OCR` | `pip install easyocr`，不影响其他步骤 |
| Whisper 未安装 | `whisper 未安装，跳过转写` | `pip install openai-whisper` |
| OCR 部分失败 | 某张截图报错，其他正常 | 不影响同一笔记的其他截图处理 |
| 视频转写失败 | `转写失败: ffmpeg error` | 确认已装 ffmpeg，视频文件是否损坏 |
| IP 不在飞书白名单 | `IP xxx 被拒绝` | 飞书开放平台 → 应用 → 安全设置 → 添加 IP |
| 配置校验失败 | `配置校验失败: 缺少 xxx` | 运行设置向导重新生成配置 |

## 安全边界

- **不会** 修改素材表中的原始数据
- **不会** 自动发布笔记或评论
- **不会** 外传数据到第三方 API（OCR 和 Whisper 全部本地运行）
- **不会** 删除任何文件（已有文件用 `--overwrite` 覆盖）
- 所有飞书 Base 写操作需通过 `create-analysis` 或 `update-record` 显式执行
