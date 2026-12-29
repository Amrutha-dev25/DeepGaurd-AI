"""The full pipeline without API keys: it must answer, not crash."""

from pathlib import Path

import pytest
from PIL import Image, ImageDraw


def _make_jpg(path: Path, size=(200, 200), color=(15, 23, 42)) -> Path:
    img = Image.new("RGB", size, color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([(50, 50), (150, 150)], fill=(6, 182, 212))
    img.save(str(path), "JPEG", quality=95)
    return path


class TestPipelineGracefulDegrade:
    """Without real API keys, pipeline should return inconclusive/error — not crash."""

    @pytest.mark.asyncio
    async def test_pipeline_returns_dict_on_valid_file(self, tmp_path):
        from app.investigator.pipeline import run_pipeline
        jpg = _make_jpg(tmp_path / "test.jpg")
        result = await run_pipeline(
            file_path=str(jpg),
            file_bytes=jpg.read_bytes(),
            mime_type="image/jpeg",
            filename="test.jpg",
        )
        assert isinstance(result, dict)
        assert "report_json" in result
        assert "request_id" in result
        assert "forensic_context" in result

    @pytest.mark.asyncio
    async def test_pipeline_report_has_verdict(self, tmp_path):
        from app.investigator.pipeline import run_pipeline
        jpg = _make_jpg(tmp_path / "test.jpg")
        result = await run_pipeline(
            file_path=str(jpg),
            file_bytes=jpg.read_bytes(),
            mime_type="image/jpeg",
            filename="test.jpg",
        )
        rj = result["report_json"]
        assert "verdict" in rj
        assert rj["verdict"] in ("real", "fake", "inconclusive", "error", "blocked")

    @pytest.mark.asyncio
    async def test_pipeline_returns_forensic_context(self, tmp_path):
        from app.investigator.pipeline import run_pipeline
        jpg = _make_jpg(tmp_path / "test.jpg")
        result = await run_pipeline(
            file_path=str(jpg),
            file_bytes=jpg.read_bytes(),
            mime_type="image/jpeg",
            filename="test.jpg",
        )
        fc = result.get("forensic_context", {})
        assert "exif" in fc
        assert "ela" in fc
        assert "hash" in fc
        assert "fft" in fc

    @pytest.mark.asyncio
    async def test_pipeline_returns_agent_logs(self, tmp_path):
        from app.investigator.pipeline import run_pipeline
        jpg = _make_jpg(tmp_path / "test.jpg")
        result = await run_pipeline(
            file_path=str(jpg),
            file_bytes=jpg.read_bytes(),
            mime_type="image/jpeg",
            filename="test.jpg",
        )
        logs = result.get("agent_logs", [])
        assert len(logs) >= 4

    @pytest.mark.asyncio
    async def test_pipeline_routing_logged(self, tmp_path):
        from app.investigator.pipeline import run_pipeline
        jpg = _make_jpg(tmp_path / "test.jpg")
        result = await run_pipeline(
            file_path=str(jpg),
            file_bytes=jpg.read_bytes(),
            mime_type="image/jpeg",
            filename="test.jpg",
        )
        assert "routing" in result
        routing = result["routing"]
        assert "file_type" in routing
        assert "face_present" in routing

    @pytest.mark.asyncio
    async def test_pipeline_nonexistent_file(self, tmp_path):
        from app.investigator.pipeline import run_pipeline
        result = await run_pipeline(
            file_path=str(tmp_path / "nonexistent.jpg"),
            file_bytes=b"",
            mime_type="image/jpeg",
            filename="nonexistent.jpg",
        )
        assert result["report_json"]["verdict"] in ("error", "inconclusive")
