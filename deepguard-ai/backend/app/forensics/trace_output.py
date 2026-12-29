"""Prints and logs the raw measurements for debugging."""

import logging
from typing import Any

logger = logging.getLogger(__name__)


def log_forensic_summary(
    forensic_context: dict[str, Any],
    preprocessing: dict[str, Any],
) -> None:
    """Log all forensic measurements at INFO level."""
    ela = forensic_context.get("ela", {})
    fft = forensic_context.get("fft", {})
    noise = forensic_context.get("noise", {})
    comp = forensic_context.get("compression", {})
    exif = forensic_context.get("exif", {})
    jpeg = forensic_context.get("jpeg_artifacts", {})
    logger.info("=== FORENSIC SUMMARY ===")
    logger.info("ELA mean_diff=%.4f", ela.get("mean_difference", 0))
    logger.info("FFT high_freq_ratio=%.4f", fft.get("high_freq_ratio", 0))
    logger.info("Noise variance=%.2f", noise.get("noise_variance", 0))
    logger.info("Compression quality=%s", comp.get("estimated_quality", "N/A"))
    logger.info("JPEG block_boundary=%s", jpeg.get("block_boundary_ratio", "N/A"))
    logger.info("EXIF tag_count=%s", exif.get("tag_count", "N/A"))
    logger.info("EXIF editing_software=%s", exif.get("editing_software", []))
    logger.info("EXIF ai_tools=%s", exif.get("ai_generation_tools", []))
    pp_ela = preprocessing.get("ela_score")
    pp_fft = preprocessing.get("fft_mean")
    pp_dct = preprocessing.get("dct_mean")
    wavelet = preprocessing.get("wavelet", {})
    edges = preprocessing.get("edge_intensity", {})
    logger.info("Pipeline ELA_score=%s", pp_ela)
    logger.info("Pipeline FFT_mean=%s", pp_fft)
    logger.info("Pipeline DCT_mean=%s", pp_dct)
    logger.info("Wavelet LL=%.4f LH=%.4f HL=%.4f HH=%.4f",
                wavelet.get("LL", 0), wavelet.get("LH", 0),
                wavelet.get("HL", 0), wavelet.get("HH", 0))
    logger.info("Edges canny=%.4f sobel=%.4f laplacian=%.4f",
                edges.get("canny", 0), edges.get("sobel", 0),
                edges.get("laplacian", 0))
    h = forensic_context.get("hash", {})
    logger.info("SHA256=%s pHash=%s",
                h.get("sha256", "")[:16], h.get("phash", ""))
    logger.info("=== END FORENSIC SUMMARY ===")


def print_forensic_features(
    forensic_context: dict[str, Any],
    preprocessing: dict[str, Any],
) -> None:
    """Print stage 2 of the pipeline trace."""
    print(f"\n{'='*60}")
    print("STAGE 2 — FORENSIC FEATURES (raw values)")
    print(f"{'='*60}")
    _fc = forensic_context
    print(f"ELA mean_difference: {_fc.get('ela', {}).get('mean_difference', 'N/A')}")
    print(f"ELA summary: {_fc.get('ela', {}).get('summary', 'N/A')}")
    print(f"FFT high_freq_ratio: {_fc.get('fft', {}).get('high_freq_ratio', 'N/A')}")
    print(f"FFT evidence: {_fc.get('fft', {}).get('evidence', 'N/A')}")
    print(f"Noise variance (Laplacian): {_fc.get('noise', {}).get('noise_variance', 'N/A')}")
    print(f"Noise evidence: {_fc.get('noise', {}).get('evidence', 'N/A')}")
    print(f"JPEG block_boundary_ratio: {_fc.get('jpeg_artifacts', {}).get('block_boundary_ratio', 'N/A')}")
    print(f"JPEG summary: {_fc.get('jpeg_artifacts', {}).get('summary', 'N/A')}")
    print(f"Compression estimated_quality: {_fc.get('compression', {}).get('estimated_quality', 'N/A')}%")
    print(f"Compression evidence: {_fc.get('compression', {}).get('evidence', 'N/A')}")
    print(f"DCT coefficient mean: {preprocessing.get('dct_mean', 'N/A')}")
    _wv = preprocessing.get('wavelet', {})
    print(f"Wavelet LL={_wv.get('LL', 'N/A')} LH={_wv.get('LH', 'N/A')} HL={_wv.get('HL', 'N/A')} HH={_wv.get('HH', 'N/A')}")
    _ed = preprocessing.get('edge_intensity', {})
    print(f"Edge intensity canny={_ed.get('canny', 'N/A')} sobel={_ed.get('sobel', 'N/A')} laplacian={_ed.get('laplacian', 'N/A')}")
    print(f"Clone detection: {_fc.get('clones', {}).get('summary', _fc.get('clones', {}).get('evidence', 'N/A'))}")
    print(f"Face count: {_fc.get('faces', {}).get('face_count', 'N/A')}")
    print(f"Face evidence: {_fc.get('faces', {}).get('evidence', 'N/A')}")
    print(f"EXIF tag_count: {_fc.get('exif', {}).get('tag_count', 'N/A')}")
    print(f"EXIF editing_software: {_fc.get('exif', {}).get('editing_software', [])}")
    print(f"EXIF ai_tools: {_fc.get('exif', {}).get('ai_generation_tools', [])}")
    print(f"EXIF summary: {_fc.get('exif', {}).get('summary', 'N/A')}")
    _pp = preprocessing
    print(f"Pipeline ELA_score: {_pp.get('ela_score', 'N/A')}")
    print(f"Pipeline FFT_mean: {_pp.get('fft_mean', 'N/A')}")
    print(f"SHA-256: {_fc.get('hash', {}).get('sha256', 'N/A')}")
    print(f"pHash: {_fc.get('hash', {}).get('phash', 'N/A')}")
    print(f"{'='*60}\n")
