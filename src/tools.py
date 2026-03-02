"""
Deterministic tools for the Campaign Launch Readiness Agent.
These functions perform validation, UTM generation, naming convention creation,
checklist generation, and task creation without LLM involvement.
"""

import re
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from urllib.parse import urlparse, urlencode

from .schemas import (
    CampaignSpec, ValidationResult, MissingField, UTMParameters,
    NamingConvention, ChecklistItem, Task, ChannelType, ObjectiveType
)


# =============================================================================
# REQUIRED FIELDS CONFIGURATION BY CHANNEL
# =============================================================================

REQUIRED_FIELDS = {
    "critical": ["channel", "objective", "geo", "primary_kpi", "landing_page_url"],
    "important": ["budget_total", "start_date", "brand_name", "campaign_name"],
    "optional": ["audience", "offer", "creative_formats", "target_cpa", "target_roas"]
}

CHANNEL_SPECIFIC_REQUIREMENTS = {
    ChannelType.META: {
        "additional_required": [],
        "creative_formats": ["1:1", "9:16", "16:9"],
        "max_characters": {
            "primary_text": 125,
            "headline": 40,
            "description": 30
        }
    },
    ChannelType.GOOGLE: {
        "additional_required": [],
        "creative_formats": ["1:1", "4:3", "16:9"],
        "max_characters": {
            "headline1": 30,
            "headline2": 30,
            "headline3": 30,
            "description1": 90,
            "description2": 90
        }
    },
    ChannelType.TIKTOK: {
        "additional_required": [],
        "creative_formats": ["9:16", "1:1"],
        "max_characters": {
            "headline": 100,
            "description": 100
        }
    },
    ChannelType.LINKEDIN: {
        "additional_required": [],
        "creative_formats": ["1:1", "16:9"],
        "max_characters": {
            "headline": 70,
            "description": 150
        }
    }
}

UTM_SOURCE_MAPPING = {
    ChannelType.META: "facebook",
    ChannelType.GOOGLE: "google",
    ChannelType.TIKTOK: "tiktok",
    ChannelType.LINKEDIN: "linkedin",
    ChannelType.TWITTER: "twitter",
    ChannelType.PINTEREST: "pinterest",
    ChannelType.SNAPCHAT: "snapchat",
    ChannelType.REDDIT: "reddit"
}

UTM_MEDIUM_MAPPING = {
    "awareness": "paid_social",
    "traffic": "cpc",
    "engagement": "paid_social",
    "leads": "cpc",
    "app_installs": "cpi",
    "video_views": "paid_social",
    "conversions": "cpc",
    "catalog_sales": "shopping",
    "store_traffic": "local"
}


# =============================================================================
# VALIDATION TOOL
# =============================================================================

