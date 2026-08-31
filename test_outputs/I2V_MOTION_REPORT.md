# I2V Motion Test Report - Wan 2.2 (BLOCKED by Quota)

**Date:** 2026-08-26  
**Base Image:** `scene_flux_low_strength_i2i.png` (Winner from I2I comparison)  
**Target Model:** Wan 2.2 I2V  
**Status:** ⚠️ BLOCKED - API Quota Exhausted

---

## Executive Summary

The I2V motion test for Lesson 10 character consistency was **blocked by API quota limits** on the ModelsLab account. The test infrastructure is working correctly (image upload successful, API calls properly formatted), but video generation cannot proceed without resolving the quota issue.

---

## Test Plan Overview

### Goal
Verify animation quality and character consistency across 3 motion scenarios representing typical Lesson 10 content:

1. **Teaching Dialogue** - Swami gesturing while speaking (most common scene type)
2. **Emotional Reaction** - Close-up devotee facial expression change
3. **Environmental Atmosphere** - Establishing shot with camera pan

### Technical Specification
- **Model:** Wan 2.2 I2V (or fallback to Wan 2.6 / LTX 2.3)
- **Duration:** 5 seconds per video
- **Resolution:** 1080P (720p for Wan models)
- **Frame Rate:** 24fps (cinematic)
- **Frames:** 120 (5s × 24fps)

---

## What Worked

### 1. Base Image Selection ✓
- Successfully identified winning I2I image: `scene_flux_low_strength_i2i.png`
- Image quality suitable for I2V input
- Character consistency preserved from original prompt

### 2. Image Upload ✓
- Successfully uploaded base image to ModelsLab CDN
- Received valid image URL: `https://pub-3626123a908346a7a8be8d9295f44e26.r2.dev/temp/6a8eb6fc73f4e9.41370685.png`
- Upload endpoint working correctly: `/api/v6/image_editing/base64_to_url`

### 3. Motion Prompt Engineering ✓
Crafted 3 scenario-specific prompts with:
- **Camera movement** descriptions (push-in, dolly, pan)
- **Character motion** details (gesture, expression change, environmental)
- **Atmospheric** elements (lighting, mood, pacing)
- **Anti-drift** negative prompts (morphing face, character drift)

---

## What Blocked Progress

### API Quota Exhaustion 🚫

**Error Message:**
```
'You have exhausted your third party access for this month, 
please fund your wallet to continue using this model'
```

**Models Tested:**
1. **wan2.6-i2v** - Quota exhausted ❌
2. **ltx-2.3** - Quota exhausted ❌

Both v7 fusion API models failed with the same quota error.

---

## Technical Findings

### 1. Model Availability Discovery

| Model ID | API Endpoint | Status | Notes |
|----------|--------------|--------|-------|
| `wan2.2` | v6 Ultra (`/video/img2video_ultra`) | Not Found | Tool forces Ultra endpoint |
| `wan2.6-i2v` | v7 Fusion (`/video-fusion/image-to-video`) | Quota Blocked | Explicitly documented |
| `ltx-2.3` | v6 Ultra / v7 Fusion | Quota Blocked | Default I2V model |

**Key Discovery:** The `ModelsLabVideo` tool has logic that forces `wan2.2` to use the Ultra endpoint even when `api_variant="v7"` is specified, because `wan2.2` is in the `_ULTRA_MODELS` set. The v7 fusion endpoint returned `"not_found"` for `wan2.2`.

### 2. API Endpoint Structure

**v6 Ultra Endpoints:** (wan2.2, ltx-2.3)
- Image-to-Video: `POST /api/v6/video/img2video_ultra`
- Text-to-Video: `POST /api/v6/video/text2video_ultra`

**v7 Fusion Endpoints:** (wan2.6-i2v, seedance-i2v, veo2, veo3, sora-2)
- Image-to-Video: `POST /api/v7/video-fusion/image-to-video`
- Text-to-Video: `POST /api/v7/video-fusion/text-to-video`
- Fetch Results: `POST /api/v7/video-fusion/fetch/{id}`

### 3. Prompt Strategy

Each scenario included:

**Camera Directives:**
- Scenario 1: "Slow gentle push-in camera movement"
- Scenario 2: "Camera slowly dollies in on devotee's face"
- Scenario 3: "Gentle slow pan right across peaceful scene"

**Motion Intensity:**
- Teaching: Subtle gestures, minimal motion
- Reaction: Micro-expressions, head tilt
- Environment: Natural ambient motion (leaves, water)

**Anti-Drift Negative Prompt:**
```
blurry, distorted, inconsistent character, flicker, 
morphing face, character drift, text, watermark
```

---

## Next Steps to Unblock

### Option 1: Fund ModelsLab Wallet (Recommended)
**Action:** Add credits to ModelsLab account  
**Cost:** ~$0.20 per video × 3 = $0.60 minimum  
**Timeline:** Immediate after funding  
**Pros:** 
- Can test Wan 2.6 (closest to Wan 2.2)
- Production-ready solution
- Known working endpoint

