# Campaign Launch Readiness Agent

A lightweight AI-powered agent that transforms messy marketing campaign briefs into structured, launch-ready packets with tracking URLs, naming conventions, checklists, and actionable tasks.

---

## Quick Start

### 1. Install Dependencies

```bash
cd campaign-launch-agent
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
# Copy the example env file
cp .env.example.txt .env

# Edit .env and set your OpenAI API key (or OpenRouter key)
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=gpt-4o-mini                        # or any model you have access to
OPENAI_API_BASE=https://api.openai.com/v1       # optional: change for OpenRouter, etc.
```

> **No API key?** The agent falls back to deterministic regex extraction automatically — no crash, no error.

---

## Usage

### Option A — Web UI (`app.py`)

Runs a FastAPI server with a browser-based UI.

```bash
# Start the server
uvicorn app:app --reload --port 8000

# Then open in your browser:
# http://localhost:8000
```

**What you get:**

- Paste any campaign brief into the text area
- Click **"Load complete example"** or **"Load incomplete example"** to try the bundled examples
- Click **Run** — the agent processes the brief and returns both Markdown and JSON output side-by-side
- Health status (model, API key presence) is shown in the footer

**API endpoints (also usable directly):**

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/` | Serves the web UI |
| `GET` | `/health` | Returns model/key config status |
| `GET` | `/api/examples/brief_complete` | Returns the complete example brief as plain text |
| `GET` | `/api/examples/brief_incomplete` | Returns the incomplete example brief as plain text |
| `POST` | `/api/run` | Runs the agent; body: `{"brief": "..."}` |

```bash
# Example: call the API directly
curl -X POST http://localhost:8000/api/run \
  -H "Content-Type: application/json" \
  -d '{"brief": "Client: Acme. Platform: Meta. Budget: $10k. Objective: leads."}'
```

---

### Option B — CLI (`cli.py`)

Runs the agent from the command line and writes output files to disk.

```bash
# Basic usage — reads from a file, writes to ./output/
python cli.py -i examples/brief_complete.txt

# Specify a custom output directory
python cli.py -i examples/brief_complete.txt -o results/

# Force regex-only extraction (no LLM, no API key needed)
python cli.py -i examples/brief_complete.txt --no-llm

# Use LLM extraction explicitly (default behaviour when API key is set)
python cli.py -i examples/brief_complete.txt --llm

# Pipe a brief from stdin
echo "Client: Acme. Platform: Meta. Budget: $10k. Objective: leads." | python cli.py

# Run with no input — uses a built-in sample brief
python cli.py
```

**Output files written to `./output/` (or `-o` path):**

| File | Description |
|------|-------------|
| `launch_pack.json` | Full structured launch pack (Pydantic model serialized) |
| `launch_pack.md` | Human-readable Markdown report |

**All CLI flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `-i`, `--input` | *(stdin or sample)* | Path to brief `.txt` file |
| `-o`, `--output` | `output` | Directory to write output files |
| `--llm` | `True` | Use LLM-based extraction (requires API key) |
| `--no-llm` | `False` | Skip LLM; use regex extraction only |
| `--api-key` | `$OPENAI_API_KEY` | Override OpenAI API key |
| `--model` | `gpt-4o-mini` | Override model name |

---

### Option C — Python API

```python
import asyncio
from src import CampaignLaunchAgent

agent = CampaignLaunchAgent(
    api_key="your-openai-api-key",   # optional if set in .env
    model="gpt-4o-mini"
)

brief = """
Client: Acme Corp
Platform: Meta
Objective: Lead generation
Budget: $25,000
Target: US small business owners
Landing page: https://acme.com/trial
"""

# Async
launch_pack = asyncio.run(agent.run(brief))

# Sync convenience wrapper
launch_pack = agent.run_sync(brief)

# Access generated assets
print(launch_pack.campaign_spec)       # CampaignSpec
print(launch_pack.validation)          # ValidationResult
print(launch_pack.utm_urls)            # Dict[str, str]
print(launch_pack.naming_convention)   # NamingConvention
print(launch_pack.launch_checklist)    # List[ChecklistItem]
print(launch_pack.tasks)               # List[Task]
print(launch_pack.ready_for_launch)    # bool
print(launch_pack.launch_blockers)     # List[str]
```

---

## Architecture

### Graph Structure

The agent is built with **LangGraph** as a **linear 4-node pipeline**. There are no loops — each node runs once in sequence.

```bash
START
  │
  ▼
