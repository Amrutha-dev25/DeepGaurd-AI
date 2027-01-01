"""Analysis stage: detector first, then a bounded supervisor loop for second opinions."""

import json
import logging
from typing import Any

from google.adk.agents import Agent

from app.core.config import settings
from app.core.verdict import (
    DETECTOR,
    decide_verdict,
    needs_another_source,
    parse_opinion,
    sanitize_result,
)
from app.detectors.video_frames import analyze_video_frames
from app.investigator.evidence import (
    build_investigation_trace,
    capability_to_model_name,
    check_convergence,
    clean_supervisor_decision,
    evidence_source,
    log_reasoning,
    no_detector_verdict,
)
from app.investigator.supervisor_agent import (
    CAPABILITY_TO_AGENT_KEY,
    InvestigationState,
    build_supervisor_context,
    create_gemini_supervisor_agent,
    create_supervisor_agent,
)
from app.llm.agent_runner import run_agent_safe
from app.llm.json_output import extract_json, extract_supervisor_json
from app.llm.provider_factory import (
    model_permitted,
    sightengine_permitted,
    vision_fallback_usable,
)

logger = logging.getLogger(__name__)


async def _run_supervisor_with_fallback(
    supervisor_context: str,
    supervisor_agents: list[Agent],
    timeout: int,
    max_retries: int,
) -> tuple[str, bool, str]:
    """Run the supervisor, trying each configured agent in order.

    Returns (text, ok, model_used).  If all providers fail,
    (text="", ok=False, model_used="none") — caller handles
    best-evidence fallback.
    """
    for agent in supervisor_agents:
        name = agent.model if isinstance(agent.model, str) else str(getattr(agent.model, "model", "unknown"))
        text, ok = await run_agent_safe(
            agent, supervisor_context,
            timeout=timeout, max_retries_on_rate_limit=max_retries,
        )
        if ok and text.strip():
            return text, True, name
        logger.warning("Supervisor (%s) unavailable or returned nothing", name)

    return "", False, "none"


