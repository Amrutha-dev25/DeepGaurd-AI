"""Not used by the application. Kept from the original runner.

Blended the detector's score with votes from forensic measurements. It was
switched off because its ranges were never validated; see AUDIT_REPORT.md, V4.
Do not connect it to a verdict without validating the ranges first.
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)

_AUTHENTIC_RANGES = {
    "ela_mean_difference": (0.05, 0.50),
    "noise_variance": (100, 1500),
    "fft_high_freq_ratio": (0.001, 0.05),
    "compression_quality": (75, 98),
    "dct_coefficient_mean": (0.5, 5.0),
    "wavelet_hh_energy": (0.001, 0.05),
    "edge_intensity_canny": (0.01, 0.10),
}


def _fuse_confidence(
    verdict: dict[str, Any],
    forensic_context: dict[str, Any],
    preprocessing: dict[str, Any],
) -> float:
    """Fuse Sightengine verdict confidence with forensic evidence agreement.

    If forensic evidence supports the verdict, confidence is boosted.
    If forensic evidence contradicts the verdict, confidence is reduced.

    Returns a fused confidence score in [0.0, 1.0].
    """
    base_conf = verdict.get("confidence", 0.5)
    v = verdict.get("verdict", "inconclusive")

    # Compute forensic evidence scores
    forensic_fake_signals = 0
    forensic_real_signals = 0
    forensic_total = 0

    # ELA: high mean diff suggests tampering
    ela = forensic_context.get("ela", {})
    ela_diff = ela.get("mean_difference")
    if ela_diff is not None:
        forensic_total += 1
        if ela_diff > 1.5:
            forensic_fake_signals += 1
        elif ela_diff < 0.5:
            forensic_real_signals += 1

    # FFT: high high-freq ratio suggests upsampling/AI artifacts
    fft = forensic_context.get("fft", {})
    fft_hf = fft.get("high_freq_ratio")
    if fft_hf is not None:
        forensic_total += 1
        if fft_hf > 0.6:
            forensic_fake_signals += 1
        elif fft_hf < 0.3:
            forensic_real_signals += 1

    # Noise: high variance can indicate artifacts
    noise = forensic_context.get("noise", {})
    noise_var = noise.get("noise_variance")
    if noise_var is not None:
        forensic_total += 1
        if noise_var > 5000:
            forensic_fake_signals += 1
        elif noise_var < 500:
            forensic_real_signals += 1

    # Compression: low quality can indicate re-encoding
    comp = forensic_context.get("compression", {})
    comp_q = comp.get("estimated_quality")
    if comp_q is not None:
        forensic_total += 1
        if comp_q < 50:
            forensic_fake_signals += 1
        elif comp_q > 90:
            forensic_real_signals += 1

    # EXIF: missing tags can indicate manipulation
    exif = forensic_context.get("exif", {})
    tag_count = exif.get("tag_count")
    if tag_count is not None:
        forensic_total += 1
        if tag_count == 0:
            forensic_fake_signals += 1
        elif tag_count > 5:
            forensic_real_signals += 1

    # Metadata: editing software detected
    editor = exif.get("editing_software", [])
    if editor:
        forensic_total += 1
        forensic_fake_signals += 1

    # Wavelet HH anomaly from preprocessing
    wavelet = preprocessing.get("wavelet", {})
    hh = wavelet.get("HH")
    if hh is not None:
        forensic_total += 1
        if hh < 0:
            forensic_fake_signals += 1
        elif hh > 5:
            forensic_real_signals += 1

    if forensic_total == 0:
        return base_conf

    # Forensic agreement ratio (0..1, where 1 = all signals agree with verdict)
    if v == "fake":
        agreement = forensic_fake_signals / max(forensic_total, 1)
    elif v == "real":
        agreement = forensic_real_signals / max(forensic_total, 1)
    else:
        # inconclusive — forensic signals can't help much
        return round(base_conf, 4)

    # Fuse: blend base confidence with forensic agreement
    # If they agree, confidence increases toward the higher of the two
    # If they disagree, confidence moves toward the midpoint
    if agreement > 0.5:
        fused = max(base_conf, agreement * 0.9 + 0.1)
    else:
        fused = base_conf * 0.5 + agreement * 0.3

    logger.info(
        "Confidence fusion: base=%.4f forensic_agreement=%.4f "
        "(fake_signals=%d real_signals=%d total=%d) => fused=%.4f",
        base_conf, agreement,
        forensic_fake_signals, forensic_real_signals, forensic_total,
        fused,
    )

    return round(min(1.0, max(0.0, fused)), 4)
