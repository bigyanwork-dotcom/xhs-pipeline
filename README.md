# xhs-pipeline

> 把飞书 Base 变成小红书爆款分析流水线。用户传素材，工具自动提取文字 → 分析原因 → 写回结论。

[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-Claude%20Code%20%7C%20Codex%20%7C%20OpenClaw-blue)](SKILL.md)
![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-green)

---

## 它能做什么？

你在飞书 Base 上管一个小红书分析流程。用户把笔记素材（视频 + 评论截图）传到飞书表里，这个工具自动跑完：

1. **导入**：从飞书 Base 拉取待分析记录和附件
2. **提取**：easyocr 识别评论截图 + Whisper 转写视频语音
3. **分析**：把分析结论写回飞书 Base 分析表

中间不用打开浏览器、不用手动复制粘贴。

---

## 看一下效果

### Demo 模式（不需飞书连接）

```bash
python3 xhs_analysis_sop.py demo
```

跑完后直接产出一份完整的 markdown 报告：

```markdown
## 记录 #1：收房验房清单｜毛坯房验收这20个地方不检查你就亏了

| 字段 | 值 |
|---|---|
| 作者 | 装修老李 |
| 领域 | 交房准备 |
| 点赞 | 8500 | 收藏 | 12000 | 评论 | 340 |

### 评论截图 OCR

求清单！刚准备验房
mark 一下，下周收房用
能发一份电子版吗？

### 视频转写

大家好我是装修老李。今天这期视频把毛坯房验收最关键的20个检查点
全部列出来...
```

> `demo` 模式内置 2 条测试笔记，跑完的报告在 `runs/demo-*/analysis-report.md`。

---

## 快速开始

### 1. 安装依赖

```bash
pip install openai-whisper easyocr tzdata
npm install -g @larksuiteoapi/cli
```

### 2. 配置（首次运行自动启动向导）

```bash
python3 xhs_analysis_sop.py init-base
```

向导会检测依赖、探测飞书表 ID、生成 `xhs_config.json`。也可以手动复制示例配置：

```bash
cp xhs_config.example.json xhs_config.json
# 编辑 xhs_config.json 填入你的表 ID
```

### 3. 跑一遍标准流程

```bash
# 导入素材
python3 xhs_analysis_sop.py import-from-base --status 待深拆

# 提取文字
python3 xhs_analysis_sop.py extract-attachments

# 生成离线报告（可选，不连飞书也能看结果）
python3 xhs_analysis_sop.py generate-report --run-dir runs/<batch>

# 写回分析表
python3 xhs_analysis_sop.py create-analysis <record_id> \
  --title "笔记标题" --analysis "分析结论" --level 强烈建议借鉴
```

---

## 命令一览

| 命令 | 用途 |
|---|---|
| `schema` | 输出分析表字段结构 |
| `template` | 输出示例记录 JSON |
| `demo` | 运行 demo（不需飞书连接） |
| `init-base` | 创建/校验分析表字段 |
| `import-from-base` | 从素材表拉取记录 + 下载附件 |
| `extract-attachments` | OCR 评论截图 + Whisper 转写视频 |
| `update-record` | 更新分析表中的某条记录 |
| `create-analysis` | 创建完整分析记录 |
| `generate-report` | 生成离线分析报告（markdown） |

---

## 配置

配置文件 `xhs_config.json` 在首次运行时自动生成。主要配置项：

| 段 | 说明 |
|---|---|
| `lark.base_token_env_var` | 飞书 Base token 的环境变量名（默认 `LARK_BASE_TOKEN`） |
| `lark.analysis_table_id` | 分析日报表 ID |
| `lark.source_table_id` | 素材提交表 ID |
| `content_domains` | 内容领域列表 + 各领域关键词匹配规则 |
| `paths.runs_dir` | 运行批次目录（默认 `runs`） |

覆盖配置文件路径：`--config <path>` 或 `XHS_ANALYSIS_CONFIG` 环境变量。

---

## 和同类比有什么不同？

| | 本工具 | 纯提示词 Skill | 爬虫 SDK |
|---|---|---|---|
| OCR/Whisper 管线 | ✅ 内置 easyocr + Whisper | ❌ | ❌ |
| 飞书 Base 自动读写 | ✅ 导入 + 写回全自动 | ❌ | ❌ |
| 配置驱动可复刻 | ✅ JSON 配置，换赛道改一行 | ❌ | 部分 |
| 离线可测 | ✅ `demo` 命令内置测试数据 | ❌ | ❌ |
| 安装步骤 | pip + npm + lark-cli | 一行安装 | pip |

---

## 安全边界

- **不会** 修改素材表中的原始数据
- **不会** 自动发布笔记或评论
- **不会** 外传数据到第三方 API（OCR 和 Whisper 全部本地运行）
- **不会** 删除任何文件
- 写飞书 Base 需要显式执行 `create-analysis` 或 `update-record` 命令

---

## 环境要求

- Python 3.9+
- Node.js（用于 lark-cli）
- 可选：ffmpeg（Whisper 需要）

## 完整文档

- [安装指南](SETUP.md) — 更详细的步骤说明
- [SKILL.md](SKILL.md) — AI Agent 消费用
