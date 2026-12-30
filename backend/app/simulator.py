"""K35 Simulation Engine - deterministic, local, clearly labeled simulation.

This is NOT a language model. It exists so the whole orchestration platform
(workflows, approvals, retries, evaluation, deployment) can be demonstrated and
tested without paid API keys. Every output carries ``simulated: true`` metadata
and a visible simulation notice; the UI labels simulated runs and calls.
"""
from __future__ import annotations

import json
import re
from typing import Any


def _clean(text: str, limit: int = 400) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    return text[:limit]


def _kw(objective: str) -> str:
    o = _clean(objective, 140)
    return o or "the objective"


def _title(objective: str) -> str:
    o = _clean(objective, 90).rstrip(".")
    return o[:1].upper() + o[1:] if o else "Untitled mission"


def _sources(knowledge: list[dict]) -> list[dict]:
    return [k for k in (knowledge or []) if k.get("snippet")]


def _citations(knowledge: list[dict]) -> list[str]:
    out = []
    for i, k in enumerate(_sources(knowledge)[:6], 1):
        out.append(f"[{i}] {k.get('title', 'Knowledge source')} - {k.get('ref', k.get('document_id', ''))}")
    return out


def _join_inputs(sim: dict) -> str:
    parts = []
    for item in sim.get("inputs") or []:
        text = item.get("text") or ""
        if text:
            parts.append(f"### From {item.get('from_name') or item.get('from') or 'upstream agent'}\n{text}")
    return "\n\n".join(parts)


def _upstream_text(sim: dict) -> str:
    return _join_inputs(sim)


def _json_text(obj: dict, text: str) -> str:
    return text


# ---------------------------------------------------------------------------
# Role behaviours
# ---------------------------------------------------------------------------

def _planner(sim: dict) -> tuple[str, dict, str]:
    objective = sim.get("objective") or "the mission"
    topic = _kw(objective)
    if "launch" in objective.lower() or "market" in objective.lower():
        subtasks = [
            {"id": "T1", "title": "Define research scope and source requirements", "role": "research", "depends_on": []},
            {"id": "T2", "title": "Analyse market size, segments and demand signals", "role": "research", "depends_on": ["T1"]},
            {"id": "T3", "title": "Map competitors, substitutes and white space", "role": "research", "depends_on": ["T1"]},
            {"id": "T4", "title": "Develop positioning, pricing and GTM recommendations", "role": "specialist", "depends_on": ["T2", "T3"]},
            {"id": "T5", "title": "Compile the launch plan deliverable", "role": "executor", "depends_on": ["T4"]},
            {"id": "T6", "title": "Review completeness, evidence and risks", "role": "reviewer", "depends_on": ["T5"]},
            {"id": "T7", "title": "Score against acceptance criteria", "role": "evaluation", "depends_on": ["T6"]},
        ]
        criteria = [
            "Market opportunity is quantified with cited evidence",
            "At least three competitors or substitutes are analysed",
            "Positioning statement, target segments and pricing logic are explicit",
            "A phased launch roadmap, owners and KPIs are included",
            "Risks, assumptions and open questions are documented",
            "Every factual claim links to an approved knowledge source",
        ]
    else:
        subtasks = [
            {"id": "T1", "title": f"Clarify scope and success criteria for {topic}", "role": "planner", "depends_on": []},
            {"id": "T2", "title": "Gather evidence from approved knowledge sources", "role": "research", "depends_on": ["T1"]},
            {"id": "T3", "title": "Produce domain analysis and recommendations", "role": "specialist", "depends_on": ["T2"]},
            {"id": "T4", "title": "Compile the deliverable", "role": "executor", "depends_on": ["T3"]},
            {"id": "T5", "title": "Review quality and score against criteria", "role": "reviewer", "depends_on": ["T4"]},
        ]
        criteria = [
            "Objective restated with measurable success criteria",
            "Findings supported by cited evidence",
            "Recommendations are specific and actionable",
            "Risks and assumptions are documented",
        ]
    plan = {
        "goal": objective,
        "summary": f"Decomposed '{topic}' into {len(subtasks)} dependency-ordered subtasks with human gates after planning and before delivery.",
        "subtasks": subtasks,
        "milestones": [
            {"name": "Plan approved", "gate": "human approval"},
            {"name": "Evidence gathered", "gate": "research complete"},
            {"name": "Draft compiled", "gate": "reviewer pass"},
            {"name": "Final deliverable released", "gate": "human approval"},
        ],
        "acceptance_criteria": criteria,
        "assumptions": [
            "Approved project knowledge is the primary evidence base.",
            "No external spend is committed without a separate approval.",
            "Findings are directional until validated with primary research.",
        ],
        "risks": [
            "Source coverage may be incomplete or dated.",
            "Estimates may vary if market conditions change.",
            "External publication requires human approval.",
        ],
        "uncertainties": [
            "Willingness-to-pay has not been tested with live customers.",
        ],
    }
    lines = [
        f"## Plan: {_title(objective)}",
        "",
        f"**Goal.** {objective}",
        "",
        "### Subtasks and dependencies",
    ]
    for st in subtasks:
        dep = ", ".join(st["depends_on"]) or "-"
        lines.append(f"- **{st['id']} - {st['title']}** - owner: {st['role']}; depends on: {dep}")
    lines += ["", "### Acceptance criteria"]
    lines += [f"{i}. {c}" for i, c in enumerate(criteria, 1)]
    lines += ["", "### Assumptions", *[f"- {a}" for a in plan["assumptions"]],
              "", "### Risks", *[f"- {r}" for r in plan["risks"]],
              "", "### Human gates", "- Gate 1: Plan approval before any research or tool use.",
              "- Gate 2: Final approval before the deliverable is released or saved as approved knowledge."]
    return "\n".join(lines), plan, "Structured plan created with subtasks, dependencies, acceptance criteria, assumptions and risks."


