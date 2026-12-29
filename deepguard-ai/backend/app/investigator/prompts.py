"""Prompts sent to the router, analysis and report agents."""

import json
from typing import Any


def build_router_prompt(filename: str, mime_type: str, file_path: str, file_size: int) -> str:
    return (
        f"Classify this media file for the deepfake pipeline.\n"
        f"Filename: {filename}\nMIME type: {mime_type}\n"
        f"File path: {file_path}\nFile size: {file_size} bytes\n"
        f"\nCall validate_upload and detect_faces, then produce a "
        f"routing decision as JSON."
    )


def format_metadata_evidence(
    forensic_context: dict[str, Any],
    preprocessing: dict[str, Any],
) -> str:
    """Metadata facts only.

    ELA, FFT, noise and similar measurements are shown to the user but not given
    to the models: no validated range says which values indicate manipulation.
    """
    exif = forensic_context.get("exif") or {}
    lines = ["=== FILE METADATA ===", f"EXIF tags: {exif.get('tag_count', 'unavailable')}"]
    if exif.get("editing_software"):
        lines.append(f"Editing software named: {', '.join(exif['editing_software'])}")
    if exif.get("ai_generation_tools"):
        lines.append(f"AI generation tools named: {', '.join(exif['ai_generation_tools'])}")
    metadata = preprocessing.get("metadata") or {}
    for key in ("camera", "software", "creation_time"):
        if metadata.get(key):
            lines.append(f"{key.replace('_', ' ').capitalize()}: {metadata[key]}")
    return "\n".join(lines) + "\n"


def build_analysis_prompt(
    routing: dict[str, Any],
    forensic_context: dict[str, Any],
    preprocessing: dict[str, Any],
) -> str:
    metadata_block = format_metadata_evidence(forensic_context, preprocessing)
    return (
        f"Examine this image and decide if it is real, fake, or inconclusive.\n\n"
        f"=== ROUTER SUMMARY ===\n{json.dumps(routing, indent=2)}\n\n"
        f"{metadata_block}\n"
        f"=== INSTRUCTIONS ===\n"
        f"1. Examine the image visually for manipulation artifacts.\n"
        f"2. Use the metadata as context only. Missing metadata is common and is "
        f"not evidence of manipulation.\n"
        f"3. Output your verdict as JSON using the required schema."
    )


def build_report_prompt(
    verdict: dict[str, Any],
    forensic_context: dict[str, Any],
    routing: dict[str, Any],
    model_used: str,
    fallback_used: bool,
    filename: str,
) -> str:
    return (
        f"Generate a professional forensic report based on the following.\n\n"
        f"=== Analysis Verdict ===\n{json.dumps(verdict, indent=2)}\n\n"
        f"=== Supporting Tool Results ===\n{json.dumps(forensic_context, indent=2)[:3000]}\n\n"
        f"=== Pipeline Info ===\n"
        f"Model used: {model_used}\n"
        f"Fallback triggered: {fallback_used}\n"
        f"File: {filename}\nFile type: {routing.get('file_type', 'unknown')}\n"
        f"Face detected: {routing.get('face_present', False)}\n"
        f"Resolution: {routing.get('resolution', 'unknown')}\n"
        f"\nYou have access to the search_web tool. Use it if the image "
        f"is notable or controversial to find external references. "
        f"Generate a structured report. Do NOT re-decide the verdict."
    )
