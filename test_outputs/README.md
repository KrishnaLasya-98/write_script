# Lesson 10 Diagnostic Test Outputs

This directory contains diagnostic test results for comparing image/video generation models for the Lesson 10 educational chapter.

## Quick Summary

| Test | File | Status | Key Issue |
|------|------|--------|-----------|
| Portrait (Flux) | `swami_flux_t2i.png` | ✓ | ⚠ Wrong setting, text visible |
| Scene (Flux I2I) | `scene01_flux_i2i.png` | ✓ | ⚠ Hair drift from reference |
| Close-up (Flux I2I) | `scene02_flux_i2i.png` | ✓ | ❌ COMPLETE character change |
| Caption Overlay | `scene01_with_caption.png` | ✓ | ✓ Clean, works perfectly |

## Critical Finding

**Flux 2 Dev I2I cannot maintain character identity across shots.**

Evidence:
- Reference portrait: Elderly monk (~70) with white beard
- Scene 1: Same monk but with LONG white hair (moderate drift)
- Scene 2: **Middle-aged man (~45) with BLACK hair and beard** (different person!)

This level of face drift makes Flux 2 Dev I2I **unsuitable** for educational chapter production, which requires 50+ shots with consistent characters.

## Files

### Generated Images
- `swami_flux_t2i.png` - Character portrait (Flux 2 Dev T2I)
- `scene01_flux_i2i.png` - Hermitage scene (Flux 2 Dev I2I)
- `scene02_flux_i2i.png` - Close-up shot (Flux 2 Dev I2I)
- `scene01_with_caption.png` - Scene with caption overlay

### Scripts & Reports
- `generate_diagnostics.py` - Test generation script
- `comparison_report.md` - Detailed findings and recommendations

## Next Steps

1. **Configure Qwen API** - Test alternative models for character consistency
2. **Test lower I2I strengths** - Try 0.15-0.25 instead of 0.45 to lock identity
3. **Complete motion test** - Upload scene and test Wan 2.2 I2V
4. **Choose approach** - Fix Flux, switch to Qwen, or invest in LoRA training

See `comparison_report.md` for full analysis and recommendations.
