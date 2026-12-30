"""TEST ONLY. Reports the size of a file. Not a forensic tool, and never approved."""

from app.media.validation import detect_media_type


def run(context):
    data = context.media.read_bytes()
    values = {"size_bytes": len(data), "known_type": detect_media_type(data[:32]) is not None}
    if context.arguments["detail"] == "full":
        values["first_bytes"] = list(data[: context.arguments.get("count", 4)])
    return {"observations": [{"values": values, "untrusted_text": {"start": data[:8].decode("latin-1")}}]}
