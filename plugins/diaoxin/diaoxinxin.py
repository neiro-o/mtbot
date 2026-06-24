"""diaoxinxin.com 鉴权、搜题与上传接口。"""

import logging
import os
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
    if _token is None:
        _login()
    for attempt in range(MAX_RETRIES):
        headers = {"Authorization": f"Bearer {_token}"}
        response = httpx.request(method, f"{BASE_URL}{path}", headers=headers, timeout=10, **kwargs)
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