┌───────────┐
│  extract  │  LLM (or regex fallback) → CampaignSpec
└─────┬─────┘
      │
      ▼
┌───────────┐
│ validate  │  Deterministic → ValidationResult
└─────┬─────┘
      │
      ▼
┌───────────┐
│ generate  │  Deterministic → UTMs, Naming, Checklist, Tasks
└─────┬─────┘
      │
      ▼
┌───────────┐
│  compose  │  Assembles → LaunchPack
└─────┬─────┘
      │
      ▼
     END
```

### Node Details

| Node | Input | Processing | Output |
|------|-------|-----------|--------|
| **extract** | Raw brief `str` | LLM prompt → JSON parse → `CampaignSpec`; falls back to regex if LLM fails or is unavailable | `CampaignSpec` stored in `AgentState` |
| **validate** | `CampaignSpec` | Checks required fields (critical / important / optional), date logic, URL format, budget sanity | `ValidationResult` with score, missing fields, warnings |
| **generate** | `CampaignSpec` + `ValidationResult` | Builds UTM URLs, naming convention, launch checklist, team tasks — all deterministic, no LLM | `utm_urls`, `naming_convention`, `checklist`, `tasks` in state |
| **compose** | Full `AgentState` | Assembles all outputs into a single `LaunchPack` model, sets `ready_for_launch` and `launch_blockers` | `LaunchPack` |

### Routing

Conditional edges exit early to `END` only if a node both **errored** and produced **no campaign spec**. In practice this means:

- If LLM extraction fails → regex fallback runs → pipeline continues normally
- All 4 nodes always execute under normal conditions

### Extraction Strategy

The `extract` node uses a **two-tier approach**:

1. **LLM extraction** (when `OPENAI_API_KEY` is set):  
   Sends a structured prompt to the configured model. For OpenRouter providers that don't support `.with_structured_output()` (e.g., StepFun), the agent falls back to manual JSON parsing of the raw response.

2. **Regex / rule-based fallback** (`_fallback_extract`):  
   Parses labeled lines (`Client:`, `Platform:`, `Budget:`, etc.) using regex. Safer than open-ended scanning — avoids false positives like reading `"Q1"` as a budget value.

---

## State Object (`AgentState`)

The shared state passed between nodes:

```python
class AgentState(BaseModel):
    input_brief: str           # Raw brief text
    campaign_spec: CampaignSpec | None
    validation_result: ValidationResult | None
    utm_urls: Dict[str, str]
    naming_convention: NamingConvention | None
    checklist: List[ChecklistItem]
    tasks: List[Task]
    launch_pack: LaunchPack | None
    action: str                # Current routing hint
    status: str                # Human-readable progress
    error: str | None
    node_history: List[str]    # e.g. ["extract", "validate", "generate", "compose"]
```

---

## Output: `LaunchPack`

The final object returned by `agent.run()`:

```python
launch_pack.campaign_spec        # Extracted + normalized campaign data
launch_pack.validation           # Completeness score, missing fields, warnings
launch_pack.utm_urls             # {"default": "https://...", "a": "https://...", "b": "https://..."}
launch_pack.naming_convention    # campaign_name, adset_name_template, ad_name_template
launch_pack.launch_checklist     # Categorized checklist items (tracking, creative, budget, etc.)
launch_pack.tasks                # Team-assigned tasks (paid_team, creative_team, analytics_team, client)
launch_pack.ready_for_launch     # True only if no critical fields missing
launch_pack.launch_blockers      # List of critical missing field names
launch_pack.recommended_next_steps
launch_pack.generated_at
```

### Validation Field Importance Levels

| Level | Fields | Effect on `ready_for_launch` |
|-------|--------|------------------------------|
| **critical** | `channel`, `objective`, `geo`, `primary_kpi`, `landing_page_url` | Any missing → `False` |
| **important** | `budget_total`, `start_date`, `brand_name`, `campaign_name` | Missing lowers score only |
| **optional** | `audience`, `offer`, `creative_formats`, `target_cpa`, `target_roas` | Informational only |

---

## Tools (Standalone Use)

Each tool can be used independently without running the full agent:

```python
from src.tools import (
    validate_campaign_spec,
    generate_utm_urls,
    generate_naming_convention,
    generate_launch_checklist,
    generate_tasks,
)
from src.schemas import CampaignSpec

