"""
FastAPI 主入口：静态前端 + Dify 流式代理 + 大麦本地数据 API。
启动: uvicorn main:app --host 0.0.0.0 --port 8000 --app-dir backend
（在 my_dify_project 目录下见下方 README 命令）
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, AsyncIterator, Optional

import httpx
from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parent / ".env")

_logger = logging.getLogger("uvicorn.error")

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
CRAWLER_DIR = PROJECT_ROOT / "crawler"
DATA_FILE = CRAWLER_DIR / "大麦网演唱会_广州.json"
CRAWLER_SCRIPT = CRAWLER_DIR / "parse_damai.py"

DIFY_API_KEY = os.getenv("DIFY_API_KEY", "").strip()


def _normalize_dify_base_url() -> str:
    """与 chat-messages / conversations 使用同一 /v1 根路径。漏写 /v1 时请求会变成 …/messages 而非 …/v1/messages，上游易 404。"""
    raw = (os.getenv("DIFY_BASE_URL") or "https://api.dify.ai/v1").strip().rstrip("/")
    if raw in ("https://api.dify.ai", "http://api.dify.ai"):
        return "https://api.dify.ai/v1"
    return raw


DIFY_BASE_URL = _normalize_dify_base_url()


def _load_dataset() -> dict[str, Any]:
    if not DATA_FILE.is_file():
        raise FileNotFoundError(f"未找到数据文件: {DATA_FILE}")
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)


app = FastAPI(
    title="广州巴士集团调度中心",
    description="Dify 对话代理 + 大麦广州演出数据",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class DifyChatBody(BaseModel):
    query: str = Field(..., min_length=1)
    conversation_id: str = ""
    inputs: dict[str, Any] = Field(default_factory=dict)
    user: str = "web-user"


class DifyDeleteConversationBody(BaseModel):
    """与 Dify DELETE /v1/conversations/{{id}} 请求体一致。"""

    user: str = Field(default="web-user", description="须与创建会话时的 user 一致")


@app.get("/health")
def health() -> dict[str, str]:
    """便于核对部署：dify_base_url 应为 …/v1；api_key_suffix 应与 Dify 控制台「API 访问」里复制的密钥末尾一致。"""
    suffix = ""
    if DIFY_API_KEY and len(DIFY_API_KEY) >= 4:
        suffix = DIFY_API_KEY[-4:]
    return {
        "status": "ok",
        "dify_base_url": DIFY_BASE_URL,
        "dify_api_key_configured": bool(DIFY_API_KEY),
        "dify_api_key_suffix": suffix or "(empty)",
    }


@app.post("/api/dify/chat-messages")
async def proxy_dify_chat_messages(body: DifyChatBody) -> StreamingResponse:
    """将对话请求以流式转发至 Dify，不在响应中暴露 API Key。"""
    if not DIFY_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="未配置 DIFY_API_KEY，请在 backend/.env 中设置",
        )

    payload = {
        "inputs": body.inputs,
        "query": body.query,
        "response_mode": "streaming",
        "conversation_id": body.conversation_id or "",
        "user": body.user or "web-user",
    }

    url = f"{DIFY_BASE_URL}/chat-messages"
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
    }

    async def byte_stream() -> AsyncIterator[bytes]:
        async with httpx.AsyncClient(timeout=120.0) as client:
            try:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code >= 400:
                        err_text = await resp.aread()
                        yield f'data: {{"event":"error","message":{json.dumps(err_text.decode("utf-8", errors="replace"))}}}\n\n'.encode(
                            "utf-8"
                        )
                        return
                    async for chunk in resp.aiter_bytes():
                        yield chunk
            except httpx.RequestError as e:
                msg = json.dumps(str(e), ensure_ascii=False)
                yield f'data: {{"event":"error","message":{msg}}}\n\n'.encode("utf-8")

    return StreamingResponse(byte_stream(), media_type="text/event-stream")


@app.get("/api/dify/conversations")
async def proxy_dify_conversations(
    user: str = Query(default="web-user", description="须与 chat-messages 的 user 一致，否则列表与对话不同步"),
    last_id: str = "",
    limit: int = 20,
    sort_by: str = "-updated_at",
) -> dict[str, Any]:
    """代理 Dify GET /v1/conversations；须在 AsyncClient 存活期内读完响应体。"""
    if not DIFY_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="未配置 DIFY_API_KEY，请在 backend/.env 中设置",
        )
    limit = max(1, min(100, limit))
    u = (user or "web-user").strip() or "web-user"
    params: dict[str, str] = {
        "user": u,
        "limit": str(limit),
        "sort_by": (sort_by or "-updated_at").strip() or "-updated_at",
    }
    if last_id.strip():
        params["last_id"] = last_id.strip()

    url = f"{DIFY_BASE_URL}/conversations"
    headers = {"Authorization": f"Bearer {DIFY_API_KEY}"}

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        try:
            resp = await client.get(url, headers=headers, params=params)
        except httpx.RequestError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

        if resp.status_code >= 400:
            err_text = resp.text[:8000]
            raise HTTPException(status_code=resp.status_code, detail=err_text)

        try:
            return resp.json()
        except json.JSONDecodeError:
            raise HTTPException(status_code=502, detail="Dify 返回非 JSON") from None


@app.delete("/api/dify/conversations/{conversation_id}")
async def proxy_dify_delete_conversation(
    conversation_id: str,
    body: DifyDeleteConversationBody = Body(...),
) -> dict[str, Any]:
    """代理 Dify DELETE /v1/conversations/<conversation_id>；请求体字段 user 与创建会话时一致。"""
    if not DIFY_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="未配置 DIFY_API_KEY，请在 backend/.env 中设置",
        )
    cid = conversation_id.strip()
    if not cid:
        raise HTTPException(status_code=422, detail="conversation_id 不能为空")
    u = (body.user or "web-user").strip() or "web-user"
    url = f"{DIFY_BASE_URL}/conversations/{cid}"
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = {"user": u}

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        try:
            # httpx.AsyncClient.delete() 不支持 json=，需用 request(DELETE, …, json=…)
            resp = await client.request("DELETE", url, headers=headers, json=payload)
        except httpx.RequestError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

        if resp.status_code >= 400:
            err_text = resp.text[:8000]
            raise HTTPException(status_code=resp.status_code, detail=err_text)

        if resp.status_code == 204 or not (resp.text or "").strip():
            return {"result": "success"}

        try:
            out = resp.json()
            return out if isinstance(out, dict) else {"result": "success", "data": out}
        except json.JSONDecodeError:
            return {"result": "success"}


@app.get("/api/dify/messages")
async def proxy_dify_messages(
    conversation_id: str = Query(..., min_length=1, description="会话 ID"),
    user: str = Query(default="web-user"),
    first_id: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """代理 Dify GET /v1/messages（会话历史，分页）。"""
    if not DIFY_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="未配置 DIFY_API_KEY，请在 backend/.env 中设置",
        )
    limit = max(1, min(100, limit))
    u = (user or "web-user").strip() or "web-user"
    params: dict[str, str] = {
        "conversation_id": conversation_id.strip(),
        "user": u,
        "limit": str(limit),
    }
    if first_id.strip():
        params["first_id"] = first_id.strip()

    url = f"{DIFY_BASE_URL}/messages"
    headers = {"Authorization": f"Bearer {DIFY_API_KEY}"}

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        try:
            resp = await client.get(url, headers=headers, params=params)
        except httpx.RequestError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e

        if resp.status_code >= 400:
            err_text = resp.text[:8000]
            _logger.warning(
                "Dify GET %s params=%s -> HTTP %s body=%s",
                url,
                params,
                resp.status_code,
                err_text[:600],
            )
            if resp.status_code == 404:
                hint = (
                    "Dify 返回 404：常见原因：1) conversation_id 与创建该会话时的 user 不一致；"
                    "2) 会话由网页端创建而 API 侧查不到；3) conversation_id 已失效。"
                    "请用与 POST /chat-messages 相同的 user，并确认 .env 中 DIFY_BASE_URL 含 /v1。"
                )
                try:
                    body = resp.json()
                    if isinstance(body, dict):
                        code = body.get("code") or body.get("status")
                        msg = body.get("message") or body.get("detail") or ""
                        err_text = f"{hint} 上游: code={code!r} message={msg!r} raw={err_text[:2000]}"
                    else:
                        err_text = f"{hint} raw={err_text[:2000]}"
                except Exception:
                    err_text = f"{hint} raw={err_text[:2000]}"
            raise HTTPException(status_code=resp.status_code, detail=err_text)

        try:
            return resp.json()
        except json.JSONDecodeError:
            raise HTTPException(status_code=502, detail="Dify 返回非 JSON") from None


# ---------- 大麦数据 API（与 crawler 产出的 JSON 对齐）----------


@app.post("/api/v1/crawler/refresh")
def refresh_damai_dataset() -> dict[str, Any]:
    """执行 crawler/parse_damai.py，重写 大麦网演唱会_广州.json。"""
    if not CRAWLER_SCRIPT.is_file():
        raise HTTPException(status_code=500, detail=f"未找到爬虫脚本: {CRAWLER_SCRIPT}")
    try:
        proc = subprocess.run(
            [sys.executable, str(CRAWLER_SCRIPT)],
            cwd=str(CRAWLER_DIR),
            capture_output=True,
            text=True,
            timeout=240,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="爬虫执行超时（>240s）") from None
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-4000:]
        _logger.warning("crawler_failed rc=%s tail=%s", proc.returncode, tail)
        raise HTTPException(
            status_code=500,
            detail="爬虫失败（Cookie/网络等）。\n" + tail,
        )
    if not DATA_FILE.is_file():
        raise HTTPException(status_code=500, detail=f"未产出: {DATA_FILE}")
    try:
        data = _load_dataset()
        n = len(data["shows"]) if isinstance(data.get("shows"), list) else 0
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"JSON 无效: {e}") from e
    return {"ok": True, "message": "已更新 JSON", "shows_count": n}


@app.get("/api/v1/data")
def get_full_data() -> dict[str, Any]:
    try:
        return _load_dataset()
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@app.get("/api/v1/venue-transport-map")
def get_venue_transport_map() -> dict[str, dict[str, str]]:
    try:
        data = _load_dataset()
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    m = data.get("venue_transport_map")
    if not isinstance(m, dict):
        raise HTTPException(status_code=500, detail="venue_transport_map 格式异常")
    return m


@app.get("/api/v1/shows")
def list_shows(skip: int = 0, limit: int = 100) -> dict[str, Any]:
    try:
        data = _load_dataset()
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    shows = data.get("shows")
    if not isinstance(shows, list):
        raise HTTPException(status_code=500, detail="shows 格式异常")
    total = len(shows)
    limit = max(1, min(500, limit))
    skip = max(0, skip)
    return {"total": total, "skip": skip, "limit": limit, "items": shows[skip : skip + limit]}


@app.get("/api/v1/shows/search")
def search_shows(q: str, limit: int = 50) -> dict[str, Any]:
    try:
        data = _load_dataset()
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    shows = data.get("shows")
    if not isinstance(shows, list):
        raise HTTPException(status_code=500, detail="shows 格式异常")
    key = q.strip().casefold()
    matched: list[Any] = []
    for item in shows:
        if not isinstance(item, dict):
            continue
        hay = " ".join(
            str(item.get(k, "") or "")
            for k in ("name", "actors", "venue", "cityname", "showtime", "price_str")
        ).casefold()
        if key in hay:
            matched.append(item)
        if len(matched) >= min(200, max(1, limit)):
            break
    return {"query": q, "count": len(matched), "items": matched}


@app.get("/api/v1/shows/by-venue")
def shows_by_venue(venue: str, limit: int = 100) -> dict[str, Any]:
    try:
        data = _load_dataset()
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    shows = data.get("shows")
    if not isinstance(shows, list):
        raise HTTPException(status_code=500, detail="shows 格式异常")
    v = venue.strip().casefold()
    items = [
        s
        for s in shows
        if isinstance(s, dict) and v in str(s.get("venue") or "").casefold()
    ][: max(1, min(500, limit))]
    return {"venue_query": venue, "count": len(items), "items": items}


@app.get("/api/v1/venue-transport")
def transport_for_venue(name: str) -> dict[str, Any]:
    try:
        data = _load_dataset()
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    m = data.get("venue_transport_map")
    if not isinstance(m, dict):
        raise HTTPException(status_code=500, detail="venue_transport_map 格式异常")
    n = name.strip()
    if n in m:
        return {"matched_key": n, "transport": m[n]}
    n_cf = n.casefold()
    best_key: Optional[str] = None
    for k in sorted(m.keys(), key=len, reverse=True):
        if k.casefold() in n_cf or n_cf in k.casefold():
            best_key = k
            break
    if best_key is None:
        return {"matched_key": None, "transport": None, "detail": "未匹配到已知场馆"}
    return {"matched_key": best_key, "transport": m[best_key]}


if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
