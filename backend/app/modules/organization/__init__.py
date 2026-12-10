"""Bounded domain module: organization (plane: internal_erp)."""

from app.modules.organization.models import Company, Department, Designation, Team

MODULE_CODE = "organization"
PLATFORM_PLANE = "internal_erp"

__all__ = ["Company", "Department", "Designation", "MODULE_CODE", "PLATFORM_PLANE", "Team"]
