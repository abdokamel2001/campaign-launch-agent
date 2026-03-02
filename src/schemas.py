"""
Data schemas for the Paid Media Campaign Launch Readiness Agent.
Defines structured outputs for campaign specifications, validation results,
and launch packs using Pydantic models for type safety and validation.
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Literal
from datetime import date
from enum import Enum


class ChannelType(str, Enum):
    """Supported advertising channels."""
    META = "meta"
    GOOGLE = "google"
    TIKTOK = "tiktok"
    LINKEDIN = "linkedin"
    TWITTER = "twitter"
    PINTEREST = "pinterest"
    SNAPCHAT = "snapchat"
    REDDIT = "reddit"


class ObjectiveType(str, Enum):
    """Campaign objective types."""
    AWARENESS = "awareness"
    TRAFFIC = "traffic"
    ENGAGEMENT = "engagement"
    LEADS = "leads"
    APP_INSTALLS = "app_installs"
    VIDEO_VIEWS = "video_views"
    CONVERSIONS = "conversions"
    CATALOG_SALES = "catalog_sales"
    STORE_TRAFFIC = "store_traffic"


class CampaignSpec(BaseModel):
    """Extracted campaign specification from brief."""
    channel: Optional[ChannelType] = Field(None, description="Advertising platform (meta, google, tiktok, etc.)")
    objective: Optional[ObjectiveType] = Field(None, description="Campaign objective")
    brand_name: Optional[str] = Field(None, description="Brand or advertiser name")
    campaign_name: Optional[str] = Field(None, description="Campaign name")
    
    # Targeting
    geo: Optional[List[str]] = Field(default_factory=list, description="Target geographic locations (countries, regions)")
    audience: Optional[str] = Field(None, description="Target audience description")
    age_min: Optional[int] = Field(None, description="Minimum target age")
    age_max: Optional[int] = Field(None, description="Maximum target age")
    gender: Optional[Literal["male", "female", "all"]] = Field(None, description="Target gender")
    interests: Optional[List[str]] = Field(default_factory=list, description="Interest-based targeting")
    
    # Budget & Schedule
    budget_total: Optional[float] = Field(None, description="Total budget amount")
    budget_daily: Optional[float] = Field(None, description="Daily budget amount")
    budget_currency: Optional[str] = Field(None, description="Budget currency (USD, EUR, etc.)")
    start_date: Optional[str] = Field(None, description="Campaign start date (YYYY-MM-DD)")
    end_date: Optional[str] = Field(None, description="Campaign end date (YYYY-MM-DD)")
    
    # Creative & Content
    landing_page_url: Optional[str] = Field(None, description="Destination landing page URL")
    offer: Optional[str] = Field(None, description="Promotional offer or message")
    call_to_action: Optional[str] = Field(None, description="Call to action text")
    creative_formats: Optional[List[str]] = Field(default_factory=list, description="Required creative formats (1:1, 9:16, 16:9, etc.)")
    creative_count: Optional[int] = Field(None, description="Number of creatives needed")
    
    # Performance
    primary_kpi: Optional[str] = Field(None, description="Primary key performance indicator")
    secondary_kpis: Optional[List[str]] = Field(default_factory=list, description="Secondary KPIs")
    target_cpa: Optional[float] = Field(None, description="Target cost per acquisition")
    target_roas: Optional[float] = Field(None, description="Target return on ad spend")
    
    # Additional Context
    notes: Optional[str] = Field(None, description="Additional notes or requirements")
    priority: Optional[Literal["low", "medium", "high", "urgent"]] = Field(None, description="Campaign priority")
    
    class Config:
        use_enum_values = True


class MissingField(BaseModel):
    """Represents a missing or invalid field."""
    field_name: str = Field(..., description="Name of the missing field")
    importance: Literal["critical", "important", "optional"] = Field(..., description="Importance level")
    suggestion: str = Field(..., description="Suggested action or question to ask")


class ValidationResult(BaseModel):
    """Result of campaign specification validation."""
    is_valid: bool = Field(default=False, description="Whether the spec is ready for launch")
    completeness_score: float = Field(default=0.0, description="Percentage of required fields filled (0-100)")
    missing_fields: List[MissingField] = Field(default_factory=list, description="Missing or invalid fields")
    warnings: List[str] = Field(default_factory=list, description="Non-critical issues")
    clarifying_questions: List[str] = Field(default_factory=list, description="Questions to clarify brief")


class UTMParameters(BaseModel):
    """UTM tracking parameters."""
    utm_source: str = Field(..., description="Traffic source (e.g., facebook, google)")
    utm_medium: str = Field(..., description="Marketing medium (e.g., cpc, paid_social)")
    utm_campaign: str = Field(..., description="Campaign name (slugified)")
    utm_content: Optional[str] = Field(None, description="Ad content identifier")
    utm_term: Optional[str] = Field(None, description="Paid search keyword")
    
    def to_url_params(self) -> str:
        """Convert to URL query string."""
        params = []
        if self.utm_source:
            params.append(f"utm_source={self.utm_source}")
        if self.utm_medium:
            params.append(f"utm_medium={self.utm_medium}")
        if self.utm_campaign:
            params.append(f"utm_campaign={self.utm_campaign}")
        if self.utm_content:
            params.append(f"utm_content={self.utm_content}")
        if self.utm_term:
            params.append(f"utm_term={self.utm_term}")
        return "&".join(params)


class NamingConvention(BaseModel):
    """Standardized naming convention for campaign components."""
    campaign_name: str = Field(..., description="Standardized campaign name")
    adset_name_template: str = Field(..., description="Template for ad set naming")
    ad_name_template: str = Field(..., description="Template for ad naming")
    naming_rules: List[str] = Field(default_factory=list, description="Rules applied for naming")


class ChecklistItem(BaseModel):
    """A single checklist item for launch readiness."""
    category: str = Field(..., description="Category (tracking, creative, targeting, etc.)")
    item: str = Field(..., description="Checklist item description")
    status: Literal["pending", "complete", "blocked", "not_applicable"] = Field(..., description="Item status")
    assignee: Optional[str] = Field(None, description="Team responsible (paid, creative, analytics)")
    notes: Optional[str] = Field(None, description="Additional notes")


class Task(BaseModel):
    """A task generated from the campaign brief."""
    task_id: str = Field(..., description="Unique task identifier")
    title: str = Field(..., description="Task title")
    description: str = Field(..., description="Detailed task description")
    assignee: Literal["paid_team", "creative_team", "analytics_team", "client"] = Field(..., description="Assigned team")
    priority: Literal["low", "medium", "high", "urgent"] = Field(..., description="Task priority")
    dependencies: List[str] = Field(default_factory=list, description="IDs of dependent tasks")
    acceptance_criteria: List[str] = Field(default_factory=list, description="Completion criteria")
    estimated_effort: Optional[str] = Field(None, description="Estimated time/effort")


class LaunchPack(BaseModel):
    """Complete launch pack for a campaign."""
    # Extracted Specification
    campaign_spec: CampaignSpec = Field(..., description="Extracted campaign specification")
    
    # Validation Results
    validation: ValidationResult = Field(..., description="Validation results")
    
    # Generated Assets
    utm_urls: Dict[str, str] = Field(default_factory=dict, description="UTM-tagged URLs by ad variation")
    naming_convention: NamingConvention = Field(..., description="Standardized naming conventions")
    
    # Launch Readiness
    launch_checklist: List[ChecklistItem] = Field(default_factory=list, description="Pre-launch checklist")
    tasks: List[Task] = Field(default_factory=list, description="Generated tasks for teams")
    
    # Summary
    ready_for_launch: bool = Field(..., description="Whether campaign is ready to launch")
    launch_blockers: List[str] = Field(default_factory=list, description="Items blocking launch")
    recommended_next_steps: List[str] = Field(default_factory=list, description="Suggested next actions")
    
    # Metadata
    generated_at: str = Field(..., description="Timestamp of generation")
    agent_version: str = Field(default="1.0.0", description="Agent version")


class ExtractOutput(BaseModel):
    """Output from the extraction node."""
    spec: CampaignSpec = Field(..., description="Extracted campaign specification")
    extraction_confidence: float = Field(..., description="Confidence in extraction (0-1)")
    uncertain_fields: List[str] = Field(default_factory=list, description="Fields extracted with low confidence")


class PlanOutput(BaseModel):
    """Output from the planning node."""
    action: Literal["validate", "generate", "compose", "end"] = Field(..., description="Next action")
    justification: str = Field(..., description="Reasoning for the action")
    node_communication: str = Field(..., description="Message to next node")


class ToolsOutput(BaseModel):
    """Output from the tools node."""
    validation_result: Optional[ValidationResult] = None
    utm_urls: Optional[Dict[str, str]] = None
    naming_convention: Optional[NamingConvention] = None
    checklist: Optional[List[ChecklistItem]] = None
    tasks: Optional[List[Task]] = None


class AgentState(BaseModel):
    """State for the campaign launch agent graph."""
    session_id: str = Field(default_factory=lambda: "session_001")
    input_brief: str = Field(default="", description="Raw input brief text")
    campaign_spec: Optional[CampaignSpec] = None
    validation_result: Optional[ValidationResult] = None
    utm_urls: Dict[str, str] = Field(default_factory=dict)
    naming_convention: Optional[NamingConvention] = None
    checklist: List[ChecklistItem] = Field(default_factory=list)
    tasks: List[Task] = Field(default_factory=list)
    launch_pack: Optional[LaunchPack] = None
    current_node: str = "start"
    action: str = "extract"
    status: str = "Starting..."
    error: Optional[str] = None
    node_history: List[str] = Field(default_factory=list)
    
    class Config:
        arbitrary_types_allowed = True
