# services/branding_service.py
# Logos de estudios en Supabase Storage (bucket tenant-logos).
# Mismo patrón que admin_routes: HTTP directo con service_role + db_cursor.

import logging
import time

import httpx
from fastapi import HTTPException, UploadFile

from auth.config import settings
from auth.db import db_cursor

logger = logging.getLogger("leyia.branding")

ALLOWED_CONTENT_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _headers() -> dict:
    key = settings.CENTRAL_SUPABASE_SERVICE_ROLE_KEY
    if not key:
        raise HTTPException(500, "CENTRAL_SUPABASE_SERVICE_ROLE_KEY no configurada")
    return {"apikey": key, "Authorization": f"Bearer {key}"}


def _public_url(path: str) -> str:
    return (
        f"{settings.CENTRAL_SUPABASE_URL}/storage/v1/object/public/"
        f"{settings.BRANDING_BUCKET}/{path}"
    )


def _matches_magic_bytes(data: bytes, ext: str) -> bool:
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".jpg":
        return data[:3] == b"\xff\xd8\xff"
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def _remove_existing_logos(tenant_id: str) -> None:
    """Limpia logos anteriores del tenant (evita huérfanos al cambiar de extensión)."""
    base = f"{settings.CENTRAL_SUPABASE_URL}/storage/v1/object"
    try:
        r = httpx.post(
            f"{base}/list/{settings.BRANDING_BUCKET}",
            headers=_headers(),
            json={"prefix": f"{tenant_id}/", "limit": 20},
            timeout=10,
        )
        names = [f"{tenant_id}/{f['name']}" for f in r.json() if f.get("name")]
        if names:
            httpx.request(
                "DELETE", f"{base}/{settings.BRANDING_BUCKET}",
                headers=_headers(), json={"prefixes": names}, timeout=10,
            )
    except Exception as e:
        logger.warning(f"No se pudieron limpiar logos previos de {tenant_id}: {e}")


# ─── Operaciones ─────────────────────────────────────────────────────────────

async def upload_tenant_logo(tenant_id: str, file: UploadFile) -> dict:
    max_bytes = settings.MAX_LOGO_MB * 1024 * 1024

    ext = ALLOWED_CONTENT_TYPES.get(file.content_type or "")
    if not ext:
        raise HTTPException(415, f"Formato no permitido: {file.content_type}. Usa PNG, JPG o WebP.")

    content = await file.read(max_bytes + 1)
    if not content:
        raise HTTPException(400, "Archivo vacío.")
    if len(content) > max_bytes:
        raise HTTPException(413, f"El logo excede {settings.MAX_LOGO_MB} MB.")
    if not _matches_magic_bytes(content, ext):
        raise HTTPException(400, "El contenido no coincide con el tipo de imagen declarado.")

    _remove_existing_logos(tenant_id)
    path = f"{tenant_id}/logo{ext}"

    r = httpx.post(
        f"{settings.CENTRAL_SUPABASE_URL}/storage/v1/object/{settings.BRANDING_BUCKET}/{path}",
        headers={**_headers(), "Content-Type": file.content_type, "x-upsert": "true"},
        content=content,
        timeout=30,
    )
    if r.status_code >= 400:
        logger.error(f"Storage rechazó logo de {tenant_id}: {r.status_code} {r.text[:200]}")
        raise HTTPException(502, f"Storage rechazó el archivo ({r.status_code})")

    version = int(time.time())
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE app_auth.tenants SET logo_path = %s, logo_updated_at = now() WHERE id = %s",
            (path, tenant_id),
        )

    return {"path": path, "url": f"{_public_url(path)}?v={version}"}


def get_tenant_logo(tenant_id: str) -> dict:
    with db_cursor() as cur:
        cur.execute(
            "SELECT logo_path, logo_updated_at FROM app_auth.tenants WHERE id = %s",
            (tenant_id,),
        )
        row = cur.fetchone()
    if not row or not row["logo_path"]:
        return {"url": None}
    ts = int(row["logo_updated_at"].timestamp()) if row["logo_updated_at"] else 0
    return {"url": f"{_public_url(row['logo_path'])}?v={ts}"}


def delete_tenant_logo(tenant_id: str) -> None:
    _remove_existing_logos(tenant_id)
    with db_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE app_auth.tenants SET logo_path = NULL, logo_updated_at = NULL WHERE id = %s",
            (tenant_id,),
        )
