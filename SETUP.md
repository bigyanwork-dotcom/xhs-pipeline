# 小红书爆款分析工具 — 安装指南

## 概述

这个工具自动处理小红书爆款分析的**用户供稿流程**：

1. 用户在飞书 Base 素材表上传笔记素材
2. 工具自动拉取记录和附件
3. OCR 识别评论截图、Whisper 转写视频语音
4. 分析结论写回飞书 Base 分析表

整个过程只需要一个 Python 脚本 + 一个 JSON 配置文件。

---

## 前置要求

- **操作系统**：macOS 或 Linux
- **Python** 3.9 或更高版本
- **Node.js**（用于 lark-cli，飞书 Base 的 CLI 工具）

## 第一步：安装依赖

### Python 包

```bash
# 推荐在虚拟环境中安装
pip install openai-whisper easyocr tzdata
```

- `openai-whisper` — 视频语音转文字（需 ffmpeg 支持）
- `easyocr` — 评论截图文字识别
- `tzdata` — 时区支持（部分系统需要）

### Lark CLI（飞书 Base 操作）

```bash
npm install -g @larksuiteoapi/cli
```

验证安装：

```bash
lark-cli --version
```

### ffmpeg（可选，Whisper 需要）

macOS：

```bash
brew install ffmpeg
```

Linux（Ubuntu/Debian）：

```bash
sudo apt install ffmpeg
```

## 第二步：准备飞书 Base

你需要在飞书里创建一个 Base，里面**至少包含两个表**：

### 1. 素材提交表（用户上传素材）

结构可自定义，但工具会用到以下字段（名称需匹配）：

| 字段名 | 类型 | 说明 |
|--------|------|------|
| 原始标题 | 文本 | 笔记标题 |
| 作者账号 | 文本 | 作者昵称 |
| 笔记链接 | 文本 | 笔记 URL |
| 原始文案 | 多行文本 | 笔记正文文案 |
| 关键词 | 文本 | 核心关键词 |
| 发布时间 | 文本 | 发布时间 |
| 点赞数 | 数字 | 互动数据 |
| 收藏数 | 数字 | 互动数据 |
| 评论数 | 数字 | 互动数据 |
| 内容领域 | 单选 | 内容分类 |
| 提交状态 | 单选 | 待深拆 / 深拆中 / 已入库 |
| 视频素材 | 附件 | 用户上传的视频 |
| 评论区截图 | 附件 | 评论区的截图 |
| 封面素材 | 附件 | 笔记封面图 |
| 数据截图 | 附件 | 展示互动数据（点赞/收藏/评论）的截图 |
| 用户重点拆解方向 | 文本 | 用户希望重点分析的点 |

> 表名默认是 `06_小红书爆款素材提交`，可在配置文件 `lark.source_table_name` 中修改。

### 2. 分析日报表（写入分析结果）

工具会自动创建/校验以下字段（共 22 个）：

笔记标题、采集日期、运行批次、笔记链接、作者账号、发布时间、内容领域、点赞数、收藏数、评论数、证据等级、入选层级、视频提取状态、热门评论摘要、证据说明、视频大纲、爆款原因、分析结论、借鉴等级、借鉴方向、口播文案

> 表名默认是 `小红书爆款分析日报`，可在配置文件 `lark.analysis_table_name` 中修改。

### 获取 Base Token

1. 打开 [飞书开放平台](https://open.feishu.cn/app)
2. 找到你的应用（或创建一个企业自建应用）
3. 将 Base 添加到应用的权限范围
4. 获取 Base Token（路径：Base 的 URL 中的 `base_xxx` 部分）

## 第三步：配置

### 方法 A：使用设置向导（推荐）

直接运行任意命令，工具会自动检测到没有配置文件并启动交互式设置向导：

```bash
cd xhs-analysis-tool/
python3 xhs_analysis_sop.py schema
```

向导会引导你完成：

1. 检查依赖是否安装
2. 配置飞书 Base Token
3. 自动探测表 ID
4. 配置内容领域（默认装修赛道 7 个领域，可修改）
5. 验证连接
6. 生成 `xhs_config.json`

### 方法 B：手动配置

复制示例配置并编辑：

```bash
cp xhs_config.example.json xhs_config.json
```

主要需要修改 `lark` 段：

```json
{
  "lark": {
    "analysis_table_id": "你的分析表ID",
    "analysis_table_name": "小红书爆款分析日报",
    "source_table_id": "你的素材表ID",
    "source_table_name": "06_小红书爆款素材提交"
  }
}
```

表 ID 可以用 `lark-cli base +table-list` 查看。

### 配置环境变量

```bash
export LARK_BASE_TOKEN="your_base_token_here"
```

建议加到 shell 配置文件（`~/.zshrc` 或 `~/.bashrc`）中持久化。

## 第四步：验证

```bash
# 查看表结构（确认配置正常）
python3 xhs_analysis_sop.py schema

# 初始化/校验分析表字段
python3 xhs_analysis_sop.py init-base

# 输出示例记录
python3 xhs_analysis_sop.py template
```

## 第五步：使用

完整的标准流程：

```bash
# 1. 导入素材（从状态为"待深拆"的记录开始）
python3 xhs_analysis_sop.py import-from-base

# 2. 提取文字（OCR + Whisper）
python3 xhs_analysis_sop.py extract-attachments

# 3. 创建分析记录写回 Base
python3 xhs_analysis_sop.py create-analysis <record_id> \
  --title "..." --analysis "..." --level 强烈建议借鉴
```

详细用法见 `SKILL.md`。

## 配置文件路径

| 方式 | 命令/变量 |
|------|-----------|
| 默认 | 脚本同目录下的 `xhs_config.json` |
| 环境变量 | `export XHS_ANALYSIS_CONFIG=/path/to/config.json` |
| 命令行参数 | `--config /path/to/config.json` |

## 常见问题

### lark-cli 未找到

```bash
npm install -g @larksuiteoapi/cli
```

### IP 不在白名单

飞书开放平台 → 应用 → 安全设置 → 添加 IP 白名单。

### Whisper 模型下载慢

首次运行时会自动下载模型（约 1.4G），需要稳定的网络。

### easyocr 首次运行慢

首次加载会下载识别模型，后续会缓存。

### 连接 Base 失败

确认：
- `LARK_BASE_TOKEN` 已正确设置
- Base 已添加到应用的权限范围
- IP 在应用的白名单中
- Token 未过期
