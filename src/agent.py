# campaign-launch-agent/src/agent.py
"""
Paid Media Campaign Launch Readiness Agent.

A lightweight AI agent that extracts campaign specifications from messy briefs,
validates completeness, generates tracking URLs, naming conventions, checklists,
and actionable tasks for marketing teams.

Architecture:
    Brief → Extract → Validate → Generate → Compose → Launch Pack

Built with LangGraph for stateful agent orchestration.
"""

import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Any, List, Tuple

# Load .env from project root (campaign-launch-agent/.env)
try:
    from dotenv import load_dotenv
    _env_path = Path(__file__).resolve().parents[1] / ".env"
    load_dotenv(dotenv_path=_env_path, override=False)
except Exception:
    pass

try:
    from langgraph.graph import StateGraph, START, END
    from langchain_core.messages import SystemMessage
    from langchain_openai import ChatOpenAI
except ImportError:
    StateGraph = None
    START = "START"
    END = "END"

from .schemas import (
    AgentState,
    CampaignSpec,
    ValidationResult,
    LaunchPack,
    PlanOutput,
    NamingConvention,
)
from .tools import (
    validate_campaign_spec,
    generate_utm_urls,
    generate_naming_convention,
    generate_launch_checklist,
    generate_tasks,
)

logger = logging.getLogger(__name__)

# =============================================================================
# PROMPTS
# =============================================================================

# IMPORTANT: This string is formatted with .format(...). Any literal JSON braces MUST be escaped.
EXTRACT_SYSTEM_PROMPT = """You are a Campaign Specification Extractor for a marketing agency.

Your task is to extract structured campaign information from unstructured brief text.
Extract ONLY what is explicitly stated in the brief. Do not guess or infer values.

## Extraction Rules:
1. If a field is not mentioned, leave it as null
2. For channel, normalize to: meta, google, tiktok, linkedin, twitter, pinterest, snapchat, reddit
3. For objective, normalize to: awareness, traffic, engagement, leads, app_installs, video_views, conversions, catalog_sales, store_traffic
4. For dates, use YYYY-MM-DD format
5. For budget, extract numeric values and currency separately
6. For geo, extract country codes or names as a list
7. For creative_formats, standardize to aspect ratios: 1:1, 9:16, 16:9, 4:3

## Required Fields to Extract:
- channel
- objective
- brand_name
- campaign_name
- geo
- budget_total or budget_daily (and budget_currency if present)
- start_date (and end_date if present)
- landing_page_url
- primary_kpi

## Output Format:
Return a JSON object matching the CampaignSpec schema.
Return ONLY valid JSON, no markdown formatting, no code blocks, no extra text.

Example output:
{{"channel":"meta","objective":"leads","brand_name":"ExampleBrand","campaign_name":"Q1 Lead Gen","geo":["US","CA"],"budget_total":50000,"budget_daily":1500,"budget_currency":"USD","start_date":"2024-02-01","end_date":"2024-03-31","landing_page_url":"https://example.com/demo","offer":"Free trial","call_to_action":"Start Trial","creative_formats":["1:1","9:16","16:9"],"creative_count":6,"primary_kpi":"Cost Per Lead","secondary_kpis":["Lead quality score"],"target_cpa":50}}

Brief to process:
{brief}

Previous extraction context (if any):
{context}

Return ONLY valid JSON.
"""

PLAN_SYSTEM_PROMPT = """You are a Campaign Launch Planner for a marketing agency.

Based on the extracted campaign specification and validation results, determine the next action.

Return ONLY valid JSON:
{{"action":"validate|generate|compose|end","justification":"...","node_communication":"..."}}
"""

COMPOSE_SYSTEM_PROMPT = """You are a Launch Pack Composer for a marketing agency.

Create a comprehensive, human-readable launch pack document from the processed campaign data.

Campaign Spec:
{spec}

Validation Results:
{validation}

UTM URLs:
{utm_urls}

Naming Convention:
{naming}

Checklist:
{checklist}

Tasks:
{tasks}

Create a professional, clear launch pack document.
"""


# =============================================================================
# PROVIDER COMPATIBILITY + HELPERS
# =============================================================================