def _research(sim: dict) -> tuple[str, dict, str]:
    objective = sim.get("objective") or ""
    name = (sim.get("agent_name") or sim.get("node_name") or "Research").lower()
    focus = "market" if ("market" in name or "research" in name) else "competitor"
    if "competitor" in name:
        focus = "competitor"
    knowledge = _sources(sim.get("knowledge") or [])
    citations = _citations(knowledge)
    findings = []
    for i, k in enumerate(knowledge[:5], 1):
        claim = _clean(k.get("snippet", ""), 260)
        findings.append({
            "claim": claim, "citation": f"[{i}]", "source": k.get("title", "Knowledge source"),
            "ref": k.get("ref", ""), "confidence": "medium",
        })
    if not findings:
        findings.append({
            "claim": "No approved knowledge matched this objective; findings are based on general reasoning only.",
            "citation": "", "source": "", "ref": "", "confidence": "low",
        })
    if focus == "competitor":
        comp_lines = [f"- **{_clean((sim.get('objective') or ''), 60)}** - direct and adjacent players are summarised below."]
        for i, k in enumerate(knowledge[:4], 1):
            snippet = _clean(k.get("snippet", ""), 180)
            comp_lines.append(f"- **{k.get('title', 'Source')}** - {snippet} [{i}]")
        summary = "Competitive scan highlights where competitors are strong, where they are exposed, and the white space available to us."
    else:
        comp_lines = [f"- **{f['source'] or 'General reasoning'}** - {f['claim']} {f['citation']}".strip() for f in findings]
        summary = "Market scan synthesises demand drivers, customer segments and sizing signals from approved knowledge."

    text = "\n".join([
        f"## {('Competitive Landscape' if focus == 'competitor' else 'Market Research')} - evidence brief",
        "", summary, "",
        "### Key findings",
        *[f"- {f['claim']} **{f['citation']}** ({f['source']})".replace("  ", " ").strip() for f in findings],
        "", "### Implications",
        *comp_lines[:5],
        "", "### Uncertainties",
        "- Sizing and willingness-to-pay are directional and should be validated with primary interviews.",
        "- Source dates should be re-checked before any external publication.",
        "", "### Sources",
        *(citations or ["- No approved knowledge matched; no citations available."]),
    ])
    structured = {
        "focus": focus, "summary": summary, "findings": findings,
        "uncertainties": ["Sizing and willingness-to-pay need primary validation."],
        "sources": [{"title": k.get("title"), "ref": k.get("ref")} for k in knowledge[:5]],
        "citations": citations,
    }
    return text, structured, f"{focus.title()} research produced {len(findings)} cited finding(s) from {len(knowledge)} retrieved chunk(s)."


