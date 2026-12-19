"""Expose only the public Umami storefront collector through Plaza."""
import json
from ipaddress import ip_address

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app.config import get_settings

router = APIRouter(prefix="/analytics", include_in_schema=False)
ORIGIN = "http://host.docker.internal:3003"


@router.get("/script.js")
@router.get("/recorder.js")
@router.get("/api/websites/{website_id}/recorder")
@router.post("/api/send")
@router.post("/api/record")
async def collect(request: Request):
    site = get_settings().umami_website_id
    if not site or request.path_params.get("website_id", site) != site:
        raise HTTPException(404)
    path = request.url.path.removeprefix("/analytics")
    headers = {key: request.headers[key] for key in (
        "user-agent", "x-umami-cache", "x-umami-hostname", "x-umami-website-id"
    ) if key in request.headers}
    # The public storefront sits behind Cloudflare. Never relay cookies or auth.
    if ip := request.headers.get("cf-connecting-ip"):
        try:
            headers["x-forwarded-for"] = str(ip_address(ip))
        except ValueError:
            raise HTTPException(400)
    body = None
    if request.method == "POST":
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 512 * 1024:
                raise HTTPException(413)
            body.extend(chunk)
        try:
            data = json.loads(body)
            allowed = ("heatmap",) if path == "/api/record" else ("event",)
            if data["payload"]["website"] != site or data["type"] not in allowed:
                raise HTTPException(400)
        except (ValueError, KeyError, TypeError, RecursionError):
            raise HTTPException(400)
        headers["content-type"] = "application/json"
        headers["x-umami-website-id"] = site
        body = bytes(body)
    try:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            result = await client.request(request.method, ORIGIN + path, headers=headers, content=body)
    except httpx.HTTPError:
        raise HTTPException(502)
    if not result.is_success:
        raise HTTPException(result.status_code if result.is_error else 502)
    if path.endswith(".js"):
        return Response(result.content, media_type="application/javascript",
                        headers={"Cache-Control": "public, max-age=300"})
    if path.endswith("/recorder"):
        # Permit heatmaps without enabling full session replay on the storefront.
        return JSONResponse({**result.json(), "replayEnabled": False},
                            headers={"Cache-Control": "no-store"})
    return Response(result.content, status_code=result.status_code, media_type="application/json",
                    headers={"Cache-Control": "no-store"})