def validate_campaign_spec(spec: CampaignSpec) -> ValidationResult:
    """
    Validate a campaign specification for completeness and correctness.
    
    Checks:
    - Required fields presence
    - Field format validity
    - Logical consistency (dates, budgets)
    - Channel-specific requirements
    
    Returns a ValidationResult with completeness score, missing fields,
    warnings, and clarifying questions.
    """
    missing_fields: List[MissingField] = []
    warnings: List[str] = []
    clarifying_questions: List[str] = []
    
    # Check critical fields
    for field_name in REQUIRED_FIELDS["critical"]:
        value = getattr(spec, field_name, None)
        if not value or (isinstance(value, list) and len(value) == 0):
            missing_fields.append(MissingField(
                field_name=field_name,
                importance="critical",
                suggestion=f"What is the {field_name.replace('_', ' ')} for this campaign?"
            ))
    
    # Check important fields
    for field_name in REQUIRED_FIELDS["important"]:
        value = getattr(spec, field_name, None)
        if not value:
            missing_fields.append(MissingField(
                field_name=field_name,
                importance="important",
                suggestion=f"Please provide the {field_name.replace('_', ' ')} if available."
            ))
    
    # Validate URL format
    if spec.landing_page_url:
        try:
            result = urlparse(spec.landing_page_url)
            if not all([result.scheme, result.netloc]):
                warnings.append("Landing page URL may be incomplete (missing scheme or domain)")
        except Exception:
            warnings.append("Landing page URL format appears invalid")
    
    # Validate dates
    if spec.start_date:
        try:
            start = datetime.strptime(spec.start_date, "%Y-%m-%d")
            if spec.end_date:
                end = datetime.strptime(spec.end_date, "%Y-%m-%d")
                if end < start:
                    warnings.append("End date is before start date")
            # Only warn about past start date if it looks like a future campaign
            # (i.e., no end date already passed)
            if start < datetime.now():
                if not spec.end_date:
                    warnings.append("Start date is in the past — confirm if this is intentional")
                else:
                    try:
                        end = datetime.strptime(spec.end_date, "%Y-%m-%d")
                        if end < datetime.now():
                            warnings.append("Both start and end dates are in the past — is this a historical campaign?")
                    except ValueError:
                        pass
        except ValueError:
            warnings.append("Start date format should be YYYY-MM-DD")
    
    if spec.end_date and not spec.start_date:
        try:
            datetime.strptime(spec.end_date, "%Y-%m-%d")
        except ValueError:
            warnings.append("End date format should be YYYY-MM-DD")

    # Validate budget
    if spec.budget_total and spec.budget_total <= 0:
        warnings.append("Budget should be a positive number")
    if spec.budget_daily and spec.budget_total:
        implied_duration = spec.budget_total / spec.budget_daily
        if implied_duration > 365:
            warnings.append("Budget implies campaign duration over 1 year")
    
    # Channel-specific validations
    if spec.channel:
        channel = ChannelType(spec.channel) if isinstance(spec.channel, str) else spec.channel
        if channel in CHANNEL_SPECIFIC_REQUIREMENTS:
            reqs = CHANNEL_SPECIFIC_REQUIREMENTS[channel]
            
            # Check creative formats
            if not spec.creative_formats:
                clarifying_questions.append(
                    f"For {channel.value}, recommended creative formats are: {', '.join(reqs['creative_formats'])}. "
                    "Which formats will you use?"
                )
    
    # Check for audience targeting
    if not spec.audience and not spec.interests and not spec.geo:
        clarifying_questions.append(
            "No audience targeting specified. Who is the target audience for this campaign?"
        )
    
    # Check for offer/CTA
    if not spec.offer and spec.objective in ["conversions", "leads"]:
        clarifying_questions.append(
            "No offer or incentive specified for a conversion campaign. "
            "Is there a promotional offer or unique value proposition?"
        )
    
    # Calculate completeness score
    total_fields = len(REQUIRED_FIELDS["critical"]) + len(REQUIRED_FIELDS["important"])
    filled_critical = sum(1 for f in REQUIRED_FIELDS["critical"] if getattr(spec, f, None))
    filled_important = sum(1 for f in REQUIRED_FIELDS["important"] if getattr(spec, f, None))
    
    critical_weight = 0.7
    important_weight = 0.3
    
    completeness_score = (
        (filled_critical / len(REQUIRED_FIELDS["critical"])) * critical_weight * 100 +
        (filled_important / len(REQUIRED_FIELDS["important"])) * important_weight * 100
    )
    
    is_valid = len([f for f in missing_fields if f.importance == "critical"]) == 0
    
    return ValidationResult(
        is_valid=is_valid,
        completeness_score=round(completeness_score, 1),
        missing_fields=missing_fields,
        warnings=warnings,
        clarifying_questions=clarifying_questions
    )


# =============================================================================
# UTM GENERATION TOOL
# =============================================================================

def slugify(text: str) -> str:
    """Convert text to URL-safe slug format."""
    if not text:
        return ""
    
    # Convert to lowercase
    text = text.lower()
    
    # Replace spaces and special characters
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[\s_-]+', '_', text)
    text = text.strip('_')
    
    return text