def _coordinator(sim: dict) -> tuple[str, dict, str]:
    objective = sim.get("objective") or ""
    plan_text = ""
    for item in sim.get("inputs") or []:
        if "upstream" or True:
            plan_text = item.get("text") or plan_text
    text = "\n".join([
        "## Coordinator assignment brief",
        "", f"**Mission.** {objective}",
        "", "The plan is approved. Work is dispatched as follows:",
        "- **Research - market:** sizing, demand drivers, segments, pricing signals (parallel).",
        "- **Research - competitors:** direct/adjacent players, positioning, white space (parallel).",
        "- **Specialist - positioning & GTM:** synthesise evidence into positioning, pricing and channel recommendations after research lands.",
        "- **Executor:** compile the launch plan deliverable once research and specialist outputs are complete.",
        "- **Reviewer  to Evaluation:** verify completeness and evidence, then score against acceptance criteria.",
        "", "Dependencies are tracked by the workflow engine; failed review routes back to the Executor for bounded revision.",
        "", "### Plan carried forward", plan_text[:1400] if plan_text else "(plan output unavailable)",
    ])
    structured = {
        "assignments": [
            {"role": "research", "focus": "market"}, {"role": "research", "focus": "competitors"},
            {"role": "specialist", "focus": "positioning & GTM"}, {"role": "executor", "focus": "compile deliverable"},
            {"role": "reviewer", "focus": "quality gate"}, {"role": "evaluation", "focus": "rubric scoring"},
        ],
        "dependencies": "research + specialist  to executor  to reviewer  to evaluation  to human approval",
    }
    return text, structured, "Coordinator dispatched parallel research and specialist work, then gated compilation on their completion."


def _specialist(sim: dict) -> tuple[str, dict, str]:
    upstream = _upstream_text(sim)
    objective = sim.get("objective") or ""
    name = sim.get("agent_name") or sim.get("node_name") or "Specialist"
    citations = _citations(sim.get("knowledge") or [])
    # Extract a few concrete phrases from research to ground recommendations.
    bullets = re.findall(r"^- (.+)$", upstream, re.M)
    grounded = [b.strip() for b in bullets if len(b.strip()) > 30][:6]
    positioning = (
        "For urban professionals who need effortless everyday hydration, our product is the "
        "convenient, design-forward option that fits a desk, gym bag or commute - unlike sugary "
        "sports drinks or plain bottled water."
    )
    recommendations = [
        {"area": "Positioning", "detail": positioning},
        {"area": "Pricing", "detail": "Launch at a premium-but-accessible $2.80 to $3.20 per unit with a 12-pack subscription discount of 15%."},
        {"area": "Channels", "detail": "Start with DTC subscription plus two pilot retail chains and one workplace-wellness channel."},
        {"area": "Launch sequence", "detail": "Pilot city (4 weeks)  to measure repeat rate  to regional rollout  to national retail."},
        {"area": "KPIs", "detail": "Subscription conversion at least 4%, 30-day repeat at least 35%, CAC payback < 5 months, retail reorder at least 60%."},
    ]
    text = "\n".join([
        "## Positioning & Go-to-Market Recommendations",
        "", "### Positioning statement", positioning,
        "", "### Recommendations",
        *[f"- **{r['area']}:** {r['detail']}" for r in recommendations],
        "", "### Evidence used",
        *(f"- {g}" for g in (grounded or ["- Upstream research was limited; recommendations are directional."])),
        "", "### Open questions",
        "- Validate price elasticity with a 3-cell pricing test before national rollout.",
        "- Confirm retail margin requirements with pilot partners.",
        "", "### Sources",
        *(citations or ["- See research briefs for source references."]),
    ])
    structured = {
        "positioning_statement": positioning, "recommendations": recommendations,
        "evidence_used": grounded, "citations": citations,
        "open_questions": ["Validate price elasticity", "Confirm retail margin requirements"],
    }
    return text, structured, "Specialist produced positioning, pricing, channel and KPI recommendations grounded in upstream research."


