#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
NUWA_EXAMPLES_DIR = APP_DIR / "vendor" / "nuwa-skill" / "examples"
OPENCLAW_SKILLS_DIR = Path.home() / ".openclaw" / "workspace" / "skills"

DEFAULT_ADVISORS = [
    "steve-jobs-perspective",
    "elon-musk-perspective",
    "munger-perspective",
    "feynman-perspective",
    "ilya-sutskever-perspective",
    "paul-graham-perspective",
]

FALLBACK_PERSONAS = {
    "史蒂夫·乔布斯": "关注用户体验、端到端产品整合、审美、简化选择和强烈的产品直觉。",
    "比尔·盖茨": "关注平台战略、商业模式、执行纪律、软件生态和规模化分发。",
    "埃隆·里夫·马斯克": "关注第一性原理、工程极限、速度、垂直整合和高风险高回报。",
    "查理·芒格": "关注反向思考、激励机制、长期复利、避免愚蠢错误和机会成本。",
    "理查德·费曼": "关注物理直觉、可验证性、简洁解释、实验精神和识别伪复杂。",
    "伊尔亚·苏茨克维": "关注 AI 能力边界、模型训练、数据、对齐、安全和技术路径依赖。",
    "保罗·格雷厄姆": "关注创业早期、用户真实需求、快速迭代、创始人特质和非规模化行动。",
    "刘慈欣": "关注长期尺度、系统性风险、技术文明、宏大叙事和极端情境下的选择。",
}

LEGACY_ID_BY_NAME = {
    "史蒂夫·乔布斯": "steve-jobs-perspective",
    "埃隆·里夫·马斯克": "elon-musk-perspective",
    "查理·芒格": "munger-perspective",
    "理查德·费曼": "feynman-perspective",
    "伊尔亚·苏茨克维": "ilya-sutskever-perspective",
    "保罗·格雷厄姆": "paul-graham-perspective",
}

LEGACY_DISPLAY_BY_ID = {v: k for k, v in LEGACY_ID_BY_NAME.items()}

SHORT_DESCRIPTIONS = {
    "andrej-karpathy-perspective": "AI研究者与教育者，擅长深度学习、技术直觉和工程落地。",
    "elon-musk-perspective": "连续创业者，擅长第一性原理、工程极限和高强度执行。",
    "feynman-perspective": "诺奖物理学家，擅长拆解本质、验证理解和反伪科学。",
    "ilya-sutskever-perspective": "AI科学家，擅长模型能力、训练路径和AI安全判断。",
    "mrbeast-perspective": "内容创业者，擅长用户注意力、传播实验和增长机制。",
    "munger-perspective": "投资家与思想家，擅长反向思考、激励机制和长期复利。",
    "naval-perspective": "创业者与投资人，擅长杠杆、财富创造和人生策略。",
    "paul-graham-perspective": "YC创始人，擅长创业早期、用户需求和产品迭代。",
    "steve-jobs-perspective": "苹果联合创始人，擅长产品体验、审美取舍和端到端整合。",
    "sun-yuchen-perspective": "加密创业者，擅长流量运营、叙事包装和市场博弈。",
    "taleb-perspective": "风险思想家，擅长黑天鹅、反脆弱和尾部风险识别。",
    "trump-perspective": "商业与政治人物，擅长媒体议程、谈判姿态和大众动员。",
    "x-mastery-mentor": "X平台增长顾问，擅长个人品牌、内容定位和影响力复利。",
    "zhang-yiming-perspective": "字节跳动创始人，擅长信息分发、组织建设和延迟满足。",
    "zhangxuefeng-perspective": "升学规划顾问，擅长教育选择、就业导向和现实决策。",
    "guan-zhiou-perspective": "现任湖北省委书记。",
    "li-dianxun-perspective": "现任二十届中央候补委员，湖北省委副书记，湖北省人民政府省长、党组书记。",
    "sheng-yuechun-perspective": "现任湖北省委常委、武汉市委书记、武汉警备区党委第一书记。",
    "xiong-zhengyu-perspective": "现任武汉市委副书记、武汉市人民政府市长。",
    "dong-yuhua-perspective": "现任武汉市人民政府副市长、武汉市公安局局长。",
}

DISPLAY_NAME_BY_ID = {
    "guan-zhiou-perspective": "关志鸥",
    "li-dianxun-perspective": "李殿勋",
    "sheng-yuechun-perspective": "盛阅春",
    "xiong-zhengyu-perspective": "熊征宇",
    "dong-yuhua-perspective": "董煜华",
}


