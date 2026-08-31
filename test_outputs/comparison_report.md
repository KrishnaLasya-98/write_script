# Lesson 10 Diagnostic Test Report

**Date:** August 26, 2026  
**Purpose:** Compare models and identify issues (face drift, caption garbage, motion quality)  
**Character:** Swami (elderly Indian monk, 70 years old)

---

## Test Results Summary

| Test | Model | Status | Issues Found |
|------|-------|--------|--------------|
| **1A: Portrait T2I** | Flux 2 Dev | ✓ Generated | ⚠ Wrong setting, text visible |
| **1B: Portrait T2I** | Qwen 2.0 Pro | ✗ Failed | No API key configured |
| **2A: Scene I2I** | Flux 2 Dev I2I | ✓ Generated | ⚠ Character drift (hair) |
| **2B: Scene I2I** | Qwen I2I | ⚠ Skipped | Tool not implemented |
| **3: Close-up I2I** | Flux 2 Dev I2I | ✓ Generated | ✗ CRITICAL: Complete character drift |
| **4: Motion I2V** | Wan 2.2 | ⚠ Skipped | Needs URL upload |
| **5: Caption Burn** | Pillow overlay | ✓ Generated | ✓ Clean, no issues |

---

## Detailed Findings

### Test 1A: Swami Portrait - Flux 2 Dev T2I

**File:** `swami_flux_t2i.png`  
**Model:** flux-2-dev  
**Duration:** 20.02s

