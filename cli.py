"""
Campaign Launch Readiness Agent - CLI Interface.

This is the renamed CLI version of the agent runner.
Previously named: run_agent.py
Renamed to: cli.py

A command-line interface for running the Campaign Launch Readiness Agent.
Demonstrates the agent working with fallback extraction (no LLM required)
or with LLM-based extraction when OpenAI API is available.
"""

import sys
import json
import os
import argparse

# Add src to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from datetime import datetime
from src.schemas import (
    CampaignSpec, ValidationResult, MissingField, LaunchPack,
    NamingConvention, ChecklistItem, Task, ChannelType, ObjectiveType
)
from src.tools import (
    validate_campaign_spec, generate_utm_urls,
    generate_naming_convention, generate_launch_checklist,
    generate_tasks
)
from src.agent import CampaignLaunchAgent


def run_agent(brief: str, use_llm: bool = True) -> LaunchPack:
    """Run the agent pipeline on a brief."""
    print("=" * 60)
    print("CAMPAIGN LAUNCH READINESS AGENT")
    print("=" * 60)
    
    # Step 1: Extract
    print("\n[1/4] Extracting campaign specification...")
    
    if use_llm:
        try:
            import asyncio
            
            agent = CampaignLaunchAgent()
            
            # Try LLM extraction first
            if agent.llm:
                print("  Using LLM-based extraction...")
                try:
                    launch_pack = asyncio.run(agent.run(brief))
                    
                    # Log all steps from the launch pack
                    spec = launch_pack.campaign_spec
                    print(f"  • Channel: {spec.channel or 'NOT FOUND'}")
                    print(f"  • Objective: {spec.objective or 'NOT FOUND'}")
                    if spec.budget_total:
                        print(f"  • Budget: ${spec.budget_total:,.0f} {spec.budget_currency or 'USD'}")
                    else:
                        print("  • Budget: NOT FOUND")
                    print(f"  • Geo: {', '.join(spec.geo) if spec.geo else 'NOT FOUND'}")
                    print(f"  • Landing Page: {spec.landing_page_url or 'NOT FOUND'}")
                    print(f"  • Primary KPI: {spec.primary_kpi or 'NOT FOUND'}")
                    
                    # Step 2: Validate
                    print("\n[2/4] Validating specification...")
                    validation = launch_pack.validation
                    print(f"  • Completeness: {validation.completeness_score}%")
                    print(f"  • Ready for launch: {'YES' if validation.is_valid else 'NO'}")
                    if validation.missing_fields:
                        print(f"  • Missing fields: {len(validation.missing_fields)}")
                        for f in validation.missing_fields[:5]:
                            print(f"    - {f.field_name} ({f.importance})")
                    if validation.warnings:
                        print(f"  • Warnings: {len(validation.warnings)}")
                        for w in validation.warnings[:3]:
                            print(f"    - {w}")
                    
                    # Step 3: Generate
                    print("\n[3/4] Generating campaign assets...")
                    print(f"  • Generated {len(launch_pack.utm_urls)} UTM URLs")
                    print(f"  • Generated naming convention: {launch_pack.naming_convention.campaign_name}")
                    print(f"  • Generated {len(launch_pack.launch_checklist)} checklist items")
                    print(f"  • Generated {len(launch_pack.tasks)} tasks")
                    
                    # Step 4: Compose
                    print("\n[4/4] Composing launch pack...")
                    print(f"  • Launch pack generated successfully!")
                    print(f"  • Status: {'READY FOR LAUNCH' if launch_pack.ready_for_launch else 'NEEDS ATTENTION'}")
                    if launch_pack.launch_blockers:
                        print(f"  • Blockers: {len(launch_pack.launch_blockers)}")
                        for b in launch_pack.launch_blockers:
                            print(f"    - {b}")
                    
                    return launch_pack
                except Exception as e:
                    print(f"  LLM extraction failed: {e}")
                    print("  Falling back to regex extraction...")
            else:
                print("  No LLM available, using regex extraction...")
        except Exception as e:
            print(f"  Could not initialize LLM agent: {e}")
            print("  Using regex extraction...")
    
    # Fallback to regex extraction using the agent's fallback extractor
    # (single source of truth — no duplicate extraction logic)
    fallback_agent = CampaignLaunchAgent.__new__(CampaignLaunchAgent)
    spec = fallback_agent._fallback_extract(brief)
    print(f"  • Channel: {spec.channel or 'NOT FOUND'}")
    print(f"  • Objective: {spec.objective or 'NOT FOUND'}")
    print(f"  • Budget: ${spec.budget_total:,.0f} {spec.budget_currency or 'USD'}" if spec.budget_total else "  • Budget: NOT FOUND")
    print(f"  • Geo: {', '.join(spec.geo) if spec.geo else 'NOT FOUND'}")
    print(f"  • Landing Page: {spec.landing_page_url or 'NOT FOUND'}")
    print(f"  • Primary KPI: {spec.primary_kpi or 'NOT FOUND'}")
    
    # Step 2: Validate
    print("\n[2/4] Validating specification...")
    validation = validate_campaign_spec(spec)
    print(f"  • Completeness: {validation.completeness_score}%")
    print(f"  • Ready for launch: {'YES' if validation.is_valid else 'NO'}")
    if validation.missing_fields:
        print(f"  • Missing fields: {len(validation.missing_fields)}")
        for f in validation.missing_fields[:3]:
            print(f"    - {f.field_name} ({f.importance})")
    
    # Step 3: Generate
    print("\n[3/4] Generating campaign assets...")
    utm_urls = generate_utm_urls(spec)
    naming = generate_naming_convention(spec)
    checklist = generate_launch_checklist(spec, validation)
    tasks = generate_tasks(spec, validation)
    print(f"  • Generated {len(utm_urls)} UTM URLs")
    print(f"  • Generated naming convention: {naming.campaign_name}")
    print(f"  • Generated {len(checklist)} checklist items")
    print(f"  • Generated {len(tasks)} tasks")
    
    # Step 4: Compose
    print("\n[4/4] Composing launch pack...")
    ready_for_launch = validation.is_valid and len([f for f in validation.missing_fields if f.importance == "critical"]) == 0
    blockers = [f.field_name for f in validation.missing_fields if f.importance == "critical"]
    
    launch_pack = LaunchPack(
        campaign_spec=spec,
        validation=validation,
        utm_urls=utm_urls,
        naming_convention=naming,
        launch_checklist=checklist,
        tasks=tasks,
        ready_for_launch=ready_for_launch,
        launch_blockers=blockers,
        recommended_next_steps=[
            "Review generated UTMs with analytics team",
            "Validate creative specs match platform requirements",
            "Resolve missing critical fields before launch"
        ] if not ready_for_launch else [
            "Final review with stakeholders",
            "Submit for client approval",
            "Schedule launch"
        ],
        generated_at=datetime.now().isoformat()
    )
    
    print(f"  • Launch pack ready!")
    print(f"  • Status: {'READY FOR LAUNCH' if ready_for_launch else 'BLOCKED - NEEDS ATTENTION'}")
    
    return launch_pack


