# routes/branding_routes.py
# Branding del estudio — el tenant nunca viene del cliente (auth/tenancy lo garantiza).

from fastapi import APIRouter, Depends, File, UploadFile

from auth.tenancy import TenantContext, get_tenant_context, require_tenant_owner
from services import branding_service

router = APIRouter(prefix="/api/v1/branding", tags=["branding"])


@router.post("/logo")
async def upload_logo(
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(require_tenant_owner),  # owner/admin del estudio
):
    return await branding_service.upload_tenant_logo(tenant.tenant_id, file)


@router.get("/logo")
async def get_logo(tenant: TenantContext = Depends(get_tenant_context)):
    """Cualquier miembro del estudio puede ver el logo (incl. viewer)."""
    return branding_service.get_tenant_logo(tenant.tenant_id)


@router.delete("/logo", status_code=204)
async def delete_logo(tenant: TenantContext = Depends(require_tenant_owner)):
    branding_service.delete_tenant_logo(tenant.tenant_id)
