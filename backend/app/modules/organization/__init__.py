"""Bounded domain module: organization (plane: internal_erp)."""

from app.modules.organization.models import (
    Branch,
    Company,
    Department,
    Designation,
    OrganizationHistory,
    OrganizationSettings,
    OrganizationSettingsHistory,
    Team,
    TeamMembership,
)

MODULE_CODE = "organization"
PLATFORM_PLANE = "internal_erp"

__all__ = [
    "Branch",
    "Company",
    "Department",
    "Designation",
    "MODULE_CODE",
    "OrganizationHistory",
    "OrganizationSettings",
    "OrganizationSettingsHistory",
    "PLATFORM_PLANE",
    "Team",
    "TeamMembership",
]
