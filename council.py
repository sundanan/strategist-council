#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import re
import time

from personas import load_personas


class CouncilRunner:
    def __init__(self, llm_client, config, progress=None, logger=None):
        self.llm = llm_client
        self.personas, self.persona_source = load_personas(config)
        self.advisors = list(self.personas.keys())
        self.progress = progress or (lambda message, current=None, total=None, latest_output=None: None)
        self.logger = logger or (lambda event: None)
        if not 2 <= len(self.advisors) <= 8:
            raise ValueError("请勾选 2-8 位军师")

    def run(self, idea):
        self.progress("正在启动决策会议", 0, self._estimated_steps())
        first_round = self.run_first_round(idea)
        secretary = self.extract_disagreements(idea, first_round)
        debate = self.run_debate(idea, first_round, secretary.get("disagreements", []))
        report = self.generate_report(idea, first_round, secretary, debate)
        self.progress("会议完成，已生成简版纪要和 SWOT", self._estimated_steps(), self._estimated_steps())
        return {
            "success": True,
            "persona_source": self.persona_source,
            "advisors": self.advisors,
            "disclaimer": self._disclaimer(),
            "idea_summary": report.get("idea_summary", idea),
            "first_round": first_round,
            "consensus": secretary.get("consensus", []),
            "disagreements": secretary.get("disagreements", []),
            "debate": debate,
            "minutes": report.get("minutes", ""),
            "swot": report.get("swot", {"strengths": [], "weaknesses": [], "opportunities": [], "threats": []}),
            "actions": report.get("actions", [])
        }

    def run_first_round(self, idea):
        results = []
        total = self._estimated_steps()
        for index, advisor in enumerate(self.advisors, start=1):
            self.progress(f"首轮独立判断：{advisor} 正在评估机会、风险和关键建议", index - 1, total)
            messages = [
                {"role": "system", "content": self._advisor_system_prompt(advisor)},
                {"role": "user", "content": f"用户的决策议题：\n{idea}\n\n请给出第一轮独立意见。不要引用、预判或回应其他军师。请保持你的表达风格，但目标是严肃决策支持，不要表演化。输出包括：\n1. 核心判断\n2. 最大机会\n3. 最大风险\n4. 最关键建议"}
            ]
            retry_factory = lambda advisor=advisor: [
                {"role": "system", "content": self._soft_advisor_system_prompt(advisor)},
                {"role": "user", "content": f"用户的决策议题：\n{idea}\n\n请基于上述公开判断框架与思想风格，给出第一轮独立决策意见。不要自称或扮演该人物本人，不要输出免责或拒绝说明。输出包括：\n1. 核心判断\n2. 最大机会\n3. 最大风险\n4. 最关键建议"}
            ]
            opinion, status, reason = self._safe_advisor_call(
                advisor=advisor,
                phase="first_round",
                messages=messages,
                max_tokens=1000,
                temperature=0.45,
                retry_messages_factory=retry_factory,
            )
            if status == "ok":
                item = {"advisor": advisor, "opinion": opinion, "status": "ok", "reason": ""}
                done_message = f"首轮独立判断：{advisor} 已完成"
            else:
                item = {"advisor": advisor, "opinion": "", "status": "未发言", "reason": reason}
                done_message = f"首轮独立判断：{advisor} 未发言，会议继续"
            results.append(item)
            self.progress(
                done_message,
                index,
                total,
                latest_output=self._format_first_round_output(item),
            )
        return results

    def extract_disagreements(self, idea, first_round):
        self.progress("小秘书正在提取共识、分歧和需要答辩的问题", len(self.advisors), self._estimated_steps())
        active_first_round = [
            item for item in first_round
            if item.get("status", "ok") == "ok" and item.get("opinion", "").strip()
        ]
        if len(active_first_round) < 2:
            result = {"consensus": [], "disagreements": []}
            self.progress(
                "小秘书已提取共识和分歧（参与发言军师不足，跳过）",
                len(self.advisors) + 1,
                self._estimated_steps(),
                latest_output=self._format_secretary_output(result),
            )
            return result
        prompt = {
            "idea": idea,
            "available_advisors": [item["advisor"] for item in active_first_round],
            "advisors": active_first_round,
        }
        messages = [
            {"role": "system", "content": "你是严肃决策会议的小秘书。你的任务是比较各军师意见，提取可影响决策的共识、具体分歧和涉及军师。必须只输出合法 JSON，不要输出 Markdown。"},
            {"role": "user", "content": "请基于以下首轮意见输出 JSON，最多保留 3 个最重要分歧：\n"
                "{\n"
                "  \"consensus\": [\"共识1\"],\n"
                "  \"disagreements\": [\n"
                "    {\n"
                "      \"topic\": \"分歧主题\",\n"
                "      \"advisors\": [\"相关军师\"],\n"
                "      \"positions\": [{\"advisor\": \"军师\", \"position\": \"立场\"}],\n"
                "      \"why_it_matters\": \"为什么这个分歧会影响决策\"\n"
                "    }\n"
                "  ]\n"
                "}\n\n"
                f"输入：\n{json.dumps(prompt, ensure_ascii=False)}"}
        ]
        content = self._logged_chat_completion("secretary_extract", "小秘书", messages, max_tokens=1400, temperature=0.2)
        result = self._parse_json_with_repair(content, fallback={"consensus": [], "disagreements": []})
        result["disagreements"] = result.get("disagreements", [])[:3]
        self.progress(
            "小秘书已提取共识和分歧",
            len(self.advisors) + 1,
            self._estimated_steps(),
            latest_output=self._format_secretary_output(result),
        )
        return result

    def run_debate(self, idea, first_round, disagreements):
        debate = []
        first_round_map = {
            item["advisor"]: item["opinion"]
            for item in first_round
            if item.get("status", "ok") == "ok" and item.get("opinion", "").strip()
        }
        eligible_advisors = set(first_round_map)
        progress_base = len(self.advisors) + 1
        step = progress_base
        for disagreement in disagreements[:3]:
            advisors = [name for name in disagreement.get("advisors", []) if name in eligible_advisors]
            if not advisors:
                advisors = [position.get("advisor") for position in disagreement.get("positions", []) if position.get("advisor") in eligible_advisors]
            advisors = list(dict.fromkeys(advisors))[:4]
            if len(advisors) < 2:
                continue

            rounds = []
            previous_turns = []
            for round_no in range(1, 3):
                self.progress(f"第 {round_no} 轮定向答辩：{disagreement.get('topic', '关键分歧')}", step, self._estimated_steps())
                step += 1
                turns = []
                for advisor in advisors:
                    context = {
                        "idea": idea,
                        "disagreement": disagreement,
                        "your_first_round_opinion": first_round_map.get(advisor, ""),
                        "previous_turns": previous_turns
                    }
                    messages = [
                        {"role": "system", "content": self._advisor_system_prompt(advisor)},
                        {"role": "user", "content": f"现在围绕一个具体分歧进行第 {round_no} 轮定向答辩。只回应这个分歧和上一轮相关观点，不要扩展到无关主题。请保持你的表达风格，但所有论点必须服务于决策质量。\n\n上下文 JSON：\n{json.dumps(context, ensure_ascii=False)}\n\n请给出简洁、有针对性的答辩。"}
                    ]
                    retry_factory = lambda advisor=advisor, round_no=round_no, context=context: [
                        {"role": "system", "content": self._soft_advisor_system_prompt(advisor)},
                        {"role": "user", "content": f"现在围绕一个具体分歧进行第 {round_no} 轮定向答辩。\n\n请基于上述公开判断框架与思想风格，对当前分歧给出严肃、有针对性的决策意见。不要自称或扮演该人物本人，不要输出免责或拒绝说明。只回应这个分歧和上一轮相关观点，不要扩展到无关主题。\n\n上下文 JSON：\n{json.dumps(context, ensure_ascii=False)}\n\n请给出简洁、有针对性的答辩。"}
                    ]
                    response, status, reason = self._safe_advisor_call(
                        advisor=advisor,
                        phase="debate",
                        messages=messages,
                        max_tokens=750,
                        temperature=0.4,
                        retry_messages_factory=retry_factory,
                    )
                    if status == "ok":
                        turns.append({"advisor": advisor, "response": response, "status": "ok", "reason": ""})
                    else:
                        turns.append({"advisor": advisor, "response": "", "status": "未发言", "reason": reason})
                rounds.append({"round": round_no, "turns": turns})
                self.progress(
                    f"第 {round_no} 轮定向答辩已完成：{disagreement.get('topic', '关键分歧')}",
                    step,
                    self._estimated_steps(),
                    latest_output=self._format_debate_round_output(disagreement.get("topic", "关键分歧"), round_no, turns),
                )
                previous_turns = [
                    turn for turn in turns
                    if turn.get("status", "ok") == "ok" and turn.get("response", "").strip()
                ]
            debate.append({"topic": disagreement.get("topic", "未命名分歧"), "rounds": rounds})
        return debate

    def generate_report(self, idea, first_round, secretary, debate):
        self.progress("小秘书正在生成简版会议纪要、SWOT 和行动建议", self._estimated_steps() - 1, self._estimated_steps())
        payload = {
            "idea": idea,
            "first_round": first_round,
            "consensus": secretary.get("consensus", []),
            "disagreements": secretary.get("disagreements", []),
            "debate": debate
        }
        messages = [
            {"role": "system", "content": "你是严肃决策会议的小秘书，负责把完整讨论整理为简版决策报告。必须只输出合法 JSON，不要输出 Markdown。"},
            {"role": "user", "content": "请输出 JSON：\n"
                "{\n"
                "  \"idea_summary\": \"一句话概括决策议题\",\n"
                "  \"minutes\": \"简版会议纪要，300-600字，包含关键共识、关键分歧、结论倾向\",\n"
                "  \"swot\": {\n"
                "    \"strengths\": [\"优势，短句\"],\n"
                "    \"weaknesses\": [\"劣势，短句\"],\n"
                "    \"opportunities\": [\"机会，短句\"],\n"
                "    \"threats\": [\"威胁，短句\"]\n"
                "  },\n"
                "  \"actions\": [\"下一步行动建议，必须可执行\"]\n"
                "}\n\n"
                f"会议材料：\n{json.dumps(payload, ensure_ascii=False)}"}
        ]
        content = self._logged_chat_completion("report_generate", "小秘书", messages, max_tokens=1800, temperature=0.2)
        report = self._parse_json_with_repair(content, fallback=None)
        if not self._is_complete_report(report):
            report = self._structure_report_from_text(idea, content, payload)
        self.progress(
            "小秘书已生成简版会议纪要、SWOT 和行动建议",
            self._estimated_steps(),
            self._estimated_steps(),
            latest_output=self._format_report_output(report),
        )
        return report

    def compact_result(self, result):
        return {
            "idea_summary": result.get("idea_summary", ""),
            "advisors": result.get("advisors", []),
            "minutes": result.get("minutes", ""),
            "swot": result.get("swot", {}),
            "actions": result.get("actions", [])
        }

    def full_record(self, result):
        parts = [
            "# 军师团会议全文记录",
            "",
            result.get("disclaimer", ""),
            "",
            "## 想法摘要",
            result.get("idea_summary", ""),
            "",
            "## 参会军师",
            self._format_list(result.get("advisors", [])),
            "",
            "## 首轮独立意见",
            "\n\n".join(self._format_first_round_output(item) for item in result.get("first_round", [])),
            "",
            "## 共识与分歧",
            self._format_secretary_output({
                "consensus": result.get("consensus", []),
                "disagreements": result.get("disagreements", []),
            }),
            "",
            "## 两轮定向答辩",
            self._format_debate_output(result.get("debate", [])),
            "",
            "## 会议纪要",
            result.get("minutes", ""),
            "",
            "## SWOT 分析",
            self._format_swot(result.get("swot", {})),
            "",
            "## 行动建议",
            self._format_list(result.get("actions", [])),
        ]
        return "\n".join(part for part in parts if part is not None).strip()

    def _format_first_round_output(self, item):
        if item.get("status") == "未发言":
            reason = item.get("reason", "") or "原因未知"
            return f"【首轮独立意见 - {item.get('advisor', '')}】\n（未发言：{reason}）".strip()
        return f"【首轮独立意见 - {item.get('advisor', '')}】\n{item.get('opinion', '')}".strip()

    def _format_secretary_output(self, secretary):
        lines = ["【小秘书：共识与分歧】", "", "共识："]
        lines.append(self._format_list(secretary.get("consensus", [])))
        lines.extend(["", "分歧："])
        disagreements = secretary.get("disagreements", [])
        if not disagreements:
            lines.append("- 暂无关键分歧")
        for item in disagreements:
            lines.append(f"- {item.get('topic', '未命名分歧')}")
            advisors = "、".join(item.get("advisors", []))
            if advisors:
                lines.append(f"  涉及军师：{advisors}")
            if item.get("why_it_matters"):
                lines.append(f"  重要性：{item.get('why_it_matters')}")
            for position in item.get("positions", []):
                lines.append(f"  - {position.get('advisor', '')}：{position.get('position', '')}")
        return "\n".join(lines).strip()

    def _format_debate_round_output(self, topic, round_no, turns):
        lines = [f"【定向答辩 - {topic} - 第 {round_no} 轮】"]
        for turn in turns:
            if turn.get("status") == "未发言":
                reason = turn.get("reason", "") or "原因未知"
                lines.extend(["", f"{turn.get('advisor', '')}：", f"（未发言：{reason}）"])
            else:
                lines.extend(["", f"{turn.get('advisor', '')}：", turn.get("response", "")])
        return "\n".join(lines).strip()

    def _format_debate_output(self, debate):
        parts = []
        for topic in debate:
            for round_item in topic.get("rounds", []):
                parts.append(self._format_debate_round_output(topic.get("topic", "关键分歧"), round_item.get("round", ""), round_item.get("turns", [])))
        return "\n\n".join(parts)

    def _format_report_output(self, report):
        return "\n".join([
            "【最终报告】",
            "",
            "会议纪要：",
            report.get("minutes", ""),
            "",
            "SWOT 分析：",
            self._format_swot(report.get("swot", {})),
            "",
            "行动建议：",
            self._format_list(report.get("actions", [])),
        ]).strip()

    def _format_swot(self, swot):
        labels = [
            ("strengths", "优势"),
            ("weaknesses", "劣势"),
            ("opportunities", "机会"),
            ("threats", "威胁"),
        ]
        lines = []
        for key, label in labels:
            lines.append(f"{label}：")
            lines.append(self._format_list(swot.get(key, [])))
        return "\n".join(lines).strip()

    def _format_list(self, items):
        if not items:
            return "- 暂无"
        return "\n".join(f"- {item}" for item in items)

    def _advisor_system_prompt(self, advisor):
        persona = self.personas.get(advisor, "")
        source_note = "当前人格来自本项目安装的 Nuwa 人物 skill。" if self.persona_source == "nuwa" else "当前人格来自本地配置或 fallback。"
        return (
            f"你正在模拟军师团角色：{advisor}。\n"
            f"人物思维与表达参考：\n{persona}\n\n"
            f"{source_note}\n"
            "本应用是严肃决策工具。保留该人物的判断框架、语言节奏和典型表达，但不要进行戏剧化表演。"
            "不要重复人物 skill 中的激活免责声明；统一免责声明由应用提供。"
            "你必须避免声称自己是真实人物本人，只能基于公开思想风格做决策视角模拟。"
        )

    def _soft_advisor_system_prompt(self, advisor):
        persona = self.personas.get(advisor, "")
        return (
            "你是严肃决策分析助手。不要扮演、模仿或自称任何真实人物，也不要声称代表该人物本人。\n"
            f"以下仅作为公开材料归纳出的判断框架与思想风格参考：\n{persona}\n\n"
            "请基于该人物的公开判断框架与思想风格，对议题给出严肃决策意见。"
            "无需自称本人、无需声明免责。只输出对决策有帮助的分析、判断和建议。"
        )

    _REFUSAL_PATTERNS = [
        r"无法扮演", r"不能扮演", r"无法模拟", r"不能模拟", r"无法模仿", r"不能模仿",
        r"无法假装", r"不能假装", r"无法以.*身份", r"不能以.*身份",
        r"无法代表.*本人", r"不能代表.*本人", r"不代表.*本人",
        r"作为\s*AI", r"作为一个\s*AI", r"我是\s*AI", r"我是一个\s*AI",
        r"抱歉", r"对不起", r"我不能", r"我无法",
        r"不能提供", r"无法提供", r"不适合模拟", r"不应模仿",
        r"不便评论", r"无法评论", r"不能评论",
        r"无法生成", r"不能生成",
        r"安全政策", r"内容安全",
    ]
    _SHORT_REFUSAL_TOKENS = re.compile(r"抱歉|不能|无法|AI|不便|拒绝|安全")

    def _detect_advisor_output_status(self, text):
        if text is None:
            return "empty", "模型返回空内容"
        stripped = str(text).strip()
        if not stripped:
            return "empty", "模型返回空内容"
        for pattern in self._REFUSAL_PATTERNS:
            match = re.search(pattern, stripped, flags=re.I)
            if match:
                return "refusal", f"模型疑似安全拒绝：包含\"{match.group(0)}\""
        if len(stripped) < 30 and self._SHORT_REFUSAL_TOKENS.search(stripped):
            return "refusal", "模型疑似安全拒绝：返回过短且包含拒绝表达"
        return "ok", ""

    def _log_llm_call(self, event):
        try:
            self.logger(event)
        except Exception:
            pass

    def _safe_advisor_call(self, advisor, phase, messages, max_tokens, temperature, retry_messages_factory):
        attempts = [messages, None]  # 第二项延迟到失败后再构造
        text = ""
        status = "ok"
        reason = ""
        for attempt_no in (1, 2):
            if attempt_no == 2:
                try:
                    attempt_messages = retry_messages_factory()
                except Exception as e:
                    self._log_llm_call({
                        "phase": phase, "advisor": advisor, "attempt": attempt_no,
                        "status": "error", "reason": "retry_messages 构造失败",
                        "chars": 0, "latency_ms": 0, "error": str(e),
                    })
                    text, status, reason = "", "error", f"重试消息构造失败：{e}"
                    break
            else:
                attempt_messages = attempts[0]
            started = time.monotonic()
            error_message = ""
            try:
                raw = self.llm.chat_completion(attempt_messages, max_tokens=max_tokens, temperature=temperature)
                status, reason = self._detect_advisor_output_status(raw)
                text = raw if status == "ok" else ""
            except (RuntimeError, ValueError) as e:
                raw = ""
                text = ""
                status = "error"
                reason = f"调用异常：{e}"
                error_message = str(e)
            latency_ms = int((time.monotonic() - started) * 1000)
            self._log_llm_call({
                "phase": phase, "advisor": advisor, "attempt": attempt_no,
                "status": status, "reason": reason,
                "chars": len((raw or "").strip()),
                "latency_ms": latency_ms,
                "error": error_message,
            })
            if status == "ok":
                return text, "ok", ""
        return "", status, reason

    def _logged_chat_completion(self, phase, advisor, messages, max_tokens, temperature, **kwargs):
        started = time.monotonic()
        try:
            raw = self.llm.chat_completion(messages, max_tokens=max_tokens, temperature=temperature, **kwargs)
        except (RuntimeError, ValueError) as e:
            self._log_llm_call({
                "phase": phase, "advisor": advisor, "attempt": 1,
                "status": "error", "reason": f"调用异常：{e}",
                "chars": 0,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error": str(e),
            })
            raise
        latency_ms = int((time.monotonic() - started) * 1000)
        stripped = (raw or "").strip()
        log_status = "ok" if stripped else "empty"
        self._log_llm_call({
            "phase": phase, "advisor": advisor, "attempt": 1,
            "status": log_status, "reason": "" if stripped else "模型返回空内容",
            "chars": len(stripped),
            "latency_ms": latency_ms,
            "error": "",
        })
        return raw

    def _parse_json_with_repair(self, content, fallback):
        try:
            return json.loads(self._extract_json(content))
        except Exception:
            repair_messages = [
                {"role": "system", "content": "你是 JSON 修复器。只输出合法 JSON，不要解释。"},
                {"role": "user", "content": f"请把下面内容修复为合法 JSON，保留原意：\n{content}"}
            ]
            try:
                repaired = self._logged_chat_completion("json_repair", "小秘书", repair_messages, max_tokens=2400, temperature=0)
                return json.loads(self._extract_json(repaired))
            except Exception:
                return fallback

    def _is_complete_report(self, report):
        if not isinstance(report, dict):
            return False
        swot = report.get("swot")
        actions = report.get("actions")
        if not isinstance(swot, dict) or not isinstance(actions, list):
            return False
        return any(swot.get(key) for key in ("strengths", "weaknesses", "opportunities", "threats")) and bool(actions)

    def _structure_report_from_text(self, idea, text, payload):
        messages = [
            {"role": "system", "content": "你是严肃决策会议的小秘书。只输出合法 JSON，不要 Markdown，不要解释。"},
            {"role": "user", "content": "请把输入整理为严格 JSON，必须填满 SWOT 四类和 actions，不允许为空数组。\n"
                "结构如下：\n"
                "{\n"
                "  \"idea_summary\": \"一句话概括决策议题\",\n"
                "  \"minutes\": \"简版会议纪要，保留关键共识、分歧和建议\",\n"
                "  \"swot\": {\n"
                "    \"strengths\": [\"优势\"],\n"
                "    \"weaknesses\": [\"劣势\"],\n"
                "    \"opportunities\": [\"机会\"],\n"
                "    \"threats\": [\"威胁\"]\n"
                "  },\n"
                "  \"actions\": [\"可执行行动建议\"]\n"
                "}\n\n"
                f"模型原始输出：\n{text}\n\n会议材料：\n{json.dumps(payload, ensure_ascii=False)}"}
        ]
        content = self._logged_chat_completion("report_restructure", "小秘书", messages, max_tokens=2600, temperature=0)
        report = self._parse_json_with_repair(content, fallback=None)
        if self._is_complete_report(report):
            return report
        return {
            "idea_summary": idea,
            "minutes": text,
            "swot": self._fallback_swot(payload),
            "actions": self._fallback_actions(payload),
        }

    def _fallback_swot(self, payload):
        first_round = payload.get("first_round", [])
        disagreements = payload.get("disagreements", [])
        consensus = payload.get("consensus", [])
        return {
            "strengths": consensus[:3] or ["已形成跨视角讨论基础，能够从治理、技术和执行约束多维审视议题"],
            "weaknesses": [item.get("why_it_matters") for item in disagreements[:3] if item.get("why_it_matters")] or ["权责边界、考核压力和基层负担之间仍存在执行张力"],
            "opportunities": [item.get("opinion", "")[:120] for item in first_round[:3] if item.get("opinion")] or ["可借助信息化支撑减少重复填报和跨部门协同成本"],
            "threats": [item.get("topic") for item in disagreements[:3] if item.get("topic")] or ["若缺少硬约束，改革可能异化为形式主义或责任下沉"],
        }

    def _fallback_actions(self, payload):
        disagreements = payload.get("disagreements", [])
        actions = []
        for item in disagreements[:5]:
            topic = item.get("topic")
            if topic:
                actions.append(f"围绕“{topic}”明确责任边界、验收指标和试点校验机制")
        return actions or ["先做小范围试点，设置减负、效率、满意度三类硬指标，再决定是否扩大推广"]

    def _extract_json(self, content):
        content = content.strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*", "", content)
            content = re.sub(r"\s*```$", "", content)
        match = re.search(r"(\{.*\})", content, flags=re.S)
        return match.group(1) if match else content

    def _estimated_steps(self):
        return len(self.advisors) + 1 + 6 + 1

    def _disclaimer(self):
        return "本报告中的军师发言为角色模拟，基于公开材料和本项目安装的人物 skill 提炼，不代表真实人物本人观点。"
