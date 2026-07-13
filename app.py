#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import html
import json
import os
import re
import socket
import subprocess
import threading
import time
import uuid
import webbrowser
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

from flask import Flask, jsonify, render_template, request

import config
import storage
from council import CouncilRunner
from llm_client import LLMClient
from personas import list_persona_candidates

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

meeting_jobs = {}
meeting_jobs_lock = threading.Lock()
advisor_generation_jobs = {}
advisor_generation_jobs_lock = threading.Lock()


class MeetingCancelled(Exception):
    pass


class RecordHtmlSanitizer(HTMLParser):
    allowed_tags = {"article", "section", "div", "span", "h2", "h3", "h4", "p", "ul", "ol", "li", "strong", "em", "blockquote", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.allowed_tags:
            class_value = ""
            for name, value in attrs:
                if name == "class" and value in {"paper-title", "paper-abstract", "paper-keywords", "paper-section"}:
                    class_value = f' class="{html.escape(value)}"'
            self.parts.append(f"<{tag}{class_value}>")

    def handle_endtag(self, tag):
        if tag in self.allowed_tags:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        self.parts.append(html.escape(data))

    def get_html(self):
        return "".join(self.parts).strip()


def sanitize_record_html(value):
    parser = RecordHtmlSanitizer()
    parser.feed(value or "")
    parser.close()
    cleaned = parser.get_html()
    return cleaned or f"<p>{html.escape(value or '')}</p>"


def format_record_with_llm(full_record, cfg, logger=None):
    full_record = remove_empty_swot_actions_from_record(full_record)
    prompt = """
你是学术论文排版编辑。请把用户提供的原始会议记录整理成适合网页阅读的论文式 HTML 片段。
要求：
1. 按论文格式组织内容：题名、摘要、关键词、正文、结论或建议。
2. 必须生成论文式章节编号：h2 使用“1 标题”，h3 使用“1.1 标题”，h4 使用“1.1.1 标题”。编号要体现层级关系，不要使用 Markdown 的 # 符号。
3. 首段可输出 <div class="paper-title">题名</div>、<div class="paper-abstract"><strong>摘要：</strong>...</div>、<div class="paper-keywords"><strong>关键词：</strong>...</div>；后续段落只输出正文分节。
4. 保留原始事实和发言含义，不新增结论，不改写成立场无关的摘要。
5. 可使用 article、section、div、span、h2、h3、h4、p、ul、ol、li、strong、em、blockquote、hr。
6. 只输出 HTML 片段，不要 Markdown，不要代码块，不要完整 html/body。
""".strip()
    client = LLMClient(cfg["api"])
    chunks = split_record_chunks(full_record)
    formatted_chunks = []
    for index, chunk in enumerate(chunks, start=1):
        started = time.monotonic()
        error_message = ""
        try:
            result = client.chat_completion([
                {"role": "system", "content": prompt},
                {"role": "user", "content": f"这是第 {index}/{len(chunks)} 段会议记录，请只排版本段。章节编号从本段内容语义自然续排；若无法判断全局序号，也必须使用论文式层级编号，不要出现无编号标题：\n\n{chunk}"},
            ], max_tokens=3000, temperature=0.2, timeout=300)
        except Exception as e:
            error_message = str(e)
            result = ""
            if logger:
                try:
                    logger({
                        "phase": "format_record", "advisor": "排版", "attempt": index,
                        "status": "error", "reason": "排版调用异常",
                        "chars": 0,
                        "latency_ms": int((time.monotonic() - started) * 1000),
                        "error": error_message,
                    })
                except Exception:
                    pass
            raise
        if logger:
            stripped = (result or "").strip()
            try:
                logger({
                    "phase": "format_record", "advisor": "排版", "attempt": index,
                    "status": "ok" if stripped else "empty",
                    "reason": "" if stripped else "排版返回空内容",
                    "chars": len(stripped),
                    "latency_ms": int((time.monotonic() - started) * 1000),
                    "error": "",
                })
            except Exception:
                pass
        formatted_chunks.append(sanitize_record_html(re.sub(r"^```(?:html)?|```$", "", result.strip())))
    return remove_empty_swot_actions_from_html("\n".join(formatted_chunks))


def remove_empty_swot_actions_from_html(value):
    text = value or ""
    text = re.sub(
        r"<h[2-4]>\s*(?:\d+(?:\.\d+)*\s*)?SWOT\s*分析\s*</h[2-4]>\s*<ul>\s*<li>\s*优势：\s*暂无\s*</li>\s*<li>\s*劣势：\s*暂无\s*</li>\s*<li>\s*机会：\s*暂无\s*</li>\s*<li>\s*威胁：\s*暂无\s*</li>\s*</ul>",
        "",
        text,
        flags=re.S,
    )
    text = re.sub(
        r"<h[2-4]>\s*(?:\d+(?:\.\d+)*\s*)?行动建议\s*</h[2-4]>\s*<ul>\s*<li>\s*暂无\s*</li>\s*</ul>",
        "",
        text,
        flags=re.S,
    )
    return text.strip()


def remove_empty_swot_actions_from_record(text):
    value = text or ""
    value = re.sub(
        r"\n+##\s*SWOT\s*分析\s*\n\s*优势：\s*\n\s*-\s*暂无\s*\n\s*劣势：\s*\n\s*-\s*暂无\s*\n\s*机会：\s*\n\s*-\s*暂无\s*\n\s*威胁：\s*\n\s*-\s*暂无\s*(?=\n+##\s*行动建议|\Z)",
        "",
        value,
        flags=re.S,
    )
    value = re.sub(r"\n+##\s*行动建议\s*\n\s*-\s*暂无\s*\Z", "", value, flags=re.S)
    return value.strip()


def split_record_chunks(text, max_chars=9000):
    sections = re.split(r"(?=\n## )", text or "")
    chunks = []
    current = ""
    for section in sections:
        if current and len(current) + len(section) > max_chars:
            chunks.append(current.strip())
            current = section
        else:
            current += section
    if current.strip():
        chunks.append(current.strip())
    return chunks or [text or ""]


def is_port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def launch_browser(port):
    time.sleep(1.2)
    webbrowser.open(f"http://127.0.0.1:{port}")


def update_job(job_id, **fields):
    with meeting_jobs_lock:
        meeting_jobs[job_id].update(fields)


def build_meeting_llm_logger(meeting_id):
    log_dir = Path.home() / ".strategist-council" / "logs"
    log_path = log_dir / f"{meeting_id}.log"

    def log(event):
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            record = {
                "ts": datetime.now().isoformat(timespec="milliseconds"),
                "phase": event.get("phase", ""),
                "advisor": event.get("advisor", ""),
                "attempt": event.get("attempt", 1),
                "status": event.get("status", ""),
                "reason": event.get("reason", ""),
                "chars": event.get("chars", 0),
                "latency_ms": event.get("latency_ms", 0),
                "error": event.get("error", ""),
            }
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass

    return log


def update_advisor_generation_job(job_id, **fields):
    with advisor_generation_jobs_lock:
        advisor_generation_jobs[job_id].update(fields)


def run_advisor_generation_job(job_id, person_name):
    try:
        update_advisor_generation_job(job_id, status="running", message="正在调用女娲蒸馏军师 skill")
        prompt = (
            f"/huashu-nuwa 蒸馏{person_name}，生成一个 {person_name} 视角的人物 skill。"
            "默认全面画像，作为军师团决策顾问使用；无本地语料时使用公开资料。"
            "请把生成的 skill 保存到 /home/sun/.openclaw/workspace/skills/ 下，并确保目录名以 -perspective 结尾。"
        )
        result = subprocess.run(
            ["openclaw", "agent", "--local", "--message", prompt, "--timeout", "1800"],
            cwd="/home/sun/.openclaw/workspace",
            text=True,
            capture_output=True,
            timeout=1900,
        )
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            update_advisor_generation_job(job_id, status="failed", message="女娲蒸馏失败", output=output[-4000:])
            return
        update_advisor_generation_job(job_id, status="completed", message="军师 skill 已生成，可在候选人中勾选", output=output[-4000:])
    except Exception as e:
        update_advisor_generation_job(job_id, status="failed", message="女娲蒸馏失败", output=str(e))


def is_job_cancelled(job_id):
    with meeting_jobs_lock:
        return bool(meeting_jobs.get(job_id, {}).get("cancel_requested"))


def run_meeting_job(job_id, idea, cfg):
    def check_cancelled():
        if is_job_cancelled(job_id):
            raise MeetingCancelled()

    def progress(message, current=None, total=None, latest_output=None):
        check_cancelled()
        fields = {"message": message, "current": current, "total": total}
        if latest_output is not None:
            fields["latest_output"] = latest_output
        update_job(job_id, **fields)

    try:
        check_cancelled()
        llm_logger = build_meeting_llm_logger(job_id)
        client = LLMClient(cfg["api"])
        runner = CouncilRunner(client, cfg, progress=progress, logger=llm_logger)
        result = runner.run(idea)
        check_cancelled()
        full_record = runner.full_record(result)
        progress("会议记录生成完成，正在进行 AI 视觉排版", latest_output=full_record[-4000:])
        try:
            formatted_record = format_record_with_llm(full_record, cfg, logger=llm_logger)
        except Exception as e:
            formatted_record = ""
            progress(f"AI 排版失败，已保留原始会议记录：{e}", latest_output=full_record[-4000:])
        check_cancelled()
        storage.save_report(job_id, idea, runner.compact_result(result), save_minutes=False, reports_dir=cfg.get("output", {}).get("reports_dir", ""))
        update_job(
            job_id,
            status="completed",
            message="会议完成，会议记录已完成 AI 排版，可选择保存简报纪要或全文记录",
            result=result,
            full_record=full_record,
            formatted_record=formatted_record,
        )
    except MeetingCancelled:
        update_job(job_id, status="cancelled", message="会议已停止", error=None)
    except Exception as e:
        update_job(job_id, status="failed", message="会议失败", error=str(e))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config", methods=["GET"])
def api_get_config():
    return jsonify(config.masked_config(config.load_config()))


@app.route("/api/config", methods=["PUT"])
def api_save_config():
    current = config.load_config()
    incoming = request.get_json(force=True)
    if incoming.get("api", {}).get("api_key") and "***" in incoming["api"]["api_key"]:
        incoming["api"]["api_key"] = current.get("api", {}).get("api_key", "")
    selected = incoming.get("advisors", {}).get("selected", [])
    if not 2 <= len(selected) <= 8:
        return jsonify({"success": False, "error": "请勾选 2-8 位军师"}), 400
    config.save_config(incoming)
    return jsonify({"success": True})


@app.route("/api/advisors", methods=["GET"])
def api_get_advisors():
    cfg = config.load_config()
    selected = set(cfg.get("advisors", {}).get("selected", []))
    candidates = list_persona_candidates()
    return jsonify({
        "success": True,
        "selected": list(selected),
        "candidates": [{**candidate, "selected": candidate["id"] in selected} for candidate in candidates]
    })


@app.route("/api/advisors/generate", methods=["POST"])
def api_generate_advisor():
    payload = request.get_json(force=True)
    person_name = (payload.get("person_name") or "").strip()
    if not person_name:
        return jsonify({"success": False, "error": "请输入军师人名"}), 400
    job_id = str(uuid.uuid4())
    with advisor_generation_jobs_lock:
        advisor_generation_jobs[job_id] = {
            "id": job_id,
            "person_name": person_name,
            "status": "queued",
            "message": "已提交女娲蒸馏任务",
            "output": "",
        }
    threading.Thread(target=run_advisor_generation_job, args=(job_id, person_name), daemon=True).start()
    return jsonify({"success": True, "job_id": job_id})


@app.route("/api/advisors/generate/<job_id>", methods=["GET"])
def api_get_advisor_generation(job_id):
    with advisor_generation_jobs_lock:
        job = advisor_generation_jobs.get(job_id)
        if not job:
            return jsonify({"success": False, "error": "生成任务不存在或已过期"}), 404
        return jsonify({"success": True, **job})


@app.route("/api/browse-paths", methods=["GET"])
def api_browse_paths():
    raw_path = request.args.get("path") or str(Path.home())
    mode = request.args.get("mode") or "file"
    path = Path(os.path.expanduser(raw_path)).resolve()
    if path.is_file():
        path = path.parent
    if not path.exists() or not path.is_dir():
        return jsonify({"success": False, "error": "目录不存在"}), 400

    entries = []
    if path.parent != path:
        entries.append({"name": "..", "path": str(path.parent), "type": "directory"})
    for child in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())):
        if child.name.startswith("."):
            continue
        if child.is_dir():
            entries.append({"name": child.name, "path": str(child), "type": "directory"})
        elif mode == "file" and child.suffix.lower() in {".json", ".md", ".txt", ".skill"}:
            entries.append({"name": child.name, "path": str(child), "type": "file"})
    return jsonify({"success": True, "path": str(path), "entries": entries})