def _supports_structured_output(base_url: Optional[str], model: str) -> bool:
    """
    Some OpenRouter providers (including StepFun/step-*) often fail with structured output.
    If unsure, prefer manual JSON parsing.
    """
    if not base_url:
        return True
    if "openrouter.ai" in base_url:
        m = (model or "").lower()
        # conservative deny-list
        return not any(x in m for x in ["stepfun", "step-"])
    return True


def _parse_json_from_response(content: str) -> dict:
    if not content:
        return {}
    content = content.strip()

    # direct parse
    try:
        return json.loads(content)
    except Exception:
        pass

    # parse from fenced block
    code_block_pattern = r"```(?:json)?\s*\n?([\s\S]*?)\n?```"
    for match in re.findall(code_block_pattern, content):
        try:
            return json.loads(match.strip())
        except Exception:
            continue

    # parse first {...} span
    try:
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(content[start:end + 1])
    except Exception:
        pass

    return {}


def _normalize_spec_dict(d: dict) -> dict:
    """
    Defensive normalization in case the model returns slightly different keys.
    """
    if not isinstance(d, dict):
        return {}

    out = dict(d)

    # common key aliases
    if "platform" in out and "channel" not in out:
        out["channel"] = out.pop("platform")
    if "client" in out and "brand_name" not in out:
        out["brand_name"] = out.pop("client")
    if "brand" in out and "brand_name" not in out:
        out["brand_name"] = out.pop("brand")
    if "campaign" in out and "campaign_name" not in out:
        out["campaign_name"] = out.pop("campaign")
    if "landing_page" in out and "landing_page_url" not in out:
        out["landing_page_url"] = out.pop("landing_page")
    if "landing_page" in out and "landing_page_url" not in out:
        out["landing_page_url"] = out.pop("landing_page")

    # normalize some values if model returns "Meta" etc.
    ch = out.get("channel")
    if isinstance(ch, str):
        chl = ch.lower()
        if "facebook" in chl or "instagram" in chl or "meta" in chl:
            out["channel"] = "meta"

    obj = out.get("objective")
    if isinstance(obj, str):
        o = obj.lower()
        if "lead" in o:
            out["objective"] = "leads"
        elif "purchase" in o or "sale" in o or "conversion" in o:
            out["objective"] = "conversions"
        elif "traffic" in o or "click" in o:
            out["objective"] = "traffic"

    # geo normalization: allow "US and Canada" style string
    geo = out.get("geo")
    if isinstance(geo, str):
        out["geo"] = _geo_to_codes(geo)

    return out


def _geo_to_codes(s: str) -> List[str]:
    """
    Normalize geo from free text to simple codes.
    """
    s = (s or "").lower()
    codes: List[str] = []
    mapping: List[Tuple[str, List[str]]] = [
        ("US", ["us", "usa", "united states", "america"]),
        ("CA", ["canada", "ca"]),
        ("UK", ["uk", "united kingdom", "britain", "england"]),
        ("AU", ["australia", "au"]),
        ("DE", ["germany", "de"]),
        ("FR", ["france", "fr"]),
    ]
    for code, keys in mapping:
        if any(k in s for k in keys):
            codes.append(code)
    # try splitting when not matched
    if not codes:
        parts = re.split(r"[,/]| and ", s)
        parts = [p.strip() for p in parts if p.strip()]
        # keep raw names if we can't map
        codes = parts[:10]
    return codes


def _get_state_val(state: Any, key: str, default=None):
    if isinstance(state, dict):
        return state.get(key, default)
    return getattr(state, key, default)


# =============================================================================
# AGENT CLASS
# =============================================================================

