import base64
import json
import logging
import re
import time
import urllib.error
import urllib.request
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_repo_root, get_settings
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.core.security import CurrentUser, get_current_user, write_audit_log
from app.data.metrics_service import resolve_product
from app.db.session import get_db
from app.harness.llm_client import LLMClient
from app.harness.rules_service import scan_compliance

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/creative", tags=["creative-image-generation"])

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DAILY_COUNTER: dict[str, int] = {}


class GenerateImageRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)
    negative_prompt: str = Field(
        default="blurry, deformed hands, distorted body, watermark, text overlay, low quality",
        max_length=500,
    )
    sku_code: str | None = Field(default=None, max_length=64)
    aspect_ratio: str = Field(default="1:1", max_length=16)


def _translate_prompt_to_english(prompt: str, sku_title: str | None = None) -> str:
    """If user wrote a Chinese prompt, translate it to a crisp English studio photo prompt."""
    if not _CJK_RE.search(prompt):
        return prompt.strip()
    settings = get_settings()
    if not settings.llm_api_key.strip():
        label = sku_title or "shapewear"
        return (
            f"Studio e-commerce product photography of women's apparel ({label}), "
            "clean bright studio lighting, crisp fabric texture, high fashion lookbook, 4k"
        )
    try:
        llm = LLMClient()
        res = llm.chat_completion(
            [
                {
                    "role": "system",
                    "content": (
                        "You are an e-commerce product photography prompt engineer. "
                        "Translate the user's Chinese request into ONE concise English "
                        "image-generation prompt (under 70 words) suitable for photorealistic "
                        "women's fashion studio photography. Avoid medical/weight-loss claims "
                        "or text overlays. Output ONLY the English prompt."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Product: {sku_title or 'women apparel'}\nRequest: {prompt}",
                },
            ],
            temperature=0.3,
        )
        cleaned = res.content.strip().strip('"').strip("'")
        return cleaned if cleaned else prompt
    except Exception as exc:
        logger.warning("Prompt translation fallback: %s", exc)
        label = sku_title or "women high-waist seamless shapewear"
        return (
            f"Studio e-commerce product photography of {label}, "
            "clean soft lighting, realistic fabric drape, editorial lookbook style"
        )


def _call_modelscope_image(
    prompt: str, api_key: str, base_url: str, model: str
) -> tuple[bytes, str]:
    base = base_url.rstrip("/")
    submit_payload = json.dumps({"model": model, "prompt": prompt}).encode("utf-8")
    submit_req = urllib.request.Request(
        f"{base}/images/generations",
        data=submit_payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-ModelScope-Async-Mode": "true",
        },
        method="POST",
    )
    with urllib.request.urlopen(submit_req, timeout=25) as resp:
        submit_data = json.loads(resp.read().decode("utf-8"))

    image_url: str | None = None
    if submit_data.get("images"):
        first = submit_data["images"][0]
        image_url = first.get("url") if isinstance(first, dict) else str(first)
    else:
        task_id = submit_data.get("task_id")
        if not task_id:
            raise RuntimeError(f"ModelScope returned no task_id: {submit_data}")
        for _ in range(30):
            time.sleep(2)
            poll_req = urllib.request.Request(
                f"{base}/tasks/{task_id}",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "X-ModelScope-Task-Type": "image_generation",
                },
            )
            with urllib.request.urlopen(poll_req, timeout=15) as presp:
                pdata = json.loads(presp.read().decode("utf-8"))
            status = pdata.get("task_status")
            if status == "SUCCEED":
                out_imgs = pdata.get("output_images") or []
                if out_imgs:
                    image_url = out_imgs[0]
                    break
                raise RuntimeError("ModelScope task succeeded without output_images")
            if status == "FAILED":
                raise RuntimeError(f"ModelScope generation failed: {pdata}")

    if not image_url:
        raise RuntimeError("ModelScope image generation timed out")

    with urllib.request.urlopen(image_url, timeout=30) as iresp:
        content_type = iresp.headers.get("Content-Type", "image/png").split(";")[0].strip()
        return iresp.read(), content_type


def _call_gemini_image(prompt: str, api_key: str, base_url: str, model: str) -> tuple[bytes, str]:
    url = f"{base_url.rstrip('/')}/models/{model}:generateContent?key={api_key}"
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data")
        if inline and inline.get("data"):
            mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
            return base64.b64decode(inline["data"]), mime
    raise RuntimeError("Gemini returned no image data")