@app.route("/api/test-llm", methods=["POST"])
def api_test_llm():
    cfg = config.load_config()
    if not config.is_api_configured(cfg):
        return jsonify({"success": False, "error": "API配置不完整"}), 400
    try:
        client = LLMClient(cfg["api"])
        return jsonify({"success": client.test_connection()})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/meetings", methods=["POST"])
def api_create_meeting():
    payload = request.get_json(force=True)
    idea = (payload.get("idea") or "").strip()
    if not idea:
        return jsonify({"success": False, "error": "请输入要讨论的想法"}), 400

    cfg = config.load_config()
    if not config.is_api_configured(cfg):
        return jsonify({"success": False, "error": "API配置不完整，请先填写 API Key、Base URL 和模型名称"}), 400

    selected = cfg.get("advisors", {}).get("selected", [])
    if not 2 <= len(selected) <= 8:
        return jsonify({"success": False, "error": "请在设置中勾选 2-8 位军师"}), 400

    job_id = str(uuid.uuid4())
    with meeting_jobs_lock:
        meeting_jobs[job_id] = {
            "id": job_id,
            "idea": idea,
            "status": "running",
            "message": "会议排队启动中",
            "current": 0,
            "total": None,
            "latest_output": "",
            "result": None,
            "full_record": "",
            "formatted_record": "",
            "error": None,
            "cancel_requested": False,
        }
    threading.Thread(target=run_meeting_job, args=(job_id, idea, cfg), daemon=True).start()
    return jsonify({"success": True, "job_id": job_id})


