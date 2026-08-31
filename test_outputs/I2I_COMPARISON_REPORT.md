# I2I Character Identity Comparison Test
**Date:** August 26, 2026  
**Reference:** `swami_flux_t2i.png`  
**Goal:** Find which model maintains character identity best in I2I transformations

---

## Test Setup

### Reference Character
- **Character:** Swami (~70, white beard, saffron robes, red tilak)
- **Original Setting:** Modern classroom with children at desks
- **Pose:** Seated meditation (lotus position)
- **Expression:** Closed eyes, serene

### Target Scene (New Prompt)
```
children's educational storybook illustration, warm natural lighting, 
Indian primary-school setting, soft cinematic color, no text, no letters, 
no captions. Location: peaceful hermitage by flowing river, traditional 
thatched-roof hut, lush green trees, morning golden light. Characters: 
Swami (~70, white beard, saffron robes) sitting on ground teaching; 
young devotee (24, thin mustache, white kurta) sitting respectfully 
listening. Framing: medium shot, eye_level angle. Character lock 
[CHAR_SWAMI]: exact same face, age, beard, clothing as reference 
sheet — no redesign, no age shift. Action: Swami gestures gently 
while speaking, devotee listens attentively.
```

---

## Results

### Test A: Flux Dev (Strength 0.45 - High)
**File:** `scene_flux_high_strength_i2i.png`

**Character Preservation: 7/10**
- ✅ White beard maintained
- ✅ Saffron robes maintained  
- ✅ Red tilak maintained
- ✅ Age appropriate (~70)
- ⚠️ Eyes are open (ref had closed eyes)
- ⚠️ Face is slightly different (more angular)
- ❌ Added glasses (not in reference)
- ❌ Added jewelry/beads (not in reference)

**Scene Transformation:**
- ❌ Kept classroom setting (didn't transform to hermitage)
- ✅ Maintained children presence
- ➕ Added props (bowl, mala beads)

**Verdict:** Reasonable character preservation with some artistic liberties. Higher strength allowed more deviation.

---

### Test B: Flux Dev (Strength 0.25 - Low)  
**File:** `scene_flux_low_strength_i2i.png`

**Character Preservation: 9.5/10** ⭐ **WINNER**
- ✅ White beard - EXACT match
- ✅ Saffron robes - EXACT match
- ✅ Red tilak - preserved
- ✅ Closed eyes - maintained
- ✅ Serene expression - maintained
- ✅ Facial structure - very close to reference
- ✅ Age - consistent with reference
- ✅ Pose - meditation posture preserved

**Scene Transformation:**
- ❌ Kept classroom setting (didn't transform to hermitage)
- ✅ Maintained children presence
- ✅ Minimal changes to environment

**Verdict:** BEST character identity preservation. Very minimal deviation from reference. Lower strength = better character lock.

---

### Test C: Qwen Edit
**File:** `scene_qwen_i2i.png`

**Character Preservation: 5/10**
- ✅ White beard present
- ✅ Saffron robes present
- ⚠️ Face changed significantly (rounder, different features)
- ⚠️ Eyes open (gesturing pose)
- ❌ Lost the specific facial identity from reference
- ❌ Different age appearance (looks younger/healthier)

**Scene Transformation:**
- ✅ ACTUALLY transformed to outdoor hermitage! (thatched hut, river, trees)
- ✅ Added young devotee (followed prompt)
- ✅ Changed pose to teaching gesture (followed prompt)
- ✅ Outdoor setting with morning light
- ✅ Children sitting on ground in outdoor setting

**Verdict:** Qwen FOLLOWED THE PROMPT better than Flux (transformed the scene correctly), but LOST the specific character identity. Prioritized scene transformation over character preservation.

---

## Key Findings

### Character Identity Preservation Ranking
1. **🥇 Flux Low Strength (0.25)** - 9.5/10
   - Best for maintaining exact character features
   - Minimal deviation from reference
   - Lower strength = better character lock
   
2. **🥈 Flux High Strength (0.45)** - 7/10
   - Reasonable preservation with some artistic changes
   - Higher strength allowed more interpretation
   
3. **🥉 Qwen Edit** - 5/10
   - Lost specific character identity
   - Prioritized scene transformation over character preservation

### Model Behavior Differences

**Flux (v7 API):**
- Prioritizes character preservation over prompt
- Lower strength = more faithful to reference
- Keeps reference setting even when prompt asks for different location
- **Use when:** Character consistency is critical

**Qwen Edit:**
- Prioritizes prompt following over character preservation  
- Transforms scene completely to match new prompt
- Treats reference as "style guide" not "character lock"
- **Use when:** Scene transformation is more important than exact character match

---

## Recommendations for Production

### For Character Consistency (Storybook Series)
**Use: Flux Dev with Strength 0.20-0.30**
- Maintains character identity across scenes
- Predictable, reliable transformations
- Best for character-driven narratives

### For Scene Diversity
**Use: Qwen Edit**
- Better at interpreting complex scene descriptions
- More willing to transform environments
- Good for concept exploration

### Hybrid Approach
1. Use **Flux Low Strength** for character reference sheet generation
2. Use **Qwen** for environmental/scene variations with style consistency
3. Use **Flux** for final character-locked production frames

---

## Cost & Performance

| Model | Generation Time | API Cost | Character Lock Quality |
|-------|----------------|----------|----------------------|
| Flux High (0.45) | ~27s | $0.04 | Good |
| Flux Low (0.25) | ~12s | $0.04 | Excellent ⭐ |
| Qwen Edit | ~21s | $0.04 | Fair |

**Note:** Enterprise models (Flux Klein, Flux 2 Dev) require Enterprise API key and were not tested.

---

## Visual Comparison

### Reference vs Results

**Original Reference:**
![Reference](swami_flux_t2i.png)

**Flux High Strength (0.45):**
![Flux High](scene_flux_high_strength_i2i.png)

**Flux Low Strength (0.25):** ⭐ **Best Match**
![Flux Low](scene_flux_low_strength_i2i.png)

**Qwen Edit:**
![Qwen](scene_qwen_i2i.png)

---

## Conclusion

**WINNER: Flux Dev with Strength 0.25**

For storybook production where Swami's character identity must remain consistent across scenes, use **Flux Dev (v7 API) with strength 0.20-0.30**. This provides the best balance of character preservation while still allowing minimal scene adaptations.

The lower strength setting is the key to maintaining character identity in I2I transformations.