**How:**
1. Log into ModelsLab dashboard
2. Navigate to Billing/Wallet
3. Add minimum credits ($5-10 recommended)
4. Re-run the test script: `python test_outputs/generate_i2v_tests.py`

### Option 2: Use Alternative Provider
**Action:** Switch to Seedance 2.5, Kling, or Luma for I2V  
**Cost:** Varies by provider (check quotas)  
**Timeline:** Requires new API setup  
**Pros:**
- May have available quota
- Different motion quality characteristics

**Available I2V Providers in OpenMontage:**
- `seedance_video` - Seedance 2.0/2.5
- `kling_video` - Kling 1.6
- `wan_video` - Wan 2.2 direct API (if different quota)
- `minimax_video` - Minimax H3

### Option 3: Wait for Quota Reset
**Action:** Wait until monthly quota resets  
**Timeline:** Unknown (depends on billing cycle)  
**Pros:** No additional cost  
**Cons:** Delays production testing

---

## Recommended Path Forward

**Priority 1:** Fund ModelsLab wallet with $10 to enable immediate testing

**Priority 2:** Run the prepared test:
```bash
cd test_outputs
python generate_i2v_tests.py
```

**Priority 3:** Review outputs for:
- Camera movement smoothness
- Character face stability (no morphing)
- Gesture naturalness
- Environmental motion quality

**Priority 4:** Document findings in production report with:
- Motion quality scores (1-10)
- Character consistency assessment
- Comparison to reference expectations
- Production recommendation (use/don't use)

---

## Test Infrastructure Ready

### Generated Assets

**Script:** `test_outputs/generate_i2v_tests.py`
- Parallel execution (3 videos simultaneously)
- Automatic image upload
- Model fallback logic (wan2.6-i2v → ltx-2.3)
- Comprehensive error handling
- JSON results export

**Prompts:** Scenario-specific motion descriptions
- Scenario 1: Teaching dialogue with hand gestures
- Scenario 2: Close-up emotional reaction
- Scenario 3: Environmental establishing shot

**Output Paths:**
- `test_outputs/i2v_scenario1_teaching.mp4`
- `test_outputs/i2v_scenario2_reaction.mp4`
- `test_outputs/i2v_scenario3_environment.mp4`

---

## Technical Details for Reference

### Image Upload Endpoint
```bash
POST https://modelslab.com/api/v6/image_editing/base64_to_url
Content-Type: application/json

{
  "key": "YOUR_API_KEY",
  "init_image": "data:image/png;base64,{base64_string}"
}
```

**Response:**
```json
{
  "status": "success",
  "output": ["https://pub-3626123a908346a7a8be8d9295f44e26.r2.dev/temp/{id}.png"]
}
```

### I2V Generation Parameters Used

```json
{
  "operation": "image_to_video",
  "model": "wan2.6-i2v",  // or ltx-2.3
  "api_variant": "v7",
  "reference_image_url": "{uploaded_image_url}",
  "prompt": "{scenario_prompt}",
  "negative_prompt": "blurry, distorted, inconsistent character...",
  "fps": 24,
  "num_frames": 120,
  "timeout_seconds": 900
}
```

---

## Quality Assessment Checklist (Pending)

Once videos are generated, evaluate:

### Scenario 1: Teaching Dialogue
- [ ] Camera push-in smooth and professional?
- [ ] Hand gesture natural and organic?
- [ ] Character face stable during motion (no morphing)?
- [ ] Devotee remains still and attentive?

### Scenario 2: Emotional Reaction
- [ ] Facial expression changes smooth and natural?
- [ ] Eye movement convincing?
- [ ] Character identity stable during emotion?
- [ ] Camera movement enhances intimacy?

### Scenario 3: Environmental Atmosphere
- [ ] Camera pan smooth with natural motion blur?
- [ ] Environmental elements animate naturally (leaves, water)?
- [ ] Parallax depth feels cinematic?
- [ ] Atmospheric mood maintained throughout?

---

## Conclusion

**Status:** Test infrastructure is ready and validated. Video generation blocked only by API quota.

**Blocker Type:** Billing/quota limit (not technical failure)

**Resolution:** Fund ModelsLab wallet to proceed with testing

**Estimated Time to Complete:** 10-15 minutes after funding (5 min generation + review)

**Ready for Production?** Cannot determine until quota resolved and videos generated.

---

## Files Generated

1. `generate_i2v_tests.py` - Test generation script
2. `i2v_generation_results.json` - Execution log (quota error captured)
3. `I2V_MOTION_REPORT.md` - This report

**Base Image:** `scene_flux_low_strength_i2i.png` (1024×1024, character-consistent)

---

*Report prepared by: OpenMontage Agent*  
*Parent Task: Lesson 10 Educational Chapter Production*  
*Next Action: Fund wallet or select alternative provider*