def list_persona_candidates():
    candidates = []
    seen = set()
    if NUWA_EXAMPLES_DIR.exists():
        for skill_path in sorted(NUWA_EXAMPLES_DIR.glob("*/SKILL.md")):
            _append_candidate(candidates, seen, skill_path)
    if OPENCLAW_SKILLS_DIR.exists():
        for skill_path in sorted(OPENCLAW_SKILLS_DIR.glob("*-perspective/SKILL.md")):
            _append_candidate(candidates, seen, skill_path)
    if candidates:
        return candidates
    return [{"id": name, "name": name, "description": text, "path": ""} for name, text in FALLBACK_PERSONAS.items()]


def selected_advisor_ids(config):
    advisor_cfg = config.get("advisors", {})
    selected = advisor_cfg.get("selected") or DEFAULT_ADVISORS
    available = {candidate["id"] for candidate in list_persona_candidates()}
    selected = [advisor_id for advisor_id in selected if advisor_id in available]
    if selected:
        return selected
    return [candidate["id"] for candidate in list_persona_candidates()[:6]]


def load_personas(config):
    selected_ids = selected_advisor_ids(config)
    candidates = {candidate["id"]: candidate for candidate in list_persona_candidates()}
    personas = {}
    source = "nuwa" if NUWA_EXAMPLES_DIR.exists() else "fallback"

    for advisor_id in selected_ids:
        candidate = candidates.get(advisor_id)
        if not candidate:
            continue
        if candidate.get("path"):
            _, _, body = _read_skill(Path(candidate["path"]))
            personas[candidate["name"]] = body
        else:
            personas[candidate["name"]] = FALLBACK_PERSONAS.get(candidate["name"], candidate.get("description", ""))

    if personas:
        return personas, source

    legacy_path = config.get("persona", {}).get("persona_path", "")
    if legacy_path and os.path.exists(os.path.expanduser(legacy_path)):
        loaded = _load_configured_personas(os.path.expanduser(legacy_path))
        if loaded:
            return loaded, "configured"
    return FALLBACK_PERSONAS.copy(), "fallback"


def _candidate_from_skill_path(skill_path):
    skill_id, description, body = _read_skill(skill_path)
    return {
        "id": skill_id,
        "name": _display_name(skill_id, body),
        "description": SHORT_DESCRIPTIONS.get(skill_id, _compact_description(description)),
        "path": str(skill_path)
    }


def _append_candidate(candidates, seen, skill_path):
    candidate = _candidate_from_skill_path(skill_path)
    if candidate["id"] not in seen:
        candidates.append(candidate)
        seen.add(candidate["id"])


def _read_skill(skill_path):
    text = skill_path.read_text(encoding="utf-8").strip()
    skill_id = skill_path.parent.name
    description = ""
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            frontmatter = parts[1]
            body = parts[2].strip()
            name_match = re.search(r"^name:\s*(.+)$", frontmatter, flags=re.M)
            if name_match:
                skill_id = name_match.group(1).strip().strip('"\'')
            description_match = re.search(r"^description:\s*\|?\s*\n(?P<body>(?:\s+.+\n?)*)", frontmatter, flags=re.M)
            if description_match:
                description = " ".join(line.strip() for line in description_match.group("body").splitlines() if line.strip())
            else:
                single = re.search(r"^description:\s*(.+)$", frontmatter, flags=re.M)
                if single:
                    description = single.group(1).strip()
    return skill_id, description, body


def _display_name(skill_id, body):
    if skill_id in DISPLAY_NAME_BY_ID:
        return DISPLAY_NAME_BY_ID[skill_id]
    if skill_id in LEGACY_DISPLAY_BY_ID:
        return LEGACY_DISPLAY_BY_ID[skill_id]
    title = next((line.lstrip("# ").strip() for line in body.splitlines() if line.startswith("# ")), "")
    if title:
        name = title.split("·", 1)[0].strip()
        return re.sub(r"\s*思维操作系统$", "", name).strip()
    name = skill_id.replace("-perspective", "").replace("-", " ").strip()
    return name.title()


def _compact_description(description):
    description = re.sub(r"\s+", " ", description).strip()
    return description[:180] + "..." if len(description) > 180 else description


def _load_configured_personas(path):
    if path.endswith(".json"):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {str(name): str(text).strip() for name, text in data.items() if str(text).strip()}

    if path.endswith((".md", ".txt", ".skill")):
        with open(path, "r", encoding="utf-8") as f:
            text = f.read().strip()
        return {advisor: f"{persona}\n\n补充人格库内容：\n{text}" for advisor, persona in FALLBACK_PERSONAS.items()}

    return None