def _call_local_sd_turbo(
    prompt: str, negative_prompt: str, local_url: str
) -> tuple[bytes, str, str]:
    url = f"{local_url.rstrip('/')}/generate"
    payload = json.dumps(
        {
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "width": 512,
            "height": 512,
            "steps": 4,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    b64 = data.get("image_base64")
    if not b64:
        raise RuntimeError("Local image server returned no image_base64")
    return base64.b64decode(b64), "image/png", str(data.get("model", "stabilityai/sd-turbo"))


@router.post("/generate-image")
def generate_product_image(
    payload: GenerateImageRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.enable_image_gen:
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message="Image generation is disabled (ENABLE_IMAGE_GEN=false)",
            status_code=400,
        )

    today_key = f"{date.today().isoformat()}:{current_user.id}"
    if _DAILY_COUNTER.get(today_key, 0) >= settings.image_gen_daily_limit:
        raise AppError(
            error_code=ErrorCode.RATE_LIMITED,
            message=f"Daily image generation limit ({settings.image_gen_daily_limit}) reached",
            status_code=429,
        )

    category: str | None = None
    sku_title: str | None = None
    if payload.sku_code:
        product = resolve_product(db, payload.sku_code)
        if product is not None:
            category = product.category
            sku_title = product.title

    # Compliance guard on prompt
    comp_res = scan_compliance(db, payload.prompt, category=category or "all")
    block_hits = comp_res["blocks"]
    if block_hits:
        first_hit = block_hits[0]
        raise AppError(
            error_code=ErrorCode.INVALID_REQUEST,
            message=(
                f"生图提示词触发合规拦截：{first_hit['rule_code']} "
                f"({first_hit['name']})"
            ),
            status_code=422,
            details={"hits": block_hits},
        )

    started = time.perf_counter()
    english_prompt = _translate_prompt_to_english(payload.prompt, sku_title=sku_title)

    img_bytes: bytes | None = None
    mime_type = "image/png"
    provider = ""
    model_used = ""
    fallback_note: str | None = None
    errors: list[str] = []

    # 1. Try ModelScope (Qwen-Image / FLUX) first when configured
    if settings.modelscope_api_key.strip():
        try:
            # Qwen-Image supports rich Chinese + English e-commerce prompts natively
            is_qwen = "qwen" in settings.modelscope_image_model.lower()
            ms_prompt = payload.prompt.strip() if is_qwen else english_prompt
            img_bytes, mime_type = _call_modelscope_image(
                ms_prompt,
                api_key=settings.modelscope_api_key.strip(),
                base_url=settings.modelscope_base_url,
                model=settings.modelscope_image_model,
            )
            provider = "modelscope"
            model_used = settings.modelscope_image_model
            english_prompt = ms_prompt
        except Exception as exc:
            fallback_note = "魔搭云端生图暂不可用，已自动切换至备用引擎。"
            errors.append(f"ModelScope error: {exc}")
            logger.warning("ModelScope image API failed (%s), trying fallback", exc)

    # 2. Try Google Gemini Image API when configured
    if img_bytes is None and settings.image_gen_api_key.strip():
        try:
            img_bytes, mime_type = _call_gemini_image(
                english_prompt,
                api_key=settings.image_gen_api_key.strip(),
                base_url=settings.image_gen_base_url,
                model=settings.image_gen_model,
            )
            provider = "gemini"
            model_used = settings.image_gen_model
        except urllib.error.HTTPError as exc:
            err_snippet = exc.read().decode("utf-8", errors="replace")[:200]
            if exc.code == 429:
                fallback_note = (
                    "Google Gemini 生图 API 当前配额为 0（429），"
                    "已自动切换至本机 RTX 4070 显卡生图引擎。"
                )
            else:
                fallback_note = (
                    f"Google Gemini API 返回 {exc.code}，已自动切换至本机显卡生图引擎。"
                )
            errors.append(f"Gemini HTTP {exc.code}: {err_snippet}")
            logger.warning("Gemini image API failed (%s), trying local fallback", exc.code)
        except Exception as exc:
            fallback_note = "Google Gemini API 暂不可达，已自动切换至本机显卡生图引擎。"
            errors.append(f"Gemini error: {exc}")
            logger.warning("Gemini image API error: %s", exc)

    # 2. Fallback to local RTX 4070 sd-turbo microservice
    if img_bytes is None and settings.image_gen_local_url.strip():
        local_url = settings.image_gen_local_url.strip()
        local_candidates = [local_url]
        if "host.docker.internal" in local_url:
            local_candidates.append(local_url.replace("host.docker.internal", "127.0.0.1"))
        for candidate_url in local_candidates:
            try:
                img_bytes, mime_type, model_used = _call_local_sd_turbo(
                    english_prompt, payload.negative_prompt, candidate_url
                )
                provider = "local_sd_turbo"
                break
            except Exception as exc:
                errors.append(f"Local({candidate_url}): {exc}")

    if img_bytes is None:
        raise AppError(
            error_code=ErrorCode.LLM_UNAVAILABLE,
            message="生图服务暂不可用（Google API 配额不足且本机生图服务未启动）",
            status_code=503,
            details={"errors": errors},
        )

    # Save generated image to data/exports/generated_images
    out_dir = get_repo_root() / "data" / "exports" / "generated_images"
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = "jpg" if "jpeg" in mime_type else "png"
    file_name = f"shefitops_{uuid.uuid4().hex[:10]}.{ext}"
    (out_dir / file_name).write_bytes(img_bytes)

    _DAILY_COUNTER[today_key] = _DAILY_COUNTER.get(today_key, 0) + 1
    latency_ms = int((time.perf_counter() - started) * 1000)

    write_audit_log(
        db,
        action="creative.generate_image",
        resource_type="image",
        resource_id=file_name,
        detail={"provider": provider, "model": model_used, "sku_code": payload.sku_code},
        actor=current_user,
        request=request,
    )
    db.commit()

    b64_str = base64.b64encode(img_bytes).decode("ascii")
    return {
        "image_data_url": f"data:{mime_type};base64,{b64_str}",
        "provider": provider,
        "model": model_used,
        "prompt_used": english_prompt,
        "file_name": file_name,
        "latency_ms": latency_ms,
        "fallback_note": fallback_note,
    }
