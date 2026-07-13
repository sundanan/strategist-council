# 军师团 (Strategist Council)

一个本地运行的 AI 决策辅助工具。把你的想法抛给一支由多位"顾问人格"组成的军师团（乔布斯、马斯克、芒格、费曼……），让他们从各自视角展开讨论，最终汇总成会议纪要、SWOT 分析和行动建议。基于 Flask 的网页应用，数据保存在本地。

## 功能特性

- **🧠 多视角研讨**：内置多位思想家/企业家的顾问人格，从不同角度评估你的想法
- **📋 结构化产出**：自动生成会议纪要、SWOT 分析、可执行行动清单
- **👥 自定义顾问阵容**：可选择参会的顾问组合
- **💾 历史存档**：会议记录保存在本地 SQLite，可回顾
- **🔌 兼容任意模型**：对接任意 OpenAI 兼容的大模型 API

## 环境要求

- Python 3.8+
- 一个 OpenAI 兼容的大模型 API

## 安装

```bash
git clone https://github.com/sundanan/strategist-council.git
cd strategist-council
pip install -r requirements.txt
```

## 关于顾问人设（vendor 目录）

各位顾问的**详细人设**来自 `vendor/nuwa-skill/examples/<顾问名>/SKILL.md`。该目录为引入的第三方内容，**未包含在本仓库中**（已在 `.gitignore` 排除）。

- 若 `vendor/nuwa-skill/examples/` 不存在，程序会自动使用 `personas.py` 中内置的**简版人设**（`FALLBACK_PERSONAS`）兜底，功能仍可正常运行，只是人设描述较简略。
- 如需完整人设，可自行准备符合上述结构的 `SKILL.md` 文件；或将个人 skill 放在 `~/.openclaw/workspace/skills/<name>-perspective/SKILL.md`，程序也会自动加载。

## 配置

首次运行后，在网页的设置中填写大模型 API 信息，配置会保存到 `~/.strategist-council/config.json`：

- `api_key`：模型 API 密钥
- `base_url`：OpenAI 兼容接口地址
- `model`：模型名称
- `temperature`：采样温度（默认 0.4）

## 运行

```bash
python3 app.py --port 5300
```

或使用启动脚本（会自动打开浏览器）：

```bash
./launch.sh
```

默认访问地址：<http://127.0.0.1:5300>

## 技术栈

Flask · SQLite · requests

## License

[MIT](LICENSE)