def generate_utm_urls(spec: CampaignSpec, variations: List[str] = None) -> Dict[str, str]:
    """
    Generate UTM-tagged URLs for campaign tracking.
    
    Creates UTM parameters based on:
    - Channel (source)
    - Objective (medium)
    - Campaign name (campaign)
    - Optional variations (content)
    
    Returns a dictionary of variation name -> full UTM URL.
    """
    if not spec.landing_page_url:
        return {}
    
    base_url = spec.landing_page_url
    if "?" in base_url:
        base_url, existing_params = base_url.split("?", 1)
    else:
        existing_params = ""
    
    # Determine UTM source
    channel = ChannelType(spec.channel) if isinstance(spec.channel, str) else spec.channel
    utm_source = UTM_SOURCE_MAPPING.get(channel, "paid")
    
    # Determine UTM medium
    objective = ObjectiveType(spec.objective) if isinstance(spec.objective, str) else spec.objective
    utm_medium = UTM_MEDIUM_MAPPING.get(objective, "cpc")
    
    # Generate campaign name slug
    campaign_slug = slugify(spec.campaign_name or spec.brand_name or "campaign")
    
    # Add objective to campaign name
    if spec.objective:
        campaign_slug = f"{campaign_slug}_{spec.objective}"
    
    # Add date marker
    if spec.start_date:
        try:
            start_dt = datetime.strptime(spec.start_date, "%Y-%m-%d")
            date_marker = start_dt.strftime("%Y%m")
        except ValueError:
            date_marker = datetime.now().strftime("%Y%m")
    else:
        date_marker = datetime.now().strftime("%Y%m")
    campaign_slug = f"{campaign_slug}_{date_marker}"
    
    variations = variations or ["default", "a", "b"]
    utm_urls = {}
    
    for variation in variations:
        utm_params = {
            "utm_source": utm_source,
            "utm_medium": utm_medium,
            "utm_campaign": campaign_slug,
        }
        
        if variation != "default":
            utm_params["utm_content"] = f"var_{variation}"
        
        # Build URL
        query_string = urlencode(utm_params)
        if existing_params:
            query_string = f"{existing_params}&{query_string}"
        
        utm_urls[variation] = f"{base_url}?{query_string}"
    
    return utm_urls


# =============================================================================
# NAMING CONVENTION TOOL
# =============================================================================

def generate_naming_convention(spec: CampaignSpec) -> NamingConvention:
    """
    Generate standardized naming conventions for campaign components.
    
    Follows marketing industry best practices:
    - Brand_Channel_Objective_Date format
    - Consistent slugification
    - Platform-specific character limits
    """
    
    brand = slugify(spec.brand_name or "brand")
    channel = slugify(spec.channel or "channel")
    objective = slugify(spec.objective or "objective")
    date_code = datetime.now().strftime("%Y%m")
    
    # Base campaign name
    campaign_base = f"{brand}_{channel}_{objective}_{date_code}"
    
    # Get channel-specific settings
    channel_type = None
    try:
        channel_type = ChannelType(spec.channel) if isinstance(spec.channel, str) else spec.channel
    except:
        pass
    
    # Ad set naming template
    adset_template = f"{campaign_base}_[GEO]_[AUDIENCE]"
    
    # Ad naming template
    ad_template = f"{campaign_base}_[ADSET]_[CREATIVE]_[v##]"
    
    naming_rules = [
        "Use lowercase with underscores",
        "Include brand abbreviation at start",
        "Include channel identifier",
        "Include objective for context",
        "Add date code (YYYYMM) for versioning",
        "Use [GEO] placeholder for geographic targeting",
        "Use [AUDIENCE] placeholder for audience segment",
        "Use [CREATIVE] placeholder for creative version",
        "Use [v##] for version numbering (v01, v02, etc.)"
    ]
    
    return NamingConvention(
        campaign_name=campaign_base,
        adset_name_template=adset_template,
        ad_name_template=ad_template,
        naming_rules=naming_rules
    )


# =============================================================================
# CHECKLIST GENERATION TOOL
# =============================================================================