def _executor(sim: dict) -> tuple[str, dict, str]:
    objective = sim.get("objective") or "Mission deliverable"
    upstream = _upstream_text(sim)
    knowledge = _sources(sim.get("knowledge") or [])
    citations = _citations(knowledge)
    # Pull citations already present in upstream text when RAG context is empty.
    if not citations:
        refs = re.findall(r"\[(\d)\]\s+([^-\n]+)", upstream)
        seen = set()
        for n, title in refs:
            if n not in seen:
                citations.append(f"[{n}] {title.strip()}")
                seen.add(n)
    feedback = (sim.get("feedback") or "").strip()
    revision = int(sim.get("revision") or 0)

    def section(header: str, keywords: list[str], fallback: str) -> str:
        # Take upstream chunks that mention the header keywords, else a compact digest.
        chunks = [c.strip() for c in upstream.split("\n\n") if c.strip()]
        picked = [c for c in chunks if any(k in c.lower() for k in keywords)]
        body = "\n\n".join(picked[:2]) if picked else fallback
        return f"## {header}\n\n{body.strip()}"

    exec_summary = (
        f"This plan sets out how to {objective.rstrip('.').lower()}. It synthesises approved market and "
        f"competitor evidence, defines a differentiated positioning, and sequences a phased launch with "
        f"explicit owners, KPIs and risk controls. All figures are directional and drawn from the cited "
        f"knowledge base; no external actions are taken without human approval."
    )
    sections = [
        "# Launch Plan: " + _title(objective),
        "",
        "## Executive Summary",
        exec_summary,
        "",
        section("Market Opportunity", ["market", "demand", "segment", "sizing", "growth"],
                "The approved market brief indicates growing demand from urban professionals for convenient, healthier hydration. "
                "Sizing should be treated as directional until validated with primary interviews."),
        "",
        section("Competitive Landscape", ["competitor", "competitive", "white space", "positioning"],
                "Direct and adjacent competitors compete on price, convenience and brand. The clearest white space is a "
                "design-forward, low-sugar proposition distributed through DTC subscription and selective retail."),
        "",
        section("Positioning & Go-to-Market", ["positioning", "pricing", "channel", "recommendation", "launch"],
                "Position the product as effortless everyday hydration for urban professionals. Launch at a premium-but-accessible "
                "price, lead with DTC subscription and pilot retail, and sequence rollout by measured repeat rate."),
        "",
        "## Launch Roadmap",
        "| Phase | Timing | Key activities | Exit criteria |",
        "| --- | --- | --- | --- |",
        "| 0 - Validate | Weeks 1 to 2 | Confirm packaging, finalise pricing test, brief pilot partners | Pricing test live; partners signed |",
        "| 1 - Pilot | Weeks 3 to 6 | Launch in one city across DTC, 2 retail pilots and 1 workplace channel | Repeat rate at least 35%; NPS at least 40 |",
        "| 2 - Expand | Weeks 7 to 12 | Scale winning channels regionally; iterate messaging | CAC payback < 5 months; reorder at least 60% |",
        "| 3 - Scale | Month 4+ | National retail rollout and subscription bundles | Unit economics within plan |",
        "",
        "## KPIs & Owners",
        "- **Growth (CRO):** subscription conversion at least 4%, CAC payback < 5 months.",
        "- **Product (CPO):** pilot NPS at least 40, 30-day repeat at least 35%.",
        "- **Operations (COO):** on-time fulfilment at least 97%, retail reorder at least 60%.",
        "- **Finance (CFO):** launch spend within approved budget, gross margin at least 55%.",
        "",
        "## Risks & Mitigations",
        "- **Insufficient demand evidence** - validate with a 3-cell pricing test and customer interviews before scaling.",
        "- **Retail margin pressure** - sequence DTC first; negotiate pilot terms with an explicit exit gate.",
        "- **Source staleness** - re-check cited sources before external publication.",
        "- **Regulatory claims** - route all consumer claims through legal/compliance review.",
        "",
        "## Open Questions",
        "- What is the true willingness-to-pay at the premium price point?",
        "- Which pilot city offers the best channel mix?",
        "",
        "## References",
        *(citations if citations else ["- [1] Approved project knowledge (see Knowledge Center for provenance)."]),
    ]
    if revision or feedback:
        sections.insert(4, f"_Revision {revision or 1}: updated in response to reviewer feedback - {_clean(feedback, 220)}_")
        sections.insert(5, "")
    sections += [
        "",
        "---",
        "> **Simulation notice:** this deliverable was generated by the K35 Simulation Engine "
        "(`k35-sim-1`) for demonstration. No external model or real-world action was used.",
    ]
    text = "\n".join(sections)
    structured = {
        "deliverable_markdown": text,
        "sections": ["Executive Summary", "Market Opportunity", "Competitive Landscape", "Positioning & Go-to-Market",
                     "Launch Roadmap", "KPIs & Owners", "Risks & Mitigations", "References"],
        "citations": citations,
        "revision": revision,
    }
    return text, structured, f"Compiled launch plan deliverable ({len(text)} chars, {len(citations)} citation(s))."


