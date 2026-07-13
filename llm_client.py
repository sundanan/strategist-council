#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json

import requests


class LLMClient:
    def __init__(self, api_config):
        self.api_key = api_config.get("api_key", "")
        self.base_url = api_config.get("base_url", "")
        self.model = api_config.get("model", "")
        self.temperature = float(api_config.get("temperature", 0.4))

    def chat_completion(self, messages, max_tokens=1200, temperature=None, timeout=180):
        if not (self.api_key and self.base_url and self.model):
            raise ValueError("API配置不完整，请填写 API Key、Base URL 和模型名称")

        url = self.base_url.rstrip("/") + "/chat/completions"
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": self.temperature if temperature is None else temperature
        }, ensure_ascii=False)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }
        try:
            response = requests.post(url, headers=headers, data=body.encode("utf-8"), timeout=timeout)
        except requests.RequestException as e:
            raise RuntimeError(f"模型接口请求失败：{e}") from e

        text = response.text.strip()
        if not text:
            raise RuntimeError(f"模型接口返回空响应，请检查 Base URL 是否为 OpenAI-compatible API 根路径。当前请求地址：{url}")
        try:
            result = response.json()
        except ValueError as e:
            preview = text[:300]
            raise RuntimeError(f"模型接口未返回 JSON，请检查 Base URL。当前请求地址：{url}；HTTP {response.status_code}；响应片段：{preview}") from e
        if response.status_code >= 400:
            raise RuntimeError(self._extract_error(result, f"模型接口返回 HTTP {response.status_code}"))
        if "error" in result:
            raise RuntimeError(self._extract_error(result, "API Error"))
        try:
            return result["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as e:
            raise RuntimeError(f"模型接口 JSON 结构不符合 Chat Completions 格式：{json.dumps(result, ensure_ascii=False)[:500]}") from e

    def test_connection(self):
        result = self.chat_completion([{"role": "user", "content": "请回复：连接成功"}], max_tokens=20)
        return bool(result)

    def _extract_error(self, result, default):
        error = result.get("error") if isinstance(result, dict) else None
        if isinstance(error, dict):
            return error.get("message") or error.get("code") or default
        if error:
            return str(error)
        return default