def generate_launch_checklist(spec: CampaignSpec, validation: ValidationResult) -> List[ChecklistItem]:
    """
    Generate a comprehensive pre-launch checklist based on campaign spec
    and validation results.
    
    Categories:
    - Tracking: UTM setup, pixel verification, conversion events
    - Creative: Assets, formats, copy
    - Targeting: Audience setup, exclusions, geo-targeting
    - Budget: Pacing, caps, scheduling
    - Compliance: Policies, disclosures
    """
    checklist = []
    
    # Tracking checklist items
    checklist.extend([
        ChecklistItem(
            category="tracking",
            item="UTM parameters configured and tested",
            status="complete" if spec.landing_page_url else "pending",
            assignee="analytics_team"
        ),
        ChecklistItem(
            category="tracking",
            item="Conversion pixel installed on landing page",
            status="pending",
            assignee="analytics_team"
        ),
        ChecklistItem(
            category="tracking",
            item="Conversion events defined and tested",
            status="pending",
            assignee="analytics_team"
        ),
        ChecklistItem(
            category="tracking",
            item="Google Analytics goals configured",
            status="pending",
            assignee="analytics_team"
        ),
    ])
    
    # Creative checklist items
    creative_formats = spec.creative_formats or ["1:1", "9:16", "16:9"]
    for fmt in creative_formats:
        checklist.append(ChecklistItem(
            category="creative",
            item=f"{fmt} creative assets prepared",
            status="pending",
            assignee="creative_team"
        ))
    
    checklist.extend([
        ChecklistItem(
            category="creative",
            item="Primary text/copy written",
            status="pending",
            assignee="creative_team"
        ),
        ChecklistItem(
            category="creative",
            item="Headlines prepared (3-5 variations)",
            status="pending",
            assignee="creative_team"
        ),
        ChecklistItem(
            category="creative",
            item="CTA buttons aligned with landing page",
            status="pending",
            assignee="creative_team"
        ),
        ChecklistItem(
            category="creative",
            item="Brand guidelines compliance verified",
            status="pending",
            assignee="creative_team"
        ),
    ])
    
    # Targeting checklist items
    checklist.extend([
        ChecklistItem(
            category="targeting",
            item=f"Geo-targeting configured: {', '.join(spec.geo) if spec.geo else 'TBD'}",
            status="complete" if spec.geo else "pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="targeting",
            item="Audience segments created",
            status="pending" if not spec.audience else "pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="targeting",
            item="Audience exclusions configured",
            status="pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="targeting",
            item="Lookalike/similar audiences prepared",
            status="pending",
            assignee="paid_team"
        ),
    ])
    
    # Budget checklist items
    checklist.extend([
        ChecklistItem(
            category="budget",
            item=f"Budget allocation set: {spec.budget_total or 'TBD'} {spec.budget_currency or 'USD'}",
            status="complete" if spec.budget_total else "pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="budget",
            item="Campaign pacing strategy defined",
            status="pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="budget",
            item="Budget caps and limits configured",
            status="pending",
            assignee="paid_team"
        ),
    ])
    
    # Scheduling checklist items
    checklist.extend([
        ChecklistItem(
            category="scheduling",
            item=f"Campaign schedule set: {spec.start_date or 'TBD'} to {spec.end_date or 'TBD'}",
            status="complete" if spec.start_date else "pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="scheduling",
            item="Dayparting schedule configured (if applicable)",
            status="pending",
            assignee="paid_team"
        ),
    ])
    
    # Compliance checklist items
    checklist.extend([
        ChecklistItem(
            category="compliance",
            item="Ad policy compliance verified",
            status="pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="compliance",
            item="Special category disclosures added (if required)",
            status="pending",
            assignee="paid_team"
        ),
        ChecklistItem(
            category="compliance",
            item="Landing page compliance checked",
            status="pending",
            assignee="paid_team"
        ),
    ])
    
    # Add items for missing fields
    for missing in validation.missing_fields:
        if missing.importance == "critical":
            checklist.append(ChecklistItem(
                category="brief",
                item=f"CLARIFY: {missing.suggestion}",
                status="blocked",
                assignee="client",
                notes=f"Field: {missing.field_name}"
            ))
    
    return checklist


# =============================================================================
# TASK GENERATION TOOL
# =============================================================================

