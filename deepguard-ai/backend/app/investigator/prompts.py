"""Prompts sent to the router, analysis and report agents.

No free text from the uploaded file goes into a prompt: not its name, and no
EXIF values. Anyone can write instructions there. Prompts get counts, numbers
and names from our own keyword lists instead. Server paths are left out too:
the router gets an identifier that only its own tools can resolve.

Known limit: text visible inside a picture still reaches the vision models. It
cannot change their system instructions or give them tools, but it can sway
their opinion of the picture.
"""

import json
from typing import Any


def _without_file_text(forensic_context: dict[str, Any]) -> dict[str, Any]:
    """The measurements, without the raw EXIF values."""
    context = dict(forensic_context)
    if "exif" in context:
        context["exif"] = {k: v for k, v in context["exif"].items() if k != "tags"}
    return context


def build_router_prompt(media_id: str, mime_type: str, file_size: int) -> str:
    return (
        f"Classify this media file for the deepfake pipeline.\n"
        f"Media ID: {media_id}\nMIME type: {mime_type}\nFile size: {file_size} bytes\n"
        f"\nCall validate_upload and detect_faces with this media ID, then produce a "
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
            # The value is text from the file, so only its presence is passed on.
            lines.append(f"{key.replace('_', ' ').capitalize()}: present")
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
) -> str:
    return (
        f"Generate a professional forensic report based on the following.\n\n"
        f"=== Analysis Verdict ===\n{json.dumps(verdict, indent=2)}\n\n"
        f"=== Supporting Tool Results ===\n{json.dumps(_without_file_text(forensic_context), indent=2)[:3000]}\n\n"
        f"=== Pipeline Info ===\n"
        f"Model used: {model_used}\n"
        f"Fallback triggered: {fallback_used}\n"
        f"File type: {routing.get('file_type', 'unknown')}\n"
        f"Face detected: {routing.get('face_present', False)}\n"
        f"Resolution: {routing.get('resolution', 'unknown')}\n"
        f"\nYou have access to the search_web tool. Use it if the image "
        f"is notable or controversial to find external references. "
        f"Generate a structured report. Do NOT re-decide the verdict."
    )