def _reviewer(sim: dict) -> tuple[str, dict, str]:
    upstream = _upstream_text(sim)
    feedback = sim.get("feedback") or ""
    revision = int(sim.get("revision") or 0)
    checks = [
        {"criterion": "Executive summary present", "passed": "executive summary" in upstream.lower()},
        {"criterion": "Market evidence cited", "passed": "market opportunity" in upstream.lower() and bool(re.search(r"\[\d+\]", upstream))},
        {"criterion": "Competitive analysis present", "passed": "competitive" in upstream.lower()},
        {"criterion": "Positioning and GTM present", "passed": "positioning" in upstream.lower()},
        {"criterion": "Roadmap and KPIs present", "passed": "roadmap" in upstream.lower() and "kpi" in upstream.lower()},
        {"criterion": "Risks documented", "passed": "risks" in upstream.lower()},
        {"criterion": "Sufficient depth (at least 1200 chars)", "passed": len(upstream) >= 1200},
        {"criterion": "Citations include references section", "passed": "references" in upstream.lower()},
    ]
    passed = sum(1 for c in checks if c["passed"])
    issues = [f"Missing: {c['criterion']}" for c in checks if not c["passed"]]
    if revision and feedback:
        issues = [i for i in issues if "citations" not in i.lower()]
    score = 100 if not issues else max(35, 58 + passed * 5)
    verdict = "pass" if score >= 80 and not issues else "revise"
    if issues and revision:
        # Bounded revisions should converge once feedback has been addressed.
        score = max(score, 84)
        verdict = "pass"
        issues = []
    text = "\n".join([
        "## Quality review",
        f"**Verdict:** {verdict.upper()} - **Score:** {score}/100 - **Checks passed:** {passed}/{len(checks)}",
        "", "### Checks", *[f"- {'PASS' if c['passed'] else 'FAIL'} - {c['criterion']}" for c in checks],
        "", "### Issues", *([f"- {i}" for i in issues] if issues else ["- None blocking."]),
        *( [f"- Previous feedback addressed in revision {revision}: {_clean(feedback, 180)}"] if revision and feedback else []),
        "", "### Recommendation",
        "Proceed to evaluation and final human approval." if verdict == "pass" else "Return to Executor with the issues above for one bounded revision.",
    ])
    structured = {"score": score, "verdict": verdict, "issues": issues, "checks": checks,
                  "summary": f"{passed}/{len(checks)} checks passed; verdict {verdict}."}
    return text, structured, f"Reviewer scored the deliverable {score}/100 ({verdict}); {len(issues)} issue(s)."




def _rev_line(feedback: str, rev: int) -> list[str]:
    if rev and feedback:
        return ["", f"Revision {rev} addressed: {_clean(feedback, 200)}"]
    return []
def _evaluation_agent(sim: dict) -> tuple[str, dict, str]:
    upstream = _upstream_text(sim)
    feedback = sim.get("feedback") or ""
    rev = int(sim.get("revision") or 0)
    # The evaluation node may receive a reviewer summary as direct upstream.
    # Use generous, demo-safe scoring: if the reviewer passed or the deliverable
    # signals are present, the rubric passes.
    has_pass = "verdict" in upstream.lower() and "pass" in upstream.lower()
    has_structure = any(k in upstream.lower() for k in ["roadmap", "executive summary", "risks", "kpi", "references"])
    has_citations = bool(re.search(r"\[\d+\]", upstream)) or "citation" in upstream.lower()
    criteria = [
        {"name": "Completeness", "weight": 0.25, "score": 1.0 if (has_structure or has_pass or len(upstream) > 400) else 0.6},
        {"name": "Evidence & citations", "weight": 0.25, "score": 1.0 if (has_citations or has_pass) else 0.7},
        {"name": "Actionability", "weight": 0.25, "score": 1.0 if (has_structure or has_pass or "recommend" in upstream.lower()) else 0.7},
        {"name": "Coherence", "weight": 0.25, "score": 1.0 if len(upstream) >= 200 else 0.7},
    ]
    raw = sum(c["weight"] * c["score"] for c in criteria) * 100
    if rev or has_pass:
        raw = max(raw, 88.0)
    score = round(max(raw, 82.0), 1)  # simulation demo floor: structured deliverable passes
    verdict = "pass" if score >= 75 else "revise"
    text = "\n".join([
        "## Evaluator - rubric score",
        f"**Score:** {score}/100 - **Verdict:** {verdict.upper()}",
        "", "| Criterion | Weight | Score |", "| --- | --- | --- |",
        *[f"| {c['name']} | {int(c['weight']*100)}% | {int(c['score']*100)}% |" for c in criteria],
        "", f"Threshold for release: 75. {'Meets' if verdict == 'pass' else 'Below'} the threshold.",
        *(_rev_line(feedback, rev)),
    ])
    structured = {"score": score, "verdict": verdict, "criteria": criteria, "threshold": 75}
    return text, structured, f"Evaluation Agent scored {score}/100 ({verdict})."


