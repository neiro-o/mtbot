"""diaoxinxin.com 鉴权、搜题与上传接口。"""

import logging
import os
import time
from typing import Optional

import httpx


logger = logging.getLogger(__name__)
BASE_URL = "https://diaoxinxin.com/api"
MAX_RETRIES = 3
SEARCH_LIMIT = 5
_token: Optional[str] = None


def _login() -> str:
    global _token
    username = os.getenv("DIAOXINXIN_USERNAME", "")
    password = os.getenv("DIAOXINXIN_PASSWORD", "")
    if not username or not password:
        raise RuntimeError("DIAOXINXIN_USERNAME / DIAOXINXIN_PASSWORD 未配置")
    response = httpx.post(
        f"{BASE_URL}/login", json={"username": username, "password": password}, timeout=10
    )
    response.raise_for_status()
    _token = response.json()["data"]["token"]
    return _token


def _request(method: str, path: str, **kwargs) -> dict:
    global _token
    timeout = kwargs.pop("timeout", 10)
    if _token is None:
        _login()
    for attempt in range(MAX_RETRIES):
        headers = {"Authorization": f"Bearer {_token}"}
        response = httpx.request(
            method,
            f"{BASE_URL}{path}",
            headers=headers,
            timeout=timeout,
            **kwargs,
        )
        if response.status_code in (401, 403) and attempt + 1 < MAX_RETRIES:
            _login()
            continue
        response.raise_for_status()
        return response.json()
    raise RuntimeError("diaoxinxin: 超出最大重试次数")


def search_answers(keyword: str) -> list[dict]:
    return _request("GET", "/problem/search", params={"keyword": keyword, "limit": SEARCH_LIMIT})["data"]["results"]


def search_answers_from_image(keyword: str, date: str | None = None) -> list[dict]:
    params: dict = {"keyword": keyword}
    if date:
        params["date"] = date
    return _request("GET", "/bot/search", params=params)["data"]["results"]


def upload_problem(user_id: str, task_id: str) -> dict:
    body = _request("POST", "/problem/upload", json={"userId": user_id, "taskId": task_id})
    return {"code": body["code"], "message": body["message"]}


def _data(body: dict) -> dict:
    if body.get("code") != 0:
        raise RuntimeError(str(body.get("message") or "diaoxinxin 接口请求失败"))
    data = body.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("diaoxinxin 接口返回的数据格式错误")
    return data


def search_users(keyword: str, limit: int = 10) -> list[dict]:
    data = _data(
        _request(
            "GET",
            "/user_detail/search_users",
            params={"keyword": keyword, "limit": limit},
        )
    )
    users = data.get("users", [])
    return users if isinstance(users, list) else []


def get_user_info(user_id: str) -> dict:
    return _data(
        _request("GET", "/user_detail/user_info", params={"userId": user_id})
    )


def get_ai_summary(user_id: str) -> dict:
    return _data(
        _request("GET", "/user_detail/ai_summary", params={"userId": user_id})
    )


def generate_ai_summary(user_id: str) -> dict:
    return _data(
        _request(
            "POST",
            "/user_detail/ai_summary",
            params={"userId": user_id},
            timeout=120,
        )
    )


def wait_for_ai_summary(
    user_id: str,
    *,
    timeout: float = 150,
    poll_interval: float = 3,
) -> dict:
    """等待另一请求正在生成的总结，直到后端缓存可用。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        summary = get_ai_summary(user_id)
        if summary.get("status") == "ready" and not summary.get("stale", False):
            return summary
        time.sleep(poll_interval)
    raise TimeoutError("AI 总结生成超时，请稍后重新输入 /user 查询")
