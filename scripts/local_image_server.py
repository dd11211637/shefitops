"""Lightweight local GPU image generation server (RTX 4070 + stabilityai/sd-turbo).

Run on the host machine:
    python scripts/local_image_server.py
Listens on http://0.0.0.0:7865 so both localhost and Docker containers
(via http://host.docker.internal:7865/generate) can generate real product images.
"""

import base64
import io
import logging
import time
from typing import Any

import torch
import uvicorn
from diffusers import AutoPipelineForText2Image
from fastapi import FastAPI
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("local_image_server")

MODEL_ID = "stabilityai/sd-turbo"
app = FastAPI(title="SheFitOps Local Image Server", version="0.1.0")
_PIPE: Any = None


def get_pipe():
    global _PIPE
    if _PIPE is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.float16 if device == "cuda" else torch.float32
        logger.info("Loading %s on %s (%s)...", MODEL_ID, device, dtype)
        pipe = AutoPipelineForText2Image.from_pretrained(
            MODEL_ID,
            torch_dtype=dtype,
        )
        pipe.to(device)
        pipe.set_progress_bar_config(disable=True)
        _PIPE = pipe
        logger.info("Model %s ready on %s!", MODEL_ID, device)
    return _PIPE


class GenerateReq(BaseModel):
    prompt: str = Field(min_length=3, max_length=1500)
    negative_prompt: str = Field(default="", max_length=500)
    width: int = Field(default=512, ge=256, le=768)
    height: int = Field(default=512, ge=256, le=768)
    steps: int = Field(default=4, ge=1, le=8)


@app.get("/healthz")
def healthz():
    return {
        "status": "ok",
        "model": MODEL_ID,
        "cuda": torch.cuda.is_available(),
        "loaded": _PIPE is not None,
    }


@app.post("/generate")
def generate(req: GenerateReq):
    t0 = time.perf_counter()
    pipe = get_pipe()
    # sd-turbo works best with guidance_scale=0.0 and 1-4 steps
    image = pipe(
        prompt=req.prompt,
        num_inference_steps=req.steps,
        guidance_scale=0.0,
        width=req.width,
        height=req.height,
    ).images[0]
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    ms = int((time.perf_counter() - t0) * 1000)
    logger.info("Generated %dx%d image in %dms", req.width, req.height, ms)
    return {
        "image_base64": b64,
        "model": MODEL_ID,
        "latency_ms": ms,
    }


if __name__ == "__main__":
    # Warm up model at startup so first user click is instant (~1s)
    get_pipe()
    uvicorn.run(app, host="0.0.0.0", port=7865, log_level="info")