def format_markdown(pack: LaunchPack) -> str:
    """Format launch pack as Markdown."""
    lines = [
        "# Campaign Launch Pack",
        "",
        f"**Generated:** {pack.generated_at}",
        f"**Status:** {'READY FOR LAUNCH' if pack.ready_for_launch else 'NEEDS ATTENTION'}",
        "",
        "---",
        "",
        "## 1. Campaign Specification",
        "",
        "| Field | Value |",
        "|-------|-------|",
        f"| Channel | {pack.campaign_spec.channel or 'Not specified'} |",
        f"| Objective | {pack.campaign_spec.objective or 'Not specified'} |",
        f"| Brand | {pack.campaign_spec.brand_name or 'Not specified'} |",
        f"| Budget | ${pack.campaign_spec.budget_total:,.0f} {pack.campaign_spec.budget_currency or 'USD'}" if pack.campaign_spec.budget_total else "| Budget | Not specified |",
        f"| Start Date | {pack.campaign_spec.start_date or 'Not specified'} |",
        f"| End Date | {pack.campaign_spec.end_date or 'Not specified'} |",
        f"| Landing Page | {pack.campaign_spec.landing_page_url or 'Not specified'} |",
        f"| Target Geo | {', '.join(pack.campaign_spec.geo) if pack.campaign_spec.geo else 'Not specified'} |",
        f"| Primary KPI | {pack.campaign_spec.primary_kpi or 'Not specified'} |",
        "",
        "---",
        "",
        "## 2. Validation Results",
        "",
        f"**Completeness Score:** {pack.validation.completeness_score}%",
        "",
    ]
    
    if pack.validation.missing_fields:
        lines.extend([
            "### Missing Fields",
            "",
            "| Field | Importance | Suggestion |",
            "|-------|------------|------------|"
        ])
        for f in pack.validation.missing_fields:
            suggestion = f.suggestion[:50] + "..." if len(f.suggestion) > 50 else f.suggestion
            lines.append(f"| {f.field_name} | {f.importance} | {suggestion} |")
        lines.append("")
    
    if pack.validation.warnings:
        lines.extend([
            "### Warnings",
            ""
        ])
        for w in pack.validation.warnings:
            lines.append(f"- {w}")
        lines.append("")
    
    lines.extend([
        "---",
        "",
        "## 3. UTM Tracking URLs",
        ""
    ])
    
    if pack.utm_urls:
        for var, url in pack.utm_urls.items():
            lines.append(f"**{var}:** `{url}`")
            lines.append("")
    else:
        lines.append("No UTM URLs generated (missing landing page URL).")
        lines.append("")
    
    lines.extend([
        "---",
        "",
        "## 4. Naming Convention",
        "",
        f"- **Campaign:** `{pack.naming_convention.campaign_name}`",
        f"- **Ad Set:** `{pack.naming_convention.adset_name_template}`",
        f"- **Ad:** `{pack.naming_convention.ad_name_template}`",
        "",
        "---",
        "",
        "## 5. Launch Checklist",
        ""
    ])
    
    # Group by category
    categories = {}
    for item in pack.launch_checklist:
        if item.category not in categories:
            categories[item.category] = []
        categories[item.category].append(item)
    
    for cat, items in categories.items():
        lines.append(f"### {cat.title()}")
        lines.append("")
        for item in items:
            status = {"complete": "✅", "pending": "⏳", "blocked": "🚫"}.get(item.status, "❓")
            assignee = item.assignee or "unassigned"
            lines.append(f"- {status} {item.item} _({assignee})_")
        lines.append("")
    
    lines.extend([
        "---",
        "",
        "## 6. Action Tasks",
        ""
    ])
    
    for task in pack.tasks:
        priority = {"low": "🔵", "medium": "🟡", "high": "🟠", "urgent": "🔴"}.get(task.priority, "⚪")
        lines.append(f"### {priority} {task.task_id}: {task.title}")
        lines.append(f"**Assignee:** {task.assignee}")
        lines.append("")
        lines.append(task.description)
        lines.append("")
        if task.acceptance_criteria:
            lines.append("**Acceptance Criteria:**")
            for c in task.acceptance_criteria:
                lines.append(f"- {c}")
            lines.append("")
    
    lines.extend([
        "---",
        "",
        "## 7. Launch Readiness",
        "",
        f"### Status: {'✅ READY' if pack.ready_for_launch else '❌ BLOCKED'}",
        ""
    ])
    
    if pack.launch_blockers:
        lines.append("**Blockers:**")
        for b in pack.launch_blockers:
            lines.append(f"- {b}")
        lines.append("")
    
    lines.append("**Recommended Next Steps:**")
    for i, step in enumerate(pack.recommended_next_steps, 1):
        lines.append(f"{i}. {step}")
    
    return "\n".join(lines)


