# I2I Character Identity Test - Quick Summary

## 🏆 WINNER: Flux Dev @ Strength 0.25

**Character Preservation Score: 9.5/10**

### What We Tested
- **Goal:** Find which model keeps Swami's face/identity consistent when changing scenes
- **Reference:** Swami in classroom (modern school setting)
- **Target:** Transform to outdoor hermitage scene by river

### Results Summary

| Model | Strength | Character Match | Scene Change | Speed | Rating |
|-------|----------|----------------|--------------|-------|--------|
| **Flux Low** ⭐ | 0.25 | ✅ 9.5/10 | ❌ Minimal | 12s | **BEST** |
| Flux High | 0.45 | ⚠️ 7/10 | ❌ Minimal | 27s | Good |
| Qwen Edit | N/A | ❌ 5/10 | ✅ Complete | 21s | Fair |

### Key Finding

**Lower strength = Better character lock**
- Flux @ 0.25: Almost perfect character preservation
- Flux @ 0.45: Some artistic changes (glasses, different eyes)
- Qwen: Transformed scene well BUT changed character face significantly

### Recommendation

**For Storybook Production:**
```
Model: Flux Dev (v7 API)
Strength: 0.20 - 0.30
Why: Best character consistency across scenes
```

**Trade-off:**
- Flux = Character identity priority (keeps face, minimal scene change)
- Qwen = Scene transformation priority (changes scene, modifies face)

### Visual Proof

**Reference (Original):**
- Modern classroom
- Closed eyes, serene
- Specific facial features

**Flux Low (0.25):** ⭐
- Kept classroom (didn't change scene much)
- ✅ EXACT same face, beard, expression
- ✅ Character identity locked

**Qwen:**
- Changed to outdoor hermitage (followed prompt)
- ❌ Different face, younger appearance
- Lost character identity

### Production Config

```python
{
  "model_id": "flux",
  "strength": 0.25,  # Lower = better character lock
  "prompt": "...",
  "init_image": ["character_reference.png"]
}
```

### Next Steps
1. Use Flux @ 0.25 for scene variations
2. Test 0.20 if 0.25 still changes too much
3. Consider Qwen only for concept exploration, not production
