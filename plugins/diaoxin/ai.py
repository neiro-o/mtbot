import base64
from io import BytesIO
import json
import os
import re

import httpx
from PIL import Image, ImageOps


MAX_VISION_IMAGE_WIDTH = 540
SYSTEM_PROMPT = "提取图片中用户首次评价的日期与内容，以最上面一条为准。严格输出一个字段为date和content的JSON。如找不到，输出空JSON。严禁编造或输出任何其他内容。"


def _image_data_url(image_url: str) -> str:
    response = httpx.get(image_url, timeout=30, follow_redirects=True)
    response.raise_for_status()
    with Image.open(BytesIO(response.content)) as image:
        image = ImageOps.exif_transpose(image)
        if image.width > MAX_VISION_IMAGE_WIDTH:
            ratio = MAX_VISION_IMAGE_WIDTH / image.width
            image = image.resize((MAX_VISION_IMAGE_WIDTH, max(1, round(image.height * ratio))), Image.Resampling.LANCZOS)
        image = image.convert("RGB")
        output = BytesIO()
        image.save(output, "JPEG", quality=85, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def extract_img(image_url: str) -> dict[str, str] | None:
    api_key = os.getenv("OPENROUTER_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY 未配置")
    response = httpx.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": os.getenv("VISION_MODEL", "google/gemini-flash-1.5"),
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": [{"type": "image_url", "image_url": {"url": _image_data_url(image_url)}}]},
            ],
        },
        timeout=60,
    )
    response.raise_for_status()
    raw = response.json()["choices"][0]["message"]["content"]
    match = re.search(r"\{.*?\}", re.sub(r"```(?:json)?", "", raw), re.DOTALL)
    if not match:
        raise ValueError("视觉模型未返回 JSON")
    result = json.loads(match.group())
    return result or None

