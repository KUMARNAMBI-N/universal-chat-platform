"""Bounded domain module: crm (plane: internal_erp)."""

from app.modules.crm.models import (
    Activity,
    Contact,
    Lead,
    LeadAssignmentHistory,
    LeadSource,
    Opportunity,
    OpportunityStageHistory,
    Prospect,
    SalesPipeline,
    SalesPipelineStage,
)

MODULE_CODE = "crm"
PLATFORM_PLANE = "internal_erp"

__all__ = [
    "Activity",
    "Contact",
    "Lead",
    "LeadAssignmentHistory",
    "LeadSource",
    "MODULE_CODE",
    "Opportunity",
    "OpportunityStageHistory",
    "PLATFORM_PLANE",
    "Prospect",
    "SalesPipeline",
    "SalesPipelineStage",
]
