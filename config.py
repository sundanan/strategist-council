#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
from pathlib import Path

CONFIG_DIR = os.path.expanduser("~/.strategist-council")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_CONFIG = {
    "api": {
        "api_key": "",
        "base_url": "",
        "model": "",
        "temperature": 0.4
    },
    "persona": {
        "persona_path": ""
    },
    "output": {
        "reports_dir": ""
    },
    "advisors": {
        "selected": [
            "steve-jobs-perspective",
            "elon-musk-perspective",
            "munger-perspective",
            "feynman-perspective",
            "ilya-sutskever-perspective",
            "paul-graham-perspective"
        ]
    },
    "ui": {
        "port": 5300,
        "auto_open_browser": True
    }
}


def ensure_config_dir():
    Path(CONFIG_DIR).mkdir(parents=True, exist_ok=True)


def load_config():
    ensure_config_dir()
    config = json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user_config = json.load(f)
            _deep_update(config, user_config)
        except Exception as e:
            print(f"配置加载失败: {e}")
    return config


def save_config(config):
    ensure_config_dir()
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def is_api_configured(config):
    api = config.get("api", {})
    return bool(api.get("api_key") and api.get("base_url") and api.get("model"))


def masked_config(config):
    safe = json.loads(json.dumps(config, ensure_ascii=False))
    key = safe.get("api", {}).get("api_key", "")
    if key:
        safe["api"]["api_key"] = key[:6] + "***" + key[-4:] if len(key) > 10 else "***"
    return safe


def _deep_update(d, u):
    for k, v in u.items():
        if isinstance(v, dict) and k in d and isinstance(d[k], dict):
            _deep_update(d[k], v)
        else:
            d[k] = v