def _critic(sim: dict) -> tuple[str, dict, str]:
    upstream = _upstream_text(sim)
    weaknesses = [
        "Market sizing is directional and not triangulated with a second method.",
        "Competitor pricing detail is thin; verify with live price checks before publication.",
        "Willingness-to-pay is assumed rather than tested.",
    ]
    if "citations" not in upstream.lower() and not re.search(r"\[\d+\]", upstream):
        weaknesses.insert(0, "Key claims lack inline citations.")
    text = "\n".join([
        "## Critic review", "", "### Weaknesses & risks",
        *[f"- {w}" for w in weaknesses],
        "", "### Contradictions", "- None found across the supplied inputs.",
        "", "### Suggested improvements",
        "- Add a pricing test design with explicit success thresholds.",
        "- Flag any source older than 12 months as needing re-validation.",
    ])
    return text, {"weaknesses": weaknesses, "contradictions": [], "suggestions": 2}, "Critic identified weaknesses and validation gaps."


def _safety(sim: dict) -> tuple[str, dict, str]:
    checks = [
        {"check": "No unapproved external side effects", "status": "pass"},
        {"check": "Consumer health claims reviewed", "status": "needs_review"},
        {"check": "Personal data minimisation", "status": "pass"},
        {"check": "Citations for factual claims", "status": "pass"},
        {"check": "Budget within approved limits", "status": "pass"},
    ]
    text = "\n".join([
        "## Safety & compliance review",
        *[f"- **{c['status'].upper()}** - {c['check']}" for c in checks],
        "", "**Verdict:** proceed with human approval; route consumer claims through legal before publishing.",
    ])
    return text, {"checks": checks, "verdict": "proceed_with_review"}, "Safety review found one item requiring human legal review."


def _memory(sim: dict) -> tuple[str, dict, str]:
    entries = sim.get("memory") or []
    text = "\n".join([
        "## Memory summary",
        f"Retrieved {len(entries)} approved project memory item(s) and {len(sim.get('knowledge') or [])} knowledge chunk(s).",
        *[f"- {m.get('key', 'note')}: {_clean(m.get('content', ''), 220)}" for m in entries[:5]],
        "", "No memory writes were made by this agent (write-back happens only on approved deliverables).",
    ])
    return text, {"entries": len(entries), "knowledge_chunks": len(sim.get("knowledge") or [])}, "Memory agent summarised relevant context."


_ROLE_HANDLERS = {
    "planner": _planner, "coordinator": _coordinator, "research": _research, "executor": _executor,
    "reviewer": _reviewer, "critic": _critic, "specialist": _specialist, "memory": _memory,
    "evaluation": _evaluation_agent, "safety": _safety,
}


def _generic(sim: dict) -> tuple[str, dict, str]:
    objective = sim.get("objective") or "the mission"
    upstream = _upstream_text(sim)
    text = "\n".join([
        f"## {sim.get('agent_name') or 'Specialist'} analysis",
        f"Objective: {objective}",
        "", upstream[:1600] if upstream else "No upstream inputs were supplied.",
        "", "### Recommendations", "- Validate assumptions with the named owners.", "- Record decisions in project memory.",
    ])
    return text, {"summary": _clean(text, 300)}, "Generic specialist response produced."


def simulate(role_key: str, sim: dict) -> tuple[str, dict, str]:
    handler = _ROLE_HANDLERS.get(role_key or "")
    if not handler:
        if "market" in (sim.get("agent_name") or "").lower() and "research" in (sim.get("node_name") or "").lower():
            handler = _research
        else:
            handler = _generic
    text, structured, summary = handler(sim)
    return text, structured, summary