#### What Worked
- ✓ Character details captured well: white beard, saffron robes, red tilak
- ✓ Good illustration style (children's storybook aesthetic)
- ✓ Proper age representation (~70 years old)
- ✓ Warm lighting and soft colors

#### Issues Found
1. **❌ CRITICAL: Wrong Setting**
   - Prompt asked for "serene backdrop"
   - Generated: classroom with children and desks
   - This is a major prompt adherence failure

2. **❌ CRITICAL: Text Visible on Chalkboard**
   - Despite explicit "no text, no letters, no captions" instruction
   - Chalkboard has Hindi text written on it
   - This demonstrates Flux 2 Dev struggles to suppress text in background

3. **⚠ Character Hair Issue**
   - Reference says "bald crown with thin ring of short white hair on sides"
   - Generated: fuller white hair coverage
   - Minor drift, but could compound in subsequent shots

#### Recommendation
**NOT SUITABLE** for portrait generation due to:
- Poor setting interpretation
- Text suppression failure

---

### Test 1B: Swami Portrait - Qwen 2.0 Pro T2I

**File:** Not generated  
**Status:** Failed (no DASHSCOPE_API_KEY)

#### Notes
- Could not test due to missing API key
- Need to configure Alibaba Cloud DashScope access
- Would provide comparison data for T2I quality

---

### Test 2A: Scene I2I - Flux 2 Dev (strength=0.45)

**File:** `scene01_flux_i2i.png`  
**Model:** flux-2-dev (I2I mode)  
**Reference:** swami_flux_t2i.png  
**Duration:** 14.46s

#### What Worked
- ✓ Correct setting: hermitage by river with thatched hut
- ✓ Good composition: Swami and devotee positioned well
- ✓ Devotee character correct: young adult with thin mustache, white kurta
- ✓ Environmental details: lush trees, morning light, flowing river
- ✓ No visible text garbage
- ✓ Proper framing (medium shot, eye level)

#### Issues Found
1. **⚠ CHARACTER DRIFT: Hair Inconsistency**
   - Reference portrait: "bald crown with thin ring of short white hair"
   - Scene result: LONG flowing white hair down to shoulders
   - This is significant drift from the reference image
   - Face shape and beard somewhat preserved, but hair is completely different

2. **⚠ Earring Not Visible**
   - Reference mentions "one small gold hoop earring in left ear"
   - Not clearly visible in the scene (may be angle-dependent)

#### Analysis
- **Strength=0.45** allows too much variation from reference
- The I2I preserved some facial features but completely changed hairstyle
- This level of drift would break character continuity across a chapter
- May need LOWER strength (0.25-0.35) to lock identity better

#### Recommendation
**NEEDS TUNING**: Lower I2I strength to preserve reference character better.

---

### Test 3: Close-up I2I - Flux 2 Dev (continuity test)

**File:** `scene02_flux_i2i.png`  
**Model:** flux-2-dev (I2I mode)  
**Reference:** swami_flux_t2i.png  
**Duration:** 20.64s

#### What Worked
- ✓ Generated a close-up shot as requested
- ✓ Low angle composition correct
- ✓ Good illustration quality

#### Issues Found
1. **❌ CRITICAL: COMPLETE CHARACTER DRIFT**
   - Reference: Elderly Swami (~70), white beard, bald/thin white hair
   - Generated: Middle-aged man (~45), FULL BLACK HAIR, black beard
   - This is a COMPLETELY DIFFERENT PERSON
   - Red tilak present, but that's the only similarity

2. **❌ CRITICAL: Wrong Setting**
   - Prompt: "same hermitage by river"
   - Generated: classroom/gathering with children in background
   - Setting reverted to portrait 1's wrong environment

3. **❌ Expression Mismatch**
   - Reference/prompt: "warm smile while teaching"
   - Generated: exaggerated grin, almost cartoonish
   - Character personality changed

#### Analysis
This is the **worst result** of all tests. The I2I reference had ZERO effect on character preservation. Two consecutive I2I operations from the same reference produced:
- Scene 1: Elderly man with LONG white hair (drift)
- Scene 2: Middle-aged man with FULL BLACK HAIR (complete failure)

This demonstrates that **Flux 2 Dev I2I at strength=0.45 CANNOT maintain character identity** across multiple shots.

#### Recommendation
**UNSUITABLE** for multi-shot character continuity. Need alternative approach:
1. Try much lower strength (0.15-0.25)
2. Consider Qwen I2I when available
3. Or use dedicated character consistency models (e.g., FLUX.2 with LoRA)

---

### Test 4: Motion I2V - Wan 2.2

**Status:** Skipped (technical limitation)

#### Issue
- ModelsLabVideo tool requires `reference_image_url` (hosted URL)
- Cannot accept local file paths directly
- Would need to upload scene image to temporary URL first

#### Next Steps
To complete this test:
1. Upload `scene01_flux_i2i.png` to a temporary hosting service
2. Call ModelsLabVideo with the uploaded URL
3. Evaluate motion quality and character stability during animation

#### Expected Testing
- Camera movement smoothness
- Character facial consistency during motion
- Environmental animation (leaves, water)
- Whether motion introduces additional face drift

---

### Test 5: Caption Burn - Pillow Overlay

**File:** `scene01_with_caption.png`  
**Method:** PIL ImageDraw text overlay

#### What Worked
- ✓ Caption text rendered cleanly: "Once upon a time, there was a devotee who went to see his Guru."
- ✓ Black background bar for readability
- ✓ White text, properly centered
- ✓ No garbage characters or encoding issues
- ✓ Caption positioned at bottom, doesn't obscure main subjects
- ✓ Text size appropriate for 1024x576 resolution

#### Recommendation
**APPROVED**: Pillow-based caption overlay works perfectly.  
This confirms caption text should be burned in POST-GENERATION, not during image generation.

---

## Critical Findings

### 1. Face Drift is SEVERE with Flux 2 Dev I2I

**Evidence:**
- Portrait → Scene 1: Hair changed from "bald/thin white" to "long white" (moderate drift)
- Portrait → Scene 2: **COMPLETE IDENTITY CHANGE** (elderly white beard → middle-aged black beard)

**Root Cause:**
- `strength=0.45` allows too much freedom from reference
- Flux 2 Dev's I2I doesn't prioritize facial feature preservation
- Without explicit LoRA or controlNet, character identity is unstable

**Impact:**
- Multi-shot storytelling becomes impossible
- Each shot looks like a different character
- Breaks viewer immersion and narrative flow

### 2. Text Suppression Fails in Background Elements

**Evidence:**
- Test 1A: Hindi text visible on classroom chalkboard
- Despite explicit "no text, no letters, no captions" in prompt
- Even with negative prompt including "text, letters, typography"

**Root Cause:**
- Flux 2 Dev treats background details with less priority
- "no text" directive doesn't extend to environmental elements like signs/boards
- Model may interpret text as "decorative pattern" in backgrounds

**Impact:**
- Cannot trust Flux 2 Dev for scenes with:
  - Classroom settings
  - Street scenes with signage
  - Market/shop scenes with labels
  - Any environment where text might appear naturally

### 3. Setting Interpretation is Unreliable

**Evidence:**
- Test 1A: "serene backdrop" → classroom with students
- Test 3: "hermitage by river" → reverted to classroom again

**Root Cause:**
- Portrait prompts may prime the model toward "educational" settings
- Character description (teacher, guru) triggers classroom associations
- Setting descriptions get lower priority than character descriptions

**Impact:**
- Need stronger setting emphasis in prompts
- May need to generate setting first, then add characters
- Or use inpainting to place characters in pre-generated backgrounds

---

## Model Comparison

### Flux 2 Dev

**Strengths:**
- Fast generation (14-20s)
- Good illustration style for children's books
- Handles complex environmental details well
- Available with current API key

**Critical Weaknesses:**
- ❌ Character identity drift between shots (SEVERE)
- ❌ Text suppression failures in backgrounds
- ❌ Setting interpretation unreliable
- ❌ I2I reference doesn't preserve faces adequately

**Recommended Use Cases:**
- Single standalone images (no continuity needed)
- Pure landscape/environment shots (no characters)
- When speed matters more than character consistency

**NOT Recommended For:**
- Multi-shot storytelling with same characters
- Any scene requiring precise character continuity
- Educational chapter production (needs 50+ shots per lesson)

---

### Qwen 2.0 Pro (Not Tested)

**Status:** Needs DASHSCOPE_API_KEY configuration

**Expected Benefits:**
- Better Chinese/Hindi text understanding (may help with Indian settings)
- Different model architecture may handle character consistency better
- Reported to have strong prompt adherence

**Testing Priority:** HIGH
- Could be the solution to face drift issues
- Need to compare T2I quality vs Flux
- Need to implement I2I endpoint support

---

## Recommendations

### Immediate Actions

1. **❌ DO NOT USE Flux 2 Dev I2I for Lesson 10 production**
   - Character drift is too severe for multi-shot sequences
   - Will result in confusing, inconsistent visuals
   - Each shot looks like a different character

2. **✓ APPROVE Pillow caption overlay approach**
   - Clean text rendering, no garbage
   - Full control over positioning and styling
   - Reliable across all scenes

3. **⚠ CONFIGURE Qwen / DashScope API access**
   - Priority: test Qwen 2.0 Pro T2I
   - Need to compare character consistency
   - May provide better solution than Flux

### Alternative Approaches to Test

#### Option A: Lower I2I Strength
```python
# Test with much lower strength to lock identity
strength = 0.15  # vs current 0.45
```
- Pros: Simple parameter change
- Cons: May lose composition flexibility

#### Option B: Two-Stage Generation
1. Generate clean background (hermitage, river, trees)
2. Generate character separately with consistent seed
3. Composite character into background
- Pros: Full control over character vs setting
- Cons: More complex pipeline, compositing artifacts

#### Option C: Wait for Qwen I2I
1. Test Qwen 2.0 Pro T2I first
2. Implement Qwen I2I endpoint support
3. Compare character consistency vs Flux
- Pros: May solve drift natively
- Cons: Unknown timeline, requires new API integration

#### Option D: Use FLUX.2 with Character LoRA
1. Fine-tune FLUX.2 on Swami character reference sheet
2. Use LoRA in all subsequent generations
3. Character identity locked via model weights
- Pros: Industry-standard solution for character consistency
- Cons: Requires LoRA training infrastructure, more complex

---

## Cost & Performance Data

| Operation | Model | Duration | Cost | Notes |
|-----------|-------|----------|------|-------|
| Portrait T2I | Flux 2 Dev | 20.02s | ~$0.00 | Fast, but wrong setting |
| Scene I2I | Flux 2 Dev | 14.46s | ~$0.00 | Moderate drift |
| Close-up I2I | Flux 2 Dev | 20.64s | ~$0.00 | Complete drift |
| Caption overlay | PIL | <1s | $0.00 | Local processing |

**Note:** ModelsLab charges may apply; check actual billing.

---

## Next Steps

### Before Committing to Production:

1. **Configure Qwen/DashScope** (Priority 1)
   - Get API key from https://dashscope.aliyun.com/
   - Test `swami_qwen_t2i.png` generation
   - Compare portrait quality vs Flux

2. **Test Lower I2I Strengths** (Priority 2)
   ```python
   # Regenerate with tighter reference adherence
   for strength in [0.15, 0.25, 0.35]:
       generate_scene_with_strength(reference, strength)
   ```

3. **Implement Qwen I2I** (Priority 3)
   - Add I2I endpoint support to `dashscope_image.py`
   - Compare face drift vs Flux at same strength
   - Document which model preserves identity better

4. **Test Motion Generation** (Priority 4)
   - Upload scene to temporary URL
   - Run Wan 2.2 I2V test
   - Check if motion introduces additional face drift

5. **Evaluate LoRA Option** (Priority 5)
   - Research FLUX.2 character LoRA training
   - Estimate time/cost to train on Swami reference
   - Compare vs switching to Qwen

---

## Blocking Issues

### CRITICAL: Cannot Proceed with Flux 2 Dev I2I

**Reason:** Face drift between shots breaks storytelling  
**Evidence:** Test 3 produced completely different person  
**Impact:** Lesson 10 has 50+ shots; drift would be catastrophic

**Resolution Required:**
- ✓ Test Qwen models (need API key)
- ✓ Test lower I2I strengths (0.15-0.25)
- ✓ Consider LoRA training for character lock
- Choose ONE approach that maintains identity across all shots

### MEDIUM: Qwen Models Not Tested

**Reason:** No DASHSCOPE_API_KEY configured  
**Impact:** Cannot compare alternative model quality  
**Resolution:** Set `DASHSCOPE_API_KEY` in `.env` and re-run Test 1B

### LOW: Motion Quality Unknown

**Reason:** I2V test skipped (needs URL upload)  
**Impact:** Don't know if animation adds face drift  
**Resolution:** Upload scene image and complete Test 4

---

## Decision Required

**User must choose:**

1. **Fix Flux approach** (lower strength, test 0.15-0.25)
2. **Switch to Qwen** (configure API key, test today)
3. **Invest in LoRA** (more work, but industry-standard solution)
4. **Hybrid approach** (background + character compositing)

**Recommendation:** Test Qwen first (fastest path to answer), then decide.

---

## Conclusion

Flux 2 Dev I2I at strength=0.45 is **unsuitable** for Lesson 10 educational chapter production due to severe face drift. Character identity changes dramatically between shots, making multi-shot storytelling impossible.

**Caption handling is APPROVED** (clean Pillow overlay works perfectly).

**NEXT STEP:** Configure Qwen API access and test character consistency before committing to any model for production.

---

**Generated:** August 26, 2026  
**Test Suite:** `test_outputs/generate_diagnostics.py`  
**All test images:** `test_outputs/*.png`