@app.route("/api/meetings/<job_id>", methods=["GET"])
def api_get_meeting(job_id):
    with meeting_jobs_lock:
        job = meeting_jobs.get(job_id)
        if not job:
            return jsonify({"success": False, "error": "会议任务不存在或已过期"}), 404
        public_job = {key: value for key, value in job.items() if key != "full_record"}
        return jsonify({"success": True, **public_job})


@app.route("/api/meetings/<job_id>/cancel", methods=["POST"])
def api_cancel_meeting(job_id):
    with meeting_jobs_lock:
        job = meeting_jobs.get(job_id)
        if not job:
            return jsonify({"success": False, "error": "会议任务不存在或已过期"}), 404
        if job.get("status") != "running":
            return jsonify({"success": False, "error": "当前会议不在进行中"}), 400
        job["cancel_requested"] = True
    return jsonify({"success": True, "message": "已发送停止请求"})


@app.route("/api/meetings/<job_id>/save", methods=["POST"])
def api_save_meeting(job_id):
    payload = request.get_json(force=True)
    with meeting_jobs_lock:
        job = meeting_jobs.get(job_id)
        if not job:
            return jsonify({"success": False, "error": "会议任务不存在或已过期"}), 404
        if job.get("status") != "completed" or not job.get("result"):
            return jsonify({"success": False, "error": "会议尚未完成，无法保存"}), 400
        idea = job["idea"]
        result = job["result"]
        full_record = job.get("full_record", "")
        formatted_record = job.get("formatted_record", "")

    save_minutes = bool(payload.get("save_minutes"))
    save_full_record = bool(payload.get("save_full_record"))
    compact_result = {
        "idea_summary": result.get("idea_summary", ""),
        "advisors": result.get("advisors", []),
        "minutes": result.get("minutes", ""),
        "swot": result.get("swot", {}),
        "actions": result.get("actions", []),
    }
    storage.save_report(
        job_id,
        idea,
        compact_result,
        save_minutes=save_minutes,
        save_full_record=save_full_record,
        full_record=full_record,
        formatted_record=formatted_record,
        reports_dir=config.load_config().get("output", {}).get("reports_dir", ""),
    )
    return jsonify({"success": True, "message": "保存成功"})


@app.route("/api/reports", methods=["GET"])
def api_list_reports():
    return jsonify({"success": True, "reports": storage.list_reports()})



@app.route("/api/reports/<report_id>", methods=["DELETE"])
def api_delete_report(report_id):
    if not storage.delete_report(report_id):
        return jsonify({"success": False, "error": "报告不存在"}), 404
    return jsonify({"success": True})


def main():
    parser = argparse.ArgumentParser(description="军师团网页应用")
    parser.add_argument("--launch", action="store_true", help="启动后打开浏览器")
    parser.add_argument("--port", type=int, default=None, help="覆盖配置中的端口")
    args = parser.parse_args()

    storage.init_db()
    cfg = config.load_config()
    port = args.port or int(cfg.get("ui", {}).get("port", 5300))
    if is_port_in_use(port):
        print(f"端口 {port} 已被占用，请使用 --port 指定其他端口")
        return
    if args.launch and cfg.get("ui", {}).get("auto_open_browser", True):
        threading.Thread(target=launch_browser, args=(port,), daemon=True).start()
    print(f"军师团应用启动：http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