class CampaignLaunchAgent:
    def __init__(self, api_key: Optional[str] = None, model: str = "gpt-4o-mini"):
        env_api_key = os.getenv("OPENAI_API_KEY", "").strip()
        env_model = os.getenv("OPENAI_MODEL", "").strip()
        env_base_url = os.getenv("OPENAI_API_BASE", "").strip()

        self.api_key = (api_key or env_api_key) or None
        self.model = env_model if (model == "gpt-4o-mini" and env_model) else model
        self.base_url = env_base_url or None

        self._supports_structured_output = _supports_structured_output(self.base_url, self.model)

        default_headers = {}
        if self.base_url and "openrouter.ai" in self.base_url:
            ref = os.getenv("OPENROUTER_REFERRER", "").strip()
            title = os.getenv("OPENROUTER_TITLE", "NoGood Interview Task").strip()
            if ref:
                default_headers["HTTP-Referer"] = ref
            if title:
                default_headers["X-Title"] = title

        if StateGraph and self.api_key:
            llm_kwargs = {
                "model": self.model,
                "temperature": 0.1,
                "api_key": self.api_key,
            }

            if self.base_url:
                try:
                    self.llm = ChatOpenAI(
                        **llm_kwargs,
                        base_url=self.base_url,
                        default_headers=default_headers or None
                    )
                except TypeError:
                    self.llm = ChatOpenAI(
                        **llm_kwargs,
                        openai_api_base=self.base_url,
                        default_headers=default_headers or None
                    )
            else:
                self.llm = ChatOpenAI(**llm_kwargs)

            # Structured output only when likely supported; otherwise do manual JSON parsing.
            if self._supports_structured_output:
                self.extract_llm = self.llm.with_structured_output(CampaignSpec)
                self.plan_llm = self.llm.with_structured_output(PlanOutput)
            else:
                self.extract_llm = self.llm
                self.plan_llm = self.llm
        else:
            self.llm = None
            self.extract_llm = None
            self.plan_llm = None

        self._build_graph()

    def _build_graph(self):
        if not StateGraph:
            logger.warning("LangGraph not available, using fallback execution")
            self.graph = None
            return

        graph = StateGraph(AgentState)
        graph.add_node("extract", self._extract_node)
        graph.add_node("validate", self._validate_node)
        graph.add_node("generate", self._generate_node)
        graph.add_node("compose", self._compose_node)

        graph.add_edge(START, "extract")
        graph.add_conditional_edges("extract", self._route_from_extract)
        graph.add_conditional_edges("validate", self._route_from_validate)
        graph.add_conditional_edges("generate", self._route_from_generate)
        graph.add_edge("compose", END)

        self.graph = graph.compile()

    # =========================================================================
    # NODES
    # =========================================================================

    async def _extract_node(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Extract node: Parsing campaign brief")
        state.status = "Extracting campaign specification..."
        state.node_history = state.node_history + ["extract"]

        if self.extract_llm:
            try:
                messages = [SystemMessage(content=EXTRACT_SYSTEM_PROMPT.format(
                    brief=state.input_brief,
                    context=json.dumps(state.campaign_spec.model_dump() if state.campaign_spec else {})
                ))]

                response = await self.extract_llm.ainvoke(messages)

                if self._supports_structured_output:
                    spec = response  # CampaignSpec
                else:
                    content = response.content if hasattr(response, "content") else str(response)
                    spec_dict = _parse_json_from_response(content)
                    spec_dict = _normalize_spec_dict(spec_dict)

                    if not spec_dict:
                        raise ValueError("Failed to extract JSON from LLM response")

                    spec = CampaignSpec(**spec_dict)

                state.campaign_spec = spec
                state.action = "validate"
                state.error = None
                logger.info(f"Extracted spec: {spec.model_dump()}")

            except Exception as e:
                # This log is fine, but we should not poison routing if we fallback successfully.
                logger.error(f"Extraction error: {e}")

                state.campaign_spec = self._fallback_extract(state.input_brief)
                state.action = "validate"
                state.error = None
        else:
            state.campaign_spec = self._fallback_extract(state.input_brief)
            state.action = "validate"
            state.error = None

        return state.model_dump()

    async def _validate_node(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Validate node: Checking specification completeness")
        state.status = "Validating campaign specification..."
        state.node_history = state.node_history + ["validate"]

        if state.campaign_spec:
            validation = validate_campaign_spec(state.campaign_spec)
            state.validation_result = validation
            state.action = "generate"
            state.error = None
            logger.info(f"Validation complete: {validation.completeness_score}% complete")
        else:
            state.action = "end"
            state.error = "No campaign spec to validate"

        return state.model_dump()

    async def _generate_node(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Generate node: Creating campaign assets")
        state.status = "Generating campaign assets..."
        state.node_history = state.node_history + ["generate"]

        if state.campaign_spec:
            state.utm_urls = generate_utm_urls(state.campaign_spec)
            state.naming_convention = generate_naming_convention(state.campaign_spec)
            state.checklist = generate_launch_checklist(
                state.campaign_spec,
                state.validation_result or ValidationResult(is_valid=False, completeness_score=0)
            )
            state.tasks = generate_tasks(
                state.campaign_spec,
                state.validation_result or ValidationResult(is_valid=False, completeness_score=0)
            )
            state.action = "compose"
            state.error = None
        else:
            state.action = "end"
            state.error = "No campaign spec for generation"

        return state.model_dump()

    async def _compose_node(self, state: AgentState) -> Dict[str, Any]:
        logger.info("Compose node: Assembling launch pack")
        state.status = "Composing launch pack..."
        state.node_history = state.node_history + ["compose"]

        if state.campaign_spec:
            ready_for_launch = (
                state.validation_result and
                state.validation_result.is_valid and
                len([t for t in state.tasks if t.assignee == "client" and t.priority == "urgent"]) == 0
            )

            blockers: List[str] = []
            if state.validation_result:
                blockers = [f.field_name for f in state.validation_result.missing_fields if f.importance == "critical"]

            recommendations: List[str] = []
            if not ready_for_launch:
                recommendations.append("Resolve missing critical fields before launch")
            recommendations.extend([
                "Review generated UTMs with analytics team",
                "Validate creative specs match platform requirements",
                "Confirm budget allocation with stakeholders",
            ])

            state.launch_pack = LaunchPack(
                campaign_spec=state.campaign_spec,
                validation=state.validation_result or ValidationResult(is_valid=False, completeness_score=0),
                utm_urls=state.utm_urls,
                naming_convention=state.naming_convention or NamingConvention(
                    campaign_name="pending",
                    adset_name_template="pending",
                    ad_name_template="pending",
                ),
                launch_checklist=state.checklist,
                tasks=state.tasks,
                ready_for_launch=ready_for_launch,
                launch_blockers=blockers,
                recommended_next_steps=recommendations,
                generated_at=datetime.now().isoformat(),
            )

            state.action = "end"
            state.error = None
            state.status = "Launch pack ready!"
        else:
            state.action = "end"
            state.error = "No campaign spec to compose"

        return state.model_dump()

    # =========================================================================
    # ROUTING
    # =========================================================================

    def _route_from_extract(self, state: Any) -> str:
        error = _get_state_val(state, "error")
        spec = _get_state_val(state, "campaign_spec")
        # spec from model_dump() is a dict (possibly empty) or None
        has_spec = spec is not None and (not isinstance(spec, dict) or bool(spec.get("channel") or spec.get("objective") or spec.get("brand_name")))
        if error and not has_spec:
            return END
        return "validate"

    def _route_from_validate(self, state: Any) -> str:
        error = _get_state_val(state, "error")
        spec = _get_state_val(state, "campaign_spec")
        has_spec = spec is not None and (not isinstance(spec, dict) or bool(spec.get("channel") or spec.get("objective") or spec.get("brand_name")))
        if error and not has_spec:
            return END
        return "generate"

    def _route_from_generate(self, state: Any) -> str:
        error = _get_state_val(state, "error")
        spec = _get_state_val(state, "campaign_spec")
        has_spec = spec is not None and (not isinstance(spec, dict) or bool(spec.get("channel") or spec.get("objective") or spec.get("brand_name")))
        if error and not has_spec:
            return END
        return "compose"

    # =========================================================================
    # EXECUTION
    # =========================================================================

    async def run(self, brief: str) -> LaunchPack:
        logger.info(f"Starting agent execution for brief: {brief[:100]}...")

        initial_state = AgentState(
            input_brief=brief,
            action="extract",
            status="Starting...",
        )

        if self.graph:
            final_state = None
            async for event in self.graph.astream(initial_state.model_dump()):
                node_name = list(event.keys())[0]
                if node_name == "__end__":
                    break
                final_state = AgentState(**event[node_name])

            if final_state is None or final_state.launch_pack is None:
                raise RuntimeError("Agent completed but no launch pack was produced")

            return final_state.launch_pack

        return await self._fallback_run(brief)

    async def _fallback_run(self, brief: str) -> LaunchPack:
        state = AgentState(input_brief=brief, action="extract", status="Starting...")

        state = AgentState(**await self._extract_node(state))
        state = AgentState(**await self._validate_node(state))
        state = AgentState(**await self._generate_node(state))
        state = AgentState(**await self._compose_node(state))

        if state.error:
            raise ValueError(state.error)
        return state.launch_pack

    # =========================================================================
    # STRONGER FALLBACK EXTRACTION (so you don’t get $1 budgets from “Q1”)
    # =========================================================================

    def _fallback_extract(self, brief: str) -> CampaignSpec:
        """
        Deterministic parsing that prioritizes explicit labeled lines (Budget:, Platform:, etc.)
        and avoids accidental matches like "Q1" → budget_total=1.
        """
        spec = CampaignSpec()
        text = brief or ""
        lower = text.lower()

        def grab_line(prefixes: List[str]) -> Optional[str]:
            for p in prefixes:
                m = re.search(rf"^{re.escape(p)}\s*[:\-]\s*(.+)$", text, flags=re.I | re.M)
                if m:
                    return m.group(1).strip()
            return None

        # Client/Brand
        client = grab_line(["Client", "Brand", "Advertiser"])
        if client:
            spec.brand_name = client.strip()

        # Campaign name
        camp = grab_line(["Campaign Name", "Campaign"])
        if camp:
            spec.campaign_name = camp.strip()

        # Channel/platform
        platform = grab_line(["Platform", "Channel"])
        if platform:
            pl = platform.lower()
            if "meta" in pl or "facebook" in pl or "instagram" in pl:
                spec.channel = "meta"
            elif "google" in pl or "youtube" in pl:
                spec.channel = "google"
            elif "tiktok" in pl:
                spec.channel = "tiktok"
            elif "linkedin" in pl:
                spec.channel = "linkedin"
            elif "twitter" in pl or "x" == pl.strip():
                spec.channel = "twitter"
            elif "pinterest" in pl:
                spec.channel = "pinterest"

        # Objective
        obj = grab_line(["Objective"])
        if obj:
            ol = obj.lower()
            if "lead" in ol:
                spec.objective = "leads"
            elif "conversion" in ol or "purchase" in ol or "sale" in ol:
                spec.objective = "conversions"
            elif "traffic" in ol or "click" in ol:
                spec.objective = "traffic"
            elif "awareness" in ol or "reach" in ol:
                spec.objective = "awareness"

        # Budget total (strictly from Budget: line)
        budget_line = grab_line(["Budget", "Total Budget"])
        if budget_line:
            spec.budget_total, spec.budget_currency = self._parse_money(budget_line)

        # Budget daily (strictly from Daily Budget: line)
        daily_line = grab_line(["Daily Budget"])
        if daily_line:
            spec.budget_daily, _cur = self._parse_money(daily_line)
            if not spec.budget_currency and _cur:
                spec.budget_currency = _cur

        # Dates
        start = grab_line(["Start Date"])
        end = grab_line(["End Date"])
        if start:
            spec.start_date = self._normalize_date(start)
        if end:
            spec.end_date = self._normalize_date(end)

        # Landing page
        lp = grab_line(["Landing page", "Landing Page", "URL"])
        if lp:
            url_match = re.search(r"(https?://[^\s<>\n]+)", lp)
            if url_match:
                spec.landing_page_url = url_match.group(1).rstrip(".,;:")

        # Geo
        geo = grab_line(["Target Geo", "Geo", "Geographic", "Geography"])
        if geo:
            spec.geo = _geo_to_codes(geo)

        # Audience
        aud = grab_line(["Target Audience", "Audience", "Target"])
        if aud:
            spec.audience = aud.strip()

        # Offer + CTA
        offer = grab_line(["Offer"])
        if offer:
            spec.offer = offer.strip()
        cta = grab_line(["CTA", "Call to Action"])
        if cta:
            spec.call_to_action = cta.strip().strip('"').strip("'")

        # KPI
        kpi = grab_line(["Primary KPI", "KPI"])
        if kpi:
            spec.primary_kpi, spec.target_cpa = self._parse_kpi_and_target(kpi)

        # Secondary KPIs (bullets after "Secondary KPIs:")
        sec_start = re.search(r"^Secondary KPIs\s*[:\-]\s*$", text, flags=re.I | re.M)
        if sec_start:
            after = text[sec_start.end():]
            bullets = re.findall(r"^\s*[-•]\s*(.+)$", after, flags=re.M)
            spec.secondary_kpis = [b.strip() for b in bullets[:10]]

        # Creative formats/count (parse lines like "- 1:1 feed ads (3 variations)")
        formats = []
        count = 0
        for m in re.finditer(r"(\d+\s*:\s*\d+)[^\n]*?(?:\((\d+)\s*(?:variations|variation)\))?", text, flags=re.I):
            fmt = m.group(1).replace(" ", "")
            if fmt in ["1:1", "9:16", "16:9", "4:3"] and fmt not in formats:
                formats.append(fmt)
            if m.group(2):
                try:
                    count += int(m.group(2))
                except Exception:
                    pass
        if formats:
            spec.creative_formats = formats
        if count > 0:
            spec.creative_count = count

        return spec

    def _parse_money(self, s: str) -> Tuple[Optional[float], Optional[str]]:
        """
        Parse money like "$50,000 USD", "50k", "$1,500", "10k" safely.
        """
        if not s:
            return None, None
        cur = None
        sl = s.lower()
        if "usd" in sl or "$" in sl:
            cur = "USD"
        elif "eur" in sl or "€" in sl:
            cur = "EUR"
        elif "gbp" in sl or "£" in sl:
            cur = "GBP"

        m = re.search(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(k|thousand)?", s, flags=re.I)
        if not m:
            return None, cur

        num = float(m.group(1).replace(",", ""))
        mult = m.group(2)
        if mult and mult.lower() in ["k", "thousand"]:
            num *= 1000.0
        return num, cur

    def _normalize_date(self, s: str) -> Optional[str]:
        s = (s or "").strip()
        # Already YYYY-MM-DD
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
        if m:
            return m.group(0)
        # Try YYYY/MM/DD
        m = re.search(r"(\d{4})/(\d{2})/(\d{2})", s)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        return None

    def _parse_kpi_and_target(self, s: str) -> Tuple[Optional[str], Optional[float]]:
        """
        "Cost Per Lead under $50" -> ("Cost Per Lead", 50)
        """
        if not s:
            return None, None
        sl = s.lower()

        kpi = None
        if "cpl" in sl or "cost per lead" in sl:
            kpi = "Cost Per Lead"
        elif "cpa" in sl or "cost per acquisition" in sl:
            kpi = "Cost Per Acquisition"
        elif "roas" in sl:
            kpi = "Return on Ad Spend"
        elif "ctr" in sl:
            kpi = "Click-Through Rate"
        elif "cpc" in sl:
            kpi = "Cost Per Click"
        elif "cpp" in sl or "cost per purchase" in sl:
            kpi = "Cost Per Purchase"

        # try extract target money
        target = None
        tm = re.search(r"\$?\s*(\d+(?:\.\d+)?)", s)
        if tm and (("under" in sl) or ("<" in sl) or ("below" in sl)):
            try:
                target = float(tm.group(1))
            except Exception:
                pass

        return kpi or s.strip(), target

    def run_sync(self, brief: str) -> LaunchPack:
        import asyncio
        return asyncio.run(self.run(brief))


# =============================================================================
# MARKDOWN FORMATTER (kept compatible with app.py import)
# =============================================================================

def format_launch_pack_markdown(pack: LaunchPack) -> str:
    lines = [
        "# Campaign Launch Pack",
        "",
        f"**Generated:** {pack.generated_at}",
        f"**Agent Version:** {pack.agent_version}",
        "",
        "---",
        "",
        "## 1. Campaign Overview",
        "",
        "### Extracted Specification",
        "",
        f"- **Channel:** {pack.campaign_spec.channel or 'Not specified'}",
        f"- **Objective:** {pack.campaign_spec.objective or 'Not specified'}",
        f"- **Brand:** {pack.campaign_spec.brand_name or 'Not specified'}",
        f"- **Campaign Name:** {pack.campaign_spec.campaign_name or 'Not specified'}",
        f"- **Budget:** {pack.campaign_spec.budget_total or 'Not specified'} {pack.campaign_spec.budget_currency or 'USD'}",
        f"- **Start Date:** {pack.campaign_spec.start_date or 'Not specified'}",
        f"- **End Date:** {pack.campaign_spec.end_date or 'Not specified'}",
        f"- **Landing Page:** {pack.campaign_spec.landing_page_url or 'Not specified'}",
        f"- **Target Geo:** {', '.join(pack.campaign_spec.geo) if pack.campaign_spec.geo else 'Not specified'}",
        f"- **Primary KPI:** {pack.campaign_spec.primary_kpi or 'Not specified'}",
        "",
        "---",
        "",
        "## 2. Validation Status",
        "",
        f"**Completeness Score:** {pack.validation.completeness_score}%",
        f"**Ready for Launch:** {'Yes' if pack.ready_for_launch else 'No'}",
        "",
    ]

    if pack.validation.missing_fields:
        lines.extend(["### Missing Fields", ""])
        for field in pack.validation.missing_fields:
            lines.append(f"- **{field.field_name}** ({field.importance}): {field.suggestion}")
        lines.append("")

    if pack.validation.warnings:
        lines.extend(["### Warnings", ""])
        for warning in pack.validation.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    if pack.validation.clarifying_questions:
        lines.extend(["### Clarifying Questions", ""])
        for q in pack.validation.clarifying_questions:
            lines.append(f"- {q}")
        lines.append("")

    lines.extend(["---", "", "## 3. Tracking Setup", "", "### UTM URLs", ""])
    for variation, url in pack.utm_urls.items():
        lines.append(f"- **{variation}:** `{url}`")

    lines.extend([
        "",
        "### Naming Convention",
        "",
        f"- **Campaign:** `{pack.naming_convention.campaign_name}`",
        f"- **Ad Set Template:** `{pack.naming_convention.adset_name_template}`",
        f"- **Ad Template:** `{pack.naming_convention.ad_name_template}`",
        "",
        "---",
        "",
        "## 4. Launch Checklist",
        ""
    ])

    categories: Dict[str, list] = {}
    for item in pack.launch_checklist:
        categories.setdefault(item.category, []).append(item)

    for category, items in categories.items():
        lines.append(f"### {category.title()}")
        lines.append("")
        for item in items:
            status_emoji = {"complete": "✅", "pending": "⏳", "blocked": "🚫", "not_applicable": "➖"}
            lines.append(f"- {status_emoji.get(item.status, '❓')} {item.item} _({item.assignee or 'unassigned'})_")
        lines.append("")

    lines.extend(["---", "", "## 5. Action Items", ""])
    for task in pack.tasks:
        priority_emoji = {"low": "🔵", "medium": "🟡", "high": "🟠", "urgent": "🔴"}
        lines.append(f"### {task.task_id}: {task.title}")
        lines.append("")
        lines.append(f"**Priority:** {priority_emoji.get(task.priority, '⚪')} {task.priority}")
        lines.append(f"**Assignee:** {task.assignee}")
        lines.append("")
        lines.append(task.description)
        lines.append("")
        if task.acceptance_criteria:
            lines.append("**Acceptance Criteria:**")
            for criteria in task.acceptance_criteria:
                lines.append(f"- {criteria}")
            lines.append("")

    lines.extend([
        "---",
        "",
        "## 6. Launch Readiness Assessment",
        "",
        f"### Ready for Launch: {'✅ YES' if pack.ready_for_launch else '❌ NO'}",
        ""
    ])

    if pack.launch_blockers:
        lines.append("### Blockers")
        for blocker in pack.launch_blockers:
            lines.append(f"- {blocker}")
        lines.append("")

    lines.extend(["### Recommended Next Steps", ""])
    for step in pack.recommended_next_steps:
        lines.append(f"1. {step}")

    return "\n".join(lines)