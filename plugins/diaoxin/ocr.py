from __future__ import annotations

from functools import lru_cache
from typing import Any

import cv2
import httpx
import numpy as np


FIXED_WIDTH = 360


@lru_cache(maxsize=1)
def _get_ocr_engine() -> Any:
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()


def _decode_image(raw: bytes) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("图片解码失败")
    h, w = image.shape[:2]
    if w != FIXED_WIDTH:
        image = cv2.resize(image, (FIXED_WIDTH, int(h * FIXED_WIDTH / w)), interpolation=cv2.INTER_AREA)
    return image


def _fetch_image(image_url: str) -> np.ndarray:
    response = httpx.get(image_url, timeout=30, follow_redirects=True)
    response.raise_for_status()
    return _decode_image(response.content)


def _find_circles(bgr: np.ndarray, color: str) -> list[int]:
    """在图片左侧列检测小实心圆，返回各圆圆心的 y 坐标列表。"""
    h, w = bgr.shape[:2]
    roi = bgr[:, 0:int(w * 0.45)]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    if color == "orange":
        mask = cv2.inRange(hsv, (5, 100, 100), (25, 255, 255))
    else:
        mask = cv2.inRange(hsv, (95, 100, 100), (125, 255, 255))
    mask = cv2.medianBlur(mask, 5)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    centers: list[int] = []
    for c in contours:
        area = cv2.contourArea(c)
        if not (80 <= area <= 2500):
            continue
        peri = cv2.arcLength(c, True)
        if peri == 0:
            continue
        if 4 * np.pi * area / (peri * peri) < 0.65:
            continue
        x, y, cw, ch = cv2.boundingRect(c)
        if not (0.75 < cw / max(ch, 1) < 1.35):
            continue
        centers.append(y + ch // 2)
    return centers


def _has_bottom_display_buttons(bgr: np.ndarray) -> bool:
    """检测底部「适合展示（橙）+ 不适合展示（蓝）」按钮对。"""
    h, w = bgr.shape[:2]
    if h < 60:
        return False
    roi = bgr[int(h * 0.82):, :]
    rw = roi.shape[1]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (5, 120, 120), (25, 255, 255))
    blue = cv2.inRange(hsv, (95, 120, 120), (125, 255, 255))
    return (
        float(orange[:, :rw // 2].mean()) / 255 > 0.12
        and float(blue[:, rw // 2:].mean()) / 255 > 0.12
    )


def _has_top_fengshenbang(bgr: np.ndarray) -> bool:
    """检测顶部黄色「小美封审榜」横幅（先颜色预过滤，再 OCR 确认）。"""
    h, w = bgr.shape[:2]
    if h < 40:
        return False
    roi = bgr[0:int(h * 0.22), :]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(hsv, (15, 40, 150), (40, 255, 255))
    if float(yellow.mean()) / 255 < 0.35:
        return False
    result, _ = _get_ocr_engine()(roi, use_cls=False)
    texts = [str(x[1]) for x in (result or []) if len(x) >= 2]
    return any("小美封审榜" in t for t in texts)


def _detect(image: np.ndarray) -> bool:
    """
    判断已归一化图片是否为小美封审榜评审截图。

    必须满足：
      - 左侧列检测到橙色「用户」圆形头像

    且以下至少一项成立：
      - 蓝色「商户」圆形头像位于用户圆下方（仅截中间内容区时适用）
      - 底部存在橙色「适合展示」+ 蓝色「不适合展示」按钮对
      - 顶部黄色横幅含「小美封审榜」文字
    """
    user_ys = _find_circles(image, "orange")
    if not user_ys:
        return False

    merchant_ys = _find_circles(image, "blue")
    if merchant_ys and min(merchant_ys) > min(user_ys) + 20:
        return True

    if _has_bottom_display_buttons(image):
        return True

    if _has_top_fengshenbang(image):
        return True

    return False


def is_xiaomei_review_image_from_bytes(raw: bytes) -> bool:
    """从原始图片字节判断是否为小美封审榜评审截图（避免重复下载）。"""
    return _detect(_decode_image(raw))


def is_xiaomei_review_image(image_url: str) -> bool:
    """从 URL 下载并判断是否为小美封审榜评审截图。"""
    return _detect(_fetch_image(image_url))
