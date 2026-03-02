"""
Campaign Launch Readiness Agent Package.

A lightweight AI agent that transforms messy campaign briefs into launch-ready
packets with UTM tracking, naming conventions, checklists, and tasks.
"""

from .schemas import (
    CampaignSpec, ValidationResult, LaunchPack, MissingField,
    UTMParameters, NamingConvention, ChecklistItem, Task,
    ChannelType, ObjectiveType, AgentState
)
from .tools import (
    validate_campaign_spec, generate_utm_urls,
    generate_naming_convention, generate_launch_checklist,
    generate_tasks
)
from .agent import CampaignLaunchAgent

__version__ = "1.0.0"
__all__ = [
    # Agent
    "CampaignLaunchAgent",
    
    # Schemas
    "CampaignSpec",
    "ValidationResult",
    "LaunchPack",
    "MissingField",
    "UTMParameters",
    "NamingConvention",
    "ChecklistItem",
    "Task",
    "ChannelType",
    "ObjectiveType",
    "AgentState",
    
    # Tools
    "validate_campaign_spec",
    "generate_utm_urls",
    "generate_naming_convention",
    "generate_launch_checklist",
    "generate_tasks",
]