spec = CampaignSpec(
    channel="meta",
    objective="leads",
    brand_name="Acme",
    geo=["US"],
    landing_page_url="https://acme.com/trial",
    primary_kpi="Cost Per Lead",
    budget_total=25000,
    start_date="2024-03-01",
)

validation  = validate_campaign_spec(spec)
utm_urls    = generate_utm_urls(spec, variations=["default", "a", "b"])
naming      = generate_naming_convention(spec)
checklist   = generate_launch_checklist(spec, validation)
tasks       = generate_tasks(spec, validation)
```

---

## Example Output

### Input (`examples/brief_incomplete.txt`)

```bash
Client: StartupXYZ
We want to run ads on social media.
Budget is around $10k.
We need leads for our new product.
```

### Extracted Spec

```json
{
  "brand_name": "StartupXYZ",
  "objective": "leads",
  "budget_total": 10000,
  "budget_currency": "USD",
  "channel": null,
  "geo": null,
  "landing_page_url": null,
  "primary_kpi": null
}
```

### Validation

- **Completeness:** 21%
- **Missing (critical):** `channel`, `geo`, `primary_kpi`, `landing_page_url`
- **Ready for launch:** No

### Generated UTMs

```bash
(none — landing_page_url not provided)
```

### Tasks Generated

- `TASK-001` — Create campaign structure *(paid_team, high)*
- `TASK-002` — Configure audience targeting *(paid_team, high)*
- `TASK-003` — Set up conversion tracking *(paid_team, high)*
- `TASK-004` — Create ad creatives *(creative_team, high)*
- `TASK-005` — Write ad copy variations *(creative_team, high)*
- `TASK-006` — Verify tracking implementation *(analytics_team, high)*
- `TASK-007` — Set up reporting dashboard *(analytics_team, medium)*
- `TASK-008` — Provide `channel` *(client, urgent)*
- `TASK-009` — Provide `geo` *(client, urgent)*
- `TASK-010` — Provide `primary_kpi` *(client, urgent)*
- `TASK-011` — Provide `landing_page_url` *(client, urgent)*

---

## Project Structure

```bash
campaign-launch-agent/
├── app.py                  # FastAPI web server + UI backend
├── cli.py                  # Command-line interface
├── requirements.txt        # Python dependencies
├── .env                    # Your local config (gitignored)
├── .env.example.txt        # Template for .env
│
├── src/
│   ├── __init__.py         # Package exports
│   ├── agent.py            # CampaignLaunchAgent + LangGraph pipeline
│   ├── schemas.py          # Pydantic models (CampaignSpec, LaunchPack, etc.)
│   └── tools.py            # Deterministic tools (validate, UTM, naming, etc.)
│
├── static/
│   ├── index.html          # Web UI
│   ├── styles.css          # UI styles
│   └── app.js              # UI JavaScript
│
└── examples/
    ├── brief_complete.txt  # Full brief example (TechFlow Inc.)
    └── brief_incomplete.txt # Minimal brief example (StartupXYZ)
```

---

## Technical Stack

| Component | Library | Purpose |
|-----------|---------|---------|
| Agent orchestration | `langgraph` | Stateful graph pipeline |
| LLM integration | `langchain-openai` | Chat model calls |
| Data validation | `pydantic v2` | Schema enforcement |
| Web server | `fastapi` + `uvicorn` | REST API + static file serving |
| Runtime | Python 3.9+ | Core language |
| Default LLM | `gpt-4o-mini` | Extraction node |

---

## Assumptions

1. **Single campaign per run** — one brief → one launch pack
2. **English briefs** — extraction prompts are English-only
3. **USD default** — currency defaults to USD if not specified
4. **Standard objectives** — maps to: `awareness`, `traffic`, `engagement`, `leads`, `conversions`, `video_views`, `app_installs`
5. **Linear pipeline** — no human-in-the-loop or retry loops in the current version

---

## Author

**Abdelrahman Ahmed Kamel**  
AI Engineer  
*Specializing in LLM applications, agentic automation, and production AI systems*