def generate_tasks(spec: CampaignSpec, validation: ValidationResult) -> List[Task]:
    """
    Generate actionable tasks for each team based on the campaign brief.
    
    Tasks are assigned to:
    - paid_team: Platform setup, targeting, bidding
    - creative_team: Asset creation, copy writing
    - analytics_team: Tracking, reporting
    - client: Approvals, information requests
    """
    tasks = []
    task_counter = 1
    
    # Paid Team Tasks
    tasks.append(Task(
        task_id=f"TASK-{task_counter:03d}",
        title="Create campaign structure in ad platform",
        description=f"Set up campaign, ad sets, and initial settings in {spec.channel or 'ad platform'}. "
                   f"Objective: {spec.objective or 'TBD'}, Budget: {spec.budget_total or 'TBD'}",
        assignee="paid_team",
        priority="high",
        acceptance_criteria=[
            "Campaign created with correct objective",
            "Ad sets configured with targeting",
            "Budget allocated correctly",
            "Campaign in draft status for review"
        ]
    ))
    task_counter += 1
    
    tasks.append(Task(
        task_id=f"TASK-{task_counter:03d}",
        title="Configure audience targeting",
        description=f"Set up audience targeting including geo ({', '.join(spec.geo) if spec.geo else 'TBD'}), "
                   f"demographics, and interest targeting: {spec.audience or 'TBD'}",
        assignee="paid_team",
        priority="high",
        dependencies=[],
        acceptance_criteria=[
            "Geo-targeting matches brief",
            "Audience size is viable",
            "Exclusions configured",
            "Targeting documented"
        ]
    ))
    task_counter += 1
    
    tasks.append(Task(
        task_id=f"TASK-{task_counter:03d}",
        title="Set up conversion tracking",
        description=f"Configure conversion events for {spec.primary_kpi or 'primary KPI'} tracking",
        assignee="paid_team",
        priority="high",
        dependencies=["TASK-002"],
        acceptance_criteria=[
            "Conversion pixel fired on test",
            "Events match defined KPIs",
            "Attribution window set"
        ]
    ))
    task_counter += 1
    
    # Creative Team Tasks
    creative_count = spec.creative_count or 3
    tasks.append(Task(
        task_id=f"TASK-{task_counter:03d}",
        title=f"Create {creative_count} ad creatives",
        description=f"Design {creative_count} ad variations for {spec.channel or 'ad platform'}. "
                   f"Formats: {', '.join(spec.creative_formats) if spec.creative_formats else 'standard sizes'}. "
                   f"Offer: {spec.offer or 'TBD'}",
        assignee="creative_team",
        priority="high",
        acceptance_criteria=[
            f"{creative_count} unique creative concepts",
            "All required formats produced",
            "Copy aligns with landing page",
            "Brand guidelines followed",
            "Assets exported in correct specs"
        ]
    ))
    task_counter += 1
    
    tasks.append(Task(
        task_id=f"TASK-{task_counter:03d}",
        title="Write ad copy variations",
        description=f"Create primary text, headlines, and CTAs. "
                   f"Offer: {spec.offer or 'TBD'}, CTA: {spec.call_to_action or 'TBD'}",
        assignee="creative_team",
        priority="high",
        dependencies=[],
        acceptance_criteria=[
            "3-5 headline variations",
            "Primary text variations",
            "CTAs aligned with objective",
            "Copy reviewed for policy compliance"
        ]
    ))
    task_counter += 1
    
    # Analytics Team Tasks
    tasks.append(Task(
        task_id=f"TASK-{task_counter:03d}",
        title="Verify tracking implementation",
        description="Ensure all tracking pixels, UTM parameters, and conversion events are properly configured",
        assignee="analytics_team",
        priority="high",
        acceptance_criteria=[
            "Pixel firing verified",
            "UTM parameters tested",
            "Conversion events tracked",
            "GA integration confirmed"
        ]
    ))
    task_counter += 1
    
    tasks.append(Task(
        task_id=f"TASK-{task_counter:03d}",
        title="Set up reporting dashboard",
        description=f"Create campaign dashboard for tracking {spec.primary_kpi or 'primary KPI'} and secondary metrics",
        assignee="analytics_team",
        priority="medium",
        acceptance_criteria=[
            "Dashboard created",
            "Key metrics visible",
            "Data refresh configured",
            "Stakeholder access granted"
        ]
    ))
    task_counter += 1
    
    # Client Tasks (for missing information)
    for missing in validation.missing_fields:
        if missing.importance in ["critical", "important"]:
            tasks.append(Task(
                task_id=f"TASK-{task_counter:03d}",
                title=f"Provide {missing.field_name.replace('_', ' ')}",
                description=missing.suggestion,
                assignee="client",
                priority="urgent" if missing.importance == "critical" else "high",
                acceptance_criteria=[
                    f"Information provided for {missing.field_name}",
                    "Information validated by paid team"
                ]
            ))
            task_counter += 1
    
    return tasks


# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================

def get_channel_requirements(channel: ChannelType) -> Dict:
    """Get specific requirements for a channel."""
    return CHANNEL_SPECIFIC_REQUIREMENTS.get(channel, {})


def estimate_campaign_duration(spec: CampaignSpec) -> Optional[int]:
    """Estimate campaign duration in days."""
    if spec.start_date and spec.end_date:
        try:
            start = datetime.strptime(spec.start_date, "%Y-%m-%d")
            end = datetime.strptime(spec.end_date, "%Y-%m-%d")
            return (end - start).days
        except ValueError:
            pass
    return None


def calculate_daily_budget(spec: CampaignSpec) -> Optional[float]:
    """Calculate daily budget from total budget and duration."""
    if spec.budget_daily:
        return spec.budget_daily
    
    if spec.budget_total:
        duration = estimate_campaign_duration(spec) or 30  # Default 30 days
        return round(spec.budget_total / duration, 2)
    
    return None