def main():
    """Main entry point for CLI."""
    parser = argparse.ArgumentParser(
        description="Campaign Launch Readiness Agent CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Run with a brief file
  python cli.py -i brief.txt -o output/

  # Run with LLM extraction (requires OPENAI_API_KEY)
  python cli.py -i brief.txt --llm

  # Run without LLM (regex extraction only)
  python cli.py -i brief.txt --no-llm

  # Use stdin
  echo "Campaign brief..." | python cli.py
        """
    )
    parser.add_argument("--input", "-i", help="Input brief file path")
    parser.add_argument("--output", "-o", default="output", help="Output directory")
    parser.add_argument("--llm", action="store_true", default=True, help="Use LLM extraction (default)")
    parser.add_argument("--no-llm", action="store_true", help="Use regex extraction only")
    parser.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY"), help="OpenAI API key")
    parser.add_argument("--model", default="gpt-4o-mini", help="Model to use")
    args = parser.parse_args()
    
    # Load environment variables
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    
    # Determine whether to use LLM
    use_llm = not args.no_llm
    
    # Read input
    if args.input:
        with open(args.input, 'r') as f:
            brief = f.read()
    elif not sys.stdin.isatty():
        brief = sys.stdin.read()
    else:
        # Use sample brief
        brief = """
        Client: TechFlow
        Platform: Meta (Facebook & Instagram)
        Objective: Lead generation for B2B SaaS product
        Budget: $50,000 USD total
        Target: US and Canada, marketing managers and CMOs
        Timeline: Need this live by end of month
        Landing page: https://techflow.io/demo-request
        Offer: Free trial + whitepaper download
        KPIs: Cost per lead under $50
        """
    
    # Run agent
    launch_pack = run_agent(brief, use_llm=use_llm)
    
    # Create output directory
    output_dir = args.output
    os.makedirs(output_dir, exist_ok=True)
    
    # Save outputs
    json_path = os.path.join(output_dir, "launch_pack.json")
    md_path = os.path.join(output_dir, "launch_pack.md")
    
    with open(json_path, 'w', encoding='utf-8') as f:
        f.write(launch_pack.model_dump_json(indent=2))
    
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(format_markdown(launch_pack))
    
    print("\n" + "=" * 60)
    print("OUTPUT FILES")
    print("=" * 60)
    print(f"  • JSON: {json_path}")
    print(f"  • Markdown: {md_path}")
    print("=" * 60)


if __name__ == "__main__":
    main()
