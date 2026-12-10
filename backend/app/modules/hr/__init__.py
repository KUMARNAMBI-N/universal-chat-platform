"""Bounded domain module: hr (plane: internal_erp)."""

from app.modules.hr.models import (
    Employee,
    EmployeeAssignment,
    EmployeeDocument,
    EmployeeEmergencyContact,
    EmployeeHistory,
    EmployeeReportingRelationship,
)

MODULE_CODE = "hr"
PLATFORM_PLANE = "internal_erp"

__all__ = [
    "Employee",
    "EmployeeAssignment",
    "EmployeeDocument",
    "EmployeeEmergencyContact",
    "EmployeeHistory",
    "EmployeeReportingRelationship",
    "MODULE_CODE",
    "PLATFORM_PLANE",
]
