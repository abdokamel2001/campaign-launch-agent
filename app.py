from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Literal, Dict, Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Load .env from project root
try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env", override=False)
except Exception:
    pass

# Import your existing agent + markdown formatter
from src.agent import CampaignLaunchAgent, format_launch_pack_markdown

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
EXAMPLES_DIR = APP_DIR / "examples"

app = FastAPI(title="Campaign Launch Readiness Agent")

# Serve static files
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class RunRequest(BaseModel):
    brief: str


def _get_agent() -> CampaignLaunchAgent:
    """
    Create an agent using env configuration.
    Uses OPENAI_API_KEY, OPENAI_MODEL, OPENAI_API_BASE already supported by your src/agent.py.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip() or None
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
    return CampaignLaunchAgent(api_key=api_key, model=model)


@app.get("/", response_class=FileResponse)
def root():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=500, detail="static/index.html not found")
    return FileResponse(str(index_path))


@app.get("/health", response_class=JSONResponse)
def health():
    return {
        "status": "ok",
        "openai_model": os.getenv("OPENAI_MODEL", ""),
        "openai_api_base": os.getenv("OPENAI_API_BASE", ""),
        "has_api_key": bool(os.getenv("OPENAI_API_KEY", "").strip()),
    }


@app.get("/api/examples/{name}", response_class=PlainTextResponse)
def get_example(name: Literal["brief_complete", "brief_incomplete"]):
    file_map = {
        "brief_complete": EXAMPLES_DIR / "brief_complete.txt",
        "brief_incomplete": EXAMPLES_DIR / "brief_incomplete.txt",
    }
    path = file_map.get(name)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Example not found")
    return path.read_text(encoding="utf-8")


@app.post("/api/run", response_class=JSONResponse)
async def run_agent(req: RunRequest):
    brief = (req.brief or "").strip()
    if not brief:
        raise HTTPException(status_code=400, detail="brief is required")

    agent = _get_agent()

    try:
        launch_pack = await asyncio.wait_for(agent.run(brief), timeout=120.0)
        if launch_pack is None:
            raise RuntimeError("Agent returned no launch pack")

        md = format_launch_pack_markdown(launch_pack)

        return {
            "launch_pack": launch_pack.model_dump(),
            "markdown": md,
        }
    except asyncio.TimeoutError:
        return JSONResponse(
            status_code=504,
            content={"error": "Agent timed out after 120 seconds"},
        )
    except Exception as e:
        # Return readable error
        return JSONResponse(
            status_code=500,
            content={"error": str(e)},
        )