async def run_analysis_with_fallback(
    analysis_prompt: str,
    image_for_analysis: bytes | None,
    analysis_mime: str,
    analysis_agent: Agent,
    analysis_fb1: Agent,
    analysis_fb2: Agent,
    analysis_frames: list[bytes] | None = None,
    forensic_context: dict[str, Any] | None = None,
    file_type: str = "image",
) -> tuple[dict[str, Any], str, bool, dict[str, Any]]:
    """Run Analysis Agent with Supervisor-driven decision loop.

    Replaces the fixed fallback chain with an evidence-driven,
    cost-aware supervisor that reasons about capabilities (not
    provider names) and decides CONCLUDE / GET_SECOND_OPINION /
    INCONCLUSIVE_STOP.

    Sightengine ≥0.8 confidence gate is preserved as a fast path.
    The supervisor only decides when to stop; app.core.verdict decides the result.
    Max 3 supervisor rounds. Investigation trace is returned for
    surfacing in the API response.
    """
    logger.info("RUNNING: %s", __file__)
    logger.info("Function: run_analysis_with_fallback()")
    from app.detectors.sightengine import analyze_with_sightengine

    # Agent lookup by capability key
    agent_map: dict[str, Agent] = {
        "analysis_agent": analysis_agent,
        "analysis_fb1": analysis_fb1,
        "analysis_fb2": analysis_fb2,
    }

    model_name_map: dict[str, str] = {
        "analysis_agent": settings.primary_model,
        "analysis_fb1": settings.fallback1_model,
        "analysis_fb2": settings.fallback2_model,
    }

    # Primary supervisor first, then the text-only fallback
    supervisor_agents = [create_gemini_supervisor_agent(), create_supervisor_agent()]
    supervisor_agent = supervisor_agents[0]

    # ── Investigation state ────────────────────────────────────────
    state = InvestigationState()
    state.file_type = file_type
    state.reasoning_log = []

    # ── Sightengine REST API ──────────────────────────────────────
    sightengine_was_configured = sightengine_permitted()
    se_images = analysis_frames if analysis_frames else ([image_for_analysis] if image_for_analysis else None)
    logger.info("SIGHTENGINE CHECK: sightengine_was_configured=%s se_images=%s",
                sightengine_was_configured,
                "present (%d images)" % len(se_images) if se_images else "None")
    sightengine_verdict: dict[str, Any] | None = None
    if sightengine_was_configured and se_images:
        logger.info("Trying Sightengine with %d image(s)...", len(se_images))
        try:
            if len(se_images) == 1:
                se_verdict = await analyze_with_sightengine(
                    image_bytes=se_images[0],
                    mime_type=analysis_mime,
                    timeout=settings.request_timeout_seconds,
                )
            else:
                se_verdict = await analyze_video_frames(
                    frames=se_images,
                    mime_type=analysis_mime,
                    timeout=settings.request_timeout_seconds,
                )
            logger.info("SIGHTENGINE RAW RESPONSE: %s",
                        json.dumps(se_verdict, indent=2, default=str))
            se_verdict = sanitize_result(se_verdict)
            if se_verdict["verdict"] != "error":
                sightengine_verdict = se_verdict
                logger.info("Sightengine succeeded: verdict=%s confidence=%.2f frames=%d",
                            sightengine_verdict.get("verdict", "?"),
                            sightengine_verdict.get("confidence", 0),
                            len(se_images))
            else:
                logger.warning("Sightengine FAILED — returned error: %s",
                               se_verdict.get("error", "unknown"))
        except Exception as exc:
            logger.warning("Sightengine FAILED: %s", str(exc).split('\n')[0][:200])
            print(f"\n=== SIGHTENGINE FAILED (will still enter supervisor loop) ===")
    else:
        logger.info("Sightengine not configured, not allowed for this request, or no image (configured=%s se_images=%s)",
                    sightengine_was_configured, bool(se_images))

    # ── Sightengine fast path: ≥0.8 confidence → return directly ──
    if sightengine_verdict is not None:
        se_confidence = sightengine_verdict.get("confidence", 0.0)
        if se_confidence >= 0.8:
            logger.info("Sightengine clear verdict (conf=%.4f >= 0.8) — returning directly",
                        se_confidence)
            state.reasoning_log.append(
                f"Sightengine returned verdict={sightengine_verdict.get('verdict')} "
                f"conf={se_confidence:.2f} (≥0.8) — returned directly, no supervisor needed"
            )
            state.final_verdict = sightengine_verdict
            state.converged = True
            state.rounds_completed = 0
            print(f"\n>>> ANALYSIS PATH: Sightengine fast path (conf={se_confidence:.2f} >= 0.8)")
            print(f">>> Returning verdict={sightengine_verdict.get('verdict')} conf={se_confidence:.2f}")
            return sightengine_verdict, "sightengine", False, {
                "rounds_completed": 0,
                "providers_tried": [],
                "evidence_table": [{
                    "round": 0, "capability": "sightengine", "source": DETECTOR,
                    "verdict": sightengine_verdict.get("verdict"),
                    "confidence": se_confidence,
                    "analysis_summary": sightengine_verdict.get("evidence", "Sightengine direct verdict"),
                }],
                "reasoning_log": state.reasoning_log,
                "converged": True,
            }

        # Sightengine < 0.8 — add to evidence for supervisor
        state.reasoning_log.append(
            f"Sightengine returned verdict={sightengine_verdict.get('verdict')} "
            f"conf={se_confidence:.2f} (<0.8) — will be evaluated by supervisor"
        )

    # ── Nothing that can detect manipulation is available ──────────
    if sightengine_verdict is None and not vision_fallback_usable(model_permitted):
        logger.warning("No detector available — returning an explicit no-result")
        state.reasoning_log.append("No detector available — no authenticity analysis was performed")
        verdict = no_detector_verdict()
        state.final_verdict = verdict
        return verdict, "none", False, build_investigation_trace(state)

    # The detector's result is evidence, but is not shown to the other models:
    # an opinion formed after seeing it would not be independent.
    if sightengine_verdict is not None:
        state.providers_tried.append("sightengine")
        state.evidence_table.append({
            "round": 0,
            "capability": "sightengine",
            "source": DETECTOR,
            "verdict": sightengine_verdict["verdict"],
            "confidence": sightengine_verdict["confidence"],
            "analysis_summary": sightengine_verdict.get("analysis_summary", ""),
            "conflicting_evidence": sightengine_verdict.get("conflicting_evidence", []),
        })

    def finish(reason: str) -> tuple[dict[str, Any], str, bool, dict[str, Any]]:
        """Decide in code from the evidence. `reason` only records why the loop ended."""
        table = state.evidence_table
        verdict = decide_verdict(table, sightengine_verdict)
        if verdict is None:  # every provider failed: nothing was weighed
            verdict, used = no_detector_verdict(), "none"
        elif verdict["verdict"] in ("real", "fake"):
            agreeing = [e["capability"] for e in table if e["verdict"] == verdict["verdict"]]
            used = DETECTOR if DETECTOR in agreeing else ", ".join(
                dict.fromkeys(capability_to_model_name(c) for c in agreeing))
        else:
            used = capability_to_model_name(table[-1]["capability"])
        state.final_verdict = verdict
        state.converged = verdict["verdict"] in ("real", "fake")
        log_reasoning(state, state.rounds_completed, reason, verdict.get("evidence") or verdict.get("analysis_summary", ""))
        logger.info("Verdict decided (%s): %s conf=%.2f", reason, verdict["verdict"], verdict["confidence"])
        return verdict, used, True, build_investigation_trace(state)

    # ── Supervisor loop ───────────────────────────────────────────
    max_rounds = 3
    convergence_status: str | None = None

    for rounds_completed in range(1, max_rounds + 1):
        state.rounds_completed = rounds_completed

        # Build supervisor context (convergence_status fed as context, not override)
        supervisor_context = build_supervisor_context(
            investigation_state=state,
            sightengine_verdict=sightengine_verdict,
            forensic_context=forensic_context or {},
            convergence_status=convergence_status,
        )

        # === STAGE 6: SUPERVISOR INPUT ===
        print(f"\n{'='*60}")
        print(f"STAGE 6 — SUPERVISOR INPUT (round {rounds_completed})")
        print(f"{'='*60}")
        print(supervisor_context)
        print(f"{'='*60}\n")

        # ── Run supervisor (Gemini) ────
        logger.info("Running supervisor (round %d)...", rounds_completed)
        _m2 = supervisor_agent.model if hasattr(supervisor_agent, 'model') else None
        model_name = _m2 if isinstance(_m2, str) else str(getattr(_m2, 'model', 'unknown')) if _m2 is not None else 'unknown'
        print(f"\n=== SUPERVISOR: calling model (round {rounds_completed}) ===")
        print(f"  Model: {model_name}")
        import time as _time
        _t0 = _time.time()
        supervisor_decision: dict[str, Any] | None = None
        try:
            supervisor_text, ok, supervisor_model_used = await _run_supervisor_with_fallback(
                supervisor_context,
                supervisor_agents,
                timeout=settings.request_timeout_seconds,
                max_retries=settings.max_retries_primary,
            )
            _elapsed = _time.time() - _t0

            if supervisor_text and supervisor_text.strip():
                print(f"=== SUPERVISOR RAW OUTPUT (round {rounds_completed}, {_elapsed:.1f}s, ok={ok}, model={supervisor_model_used}) ===")
                print(supervisor_text)
                print("=== END SUPERVISOR RAW OUTPUT ===")
                logger.info("========== SUPERVISOR RAW OUTPUT (round %d) ==========", rounds_completed)
                logger.info(supervisor_text)
                logger.info("======================================================")
            else:
                print(f"=== SUPERVISOR EMPTY/FAILED (round {rounds_completed}, {_elapsed:.1f}s, ok={ok}) ===")

            if ok and supervisor_text and supervisor_text.strip():
                supervisor_decision = clean_supervisor_decision(extract_supervisor_json(supervisor_text))
            else:
                logger.warning("Supervisor round %d returned empty or failed (ok=%s)",
                               rounds_completed, ok)
        except Exception:
            logger.exception("Supervisor execution failed (round %d)", rounds_completed)

        if supervisor_decision is None:
            state.reasoning_log.append(f"Round {rounds_completed}: Supervisor returned invalid output")
            return finish("SUPERVISOR_UNAVAILABLE")
        state.reasoning_log.append(
            f"Round {rounds_completed}: Supervisor decision: "
            f"{supervisor_decision['action']} — {supervisor_decision['reasoning'][:200]}"
        )
        decision = supervisor_decision["action"]

        if decision == "CONCLUDE" and needs_another_source(state.evidence_table):
            # One provider's opinion cannot decide a case, so ask an independent one if possible.
            used_sources = {e["source"] for e in state.evidence_table}
            for cap, key in CAPABILITY_TO_AGENT_KEY.items():
                if evidence_source(cap) not in used_sources and model_permitted(model_name_map[key]):
                    decision, supervisor_decision["capability"] = "GET_SECOND_OPINION", cap
                    state.reasoning_log.append(f"Round {rounds_completed}: one source only — asking {cap}")
                    break

        if decision in ("CONCLUDE", "INCONCLUSIVE_STOP"):
            return finish(decision)

        if decision == "GET_SECOND_OPINION":
            capability_id = supervisor_decision["capability"]
            if CAPABILITY_TO_AGENT_KEY.get(capability_id) not in agent_map:
                state.reasoning_log.append(
                    f"Round {rounds_completed}: unknown capability '{capability_id}' requested"
                )
                return finish("INVALID_REQUEST")
            else:
                agent_key = CAPABILITY_TO_AGENT_KEY[capability_id]
                provider_agent = agent_map[agent_key]
                logger.info("Supervisor round %d: GET_SECOND_OPINION — running %s",
                            rounds_completed, capability_id)
                log_reasoning(state, rounds_completed, "GET_SECOND_OPINION", (
                    f"Selected: {capability_id}. "
                    f"{supervisor_decision.get('reasoning', '')[:200]}"
                ))

                try:
                    analysis_text, ok = await run_agent_safe(
                        provider_agent,
                        analysis_prompt, image_for_analysis, analysis_mime,
                        timeout=settings.request_timeout_seconds,
                        max_retries_on_rate_limit=settings.max_retries_primary,
                    )

                    # === STAGE 4: ANALYSIS RAW RESPONSE ===
                    print(f"\n{'='*60}")
                    print(f"STAGE 4 — ANALYSIS RAW RESPONSE ({capability_id})")
                    print(f"{'='*60}")
                    print(f"ok={ok}, text_length={len(analysis_text)}")
                    if analysis_text and analysis_text.strip():
                        print(analysis_text)
                    else:
                        print("(empty response)")
                    print(f"{'='*60}\n")

                    if ok and analysis_text.strip():
                        parsed = extract_json(analysis_text)

                        # === STAGE 5: PARSED ANALYSIS JSON ===
                        print(f"\n{'='*60}")
                        print(f"STAGE 5 — PARSED ANALYSIS JSON ({capability_id})")
                        print(f"{'='*60}")
                        if parsed is not None:
                            print(json.dumps(parsed, indent=2))
                        else:
                            print("extract_json returned None (invalid JSON)")
                        print(f"{'='*60}\n")

                        opinion = parse_opinion(parsed)
                        if opinion is not None:
                            state.providers_tried.append(capability_id)
                            state.evidence_table.append({
                                "round": rounds_completed,
                                "capability": capability_id,
                                "source": evidence_source(capability_id),
                                **opinion,
                            })
                            logger.info("  %s succeeded: verdict=%s conf=%.2f",
                                        capability_id, opinion["verdict"], opinion["confidence"])

                            # ── Convergence check (context only, NOT decision) ──
                            convergence_status = check_convergence(state)
                            if convergence_status:
                                logger.info("Convergence status for round %d: %s",
                                            rounds_completed, convergence_status)
                            continue

                        logger.warning("%s returned no valid verdict", capability_id)
                    logger.warning("%s FAILED", capability_id)
                    state.reasoning_log.append(
                        f"Round {rounds_completed}: {capability_id} failed or returned no valid verdict"
                    )
                except Exception as exc:
                    logger.warning("%s FAILED: %s", capability_id, str(exc).split('\n')[0][:200])
                    state.reasoning_log.append(
                        f"Round {rounds_completed}: {capability_id} error: {str(exc).split(chr(10))[0][:120]}"
                    )

    return finish("MAX_ROUNDS")
