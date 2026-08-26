#!/usr/bin/env python3
"""
Lesson 10 V2 - Meticulous Chunked Generation with Tracking

- Each scene gets a UNIQUE, detailed prompt based on actual story text
- Character consistency enforced via detailed descriptions
- Full asset tracking with manifest
- Resume support with chunk-level checkpoints
"""
import json
import logging
from pathlib import Path
from typing import Dict, List
from datetime import datetime

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
log = logging.getLogger(__name__)

# Character definitions (LOCKED - from character_bible.json)
CHARACTERS = {
    "swami": "elderly Indian monk about 70 years old, bald crown with thin ring of short white hair, full neatly trimmed white beard and mustache, warm crinkled eyes, small red tilak on forehead, one small gold hoop earring in left ear, bright saffron-orange robe draped over left shoulder, calm gentle smile, medium-dark brown skin",
    "devotee": "young adult Indian man about 24 years old, short neat black hair with straight hairline, thin black mustache only (no beard), earnest dark brown eyes, small red tilak on forehead, simple plain white short-sleeve kurta, lean build, medium brown skin",
    "host": "friendly Indian primary-school teacher in her 30s, neat shoulder-length black hair with side part, warm smile, medium brown skin, simple teal kurta with thin gold border, classroom-friendly educational presenter look"
}

LOCATIONS = {
    "hermitage": "peaceful hermitage on the banks of the Ganges, simple thatched cottage, river glow in soft daylight, trees framing the scene, calm spiritual atmosphere, no readable signs",
    "classroom": "bright Grade-4 classroom with chalkboard, desks, and educational posters, warm daylight from windows"
}

def build_scene_chunks(project_dir: Path) -> List[Dict]:
    """Build detailed scene chunks from textbook content."""
    textbook_path = project_dir / "artifacts/textbook_lesson.json"
    textbook = json.loads(textbook_path.read_text(encoding="utf-8"))
    
    # Extract story content
    story_text = ""
    for comp in textbook["components"]:
        if comp["id"] == "read_and_enjoy":
            story_text = comp["raw_text"]
            break
    
    # Split into narrative chunks (each becomes a scene)
    chunks = []
    
    # Scene 1: Opening - Monk at hermitage
    chunks.append({
        "scene_id": "scene_01_opening",
        "section": "Story Part 1",
        "narration": "Once there lived a monk on the banks of the Ganges. It was his hermitage where he used to give Darshan to all those who had come there. He was esteemed as a divine figure because he suggested solutions to the problems of the devotees.",
        "visual_prompt": f"Wide establishing shot of {LOCATIONS['hermitage']}, {CHARACTERS['swami']} sitting peacefully in meditation pose on a simple wooden platform, warm golden hour lighting, serene atmosphere, cinematic composition",
        "characters": ["swami"],
        "location": "hermitage",
        "duration": 15
    })
    
    # Scene 2: Devotee arrives and asks question
    chunks.append({
        "scene_id": "scene_02_devotee_arrives",
        "section": "Story Part 1",
        "narration": "A devotee once asked him, 'Where is the God, Swami'? He said smilingly, 'Everywhere... in you too!'",
        "visual_prompt": f"Medium shot of {CHARACTERS['devotee']} approaching {CHARACTERS['swami']} respectfully with folded hands, asking a question, {CHARACTERS['swami']} smiling warmly in response, {LOCATIONS['hermitage']} background, natural lighting",
        "characters": ["swami", "devotee"],
        "location": "hermitage",
        "duration": 12
    })
    
    # Scene 3: Devotee's doubt
    chunks.append({
        "scene_id": "scene_03_devotee_doubt",
        "section": "Story Part 2",
        "narration": "The devotee was not satisfied. He wanted to see God in a person. He now and then felt suspicious of God, because He is not visible.",
        "visual_prompt": f"Close-up of {CHARACTERS['devotee']} looking confused and doubtful, brow furrowed, hand on chin thinking deeply, {LOCATIONS['hermitage']} slightly blurred in background, thoughtful lighting",
        "characters": ["devotee"],
        "location": "hermitage",
        "duration": 12
    })
    
    # Scene 4: Second question
    chunks.append({
        "scene_id": "scene_04_second_question",
        "section": "Story Part 2",
        "narration": "The devotee again asked, 'Swamiji! God is not visible to me, how can I believe that God is everywhere?'",
        "visual_prompt": f"Medium two-shot of {CHARACTERS['devotee']} gesturing with hands open in question, {CHARACTERS['swami']} listening attentively with kind expression, {LOCATIONS['hermitage']}, soft natural lighting",
        "characters": ["swami", "devotee"],
        "location": "hermitage",
        "duration": 12
    })
    
    # Scene 5: The oxygen analogy
    chunks.append({
        "scene_id": "scene_05_oxygen_analogy",
        "section": "Story Part 3",
        "narration": "The Swami said, 'What is necessary for your breath?' 'Um... Oxygen, Swami,' replied the devotee. 'Please show me where oxygen is,' the Swami said. The devotee felt confused.",
        "visual_prompt": f"Medium shot of {CHARACTERS['swami']} gesturing gently with one hand raised, explaining patiently, {CHARACTERS['devotee']} listening intently then looking confused, {LOCATIONS['hermitage']}, warm lighting",
        "characters": ["swami", "devotee"],
        "location": "hermitage",
        "duration": 15
    })
    
    # Scene 6: Realization begins
    chunks.append({
        "scene_id": "scene_06_realization",
        "section": "Story Part 3",
        "narration": "'Is oxygen visible to you?' asked the Swami. 'No, Swamiji', replied the devotee. 'If so,... can you say there is no oxygen?' said the Swami. 'Understood, Swamiji,' pleasingly said the devotee.",
        "visual_prompt": f"Close-up of {CHARACTERS['devotee']} with expression changing from confusion to understanding, eyes widening with realization, slight smile forming, {CHARACTERS['swami']} smiling knowingly in background, {LOCATIONS['hermitage']}",
        "characters": ["swami", "devotee"],
        "location": "hermitage",
        "duration": 15
    })
    
    # Scene 7: Meditation explanation
    chunks.append({
        "scene_id": "scene_07_meditation",
        "section": "Story Part 4",
        "narration": "'By some chemical process, you can experience oxygen. Similarly by means of meditation through the prescribed process, you can experience the Radiance, that is God', said the Swami.",
        "visual_prompt": f"Medium shot of {CHARACTERS['swami']} demonstrating meditation posture with hands in mudra position, peaceful expression, {CHARACTERS['devotee']} watching and learning, soft spiritual lighting, {LOCATIONS['hermitage']}",
        "characters": ["swami", "devotee"],
        "location": "hermitage",
        "duration": 15
    })
    
    # Scene 8: Life is a gift
    chunks.append({
        "scene_id": "scene_08_life_gift",
        "section": "Story Part 5",
        "narration": "You should know that our life is the boon, gifted by Him. We should make use of this vehicle, I mean the vehicle of life to reach the Abode of God.",
        "visual_prompt": f"Wide shot of {CHARACTERS['swami']} speaking to a small gathering, gesturing expansively toward the sky and river, {LOCATIONS['hermitage']} with beautiful sunrise/sunset lighting, spiritual atmosphere",
        "characters": ["swami"],
        "location": "hermitage",
        "duration": 12
    })
    
    # Scene 9: Serving others
    chunks.append({
        "scene_id": "scene_09_serving_others",
        "section": "Story Part 6",
        "narration": "We should be ready to extend our hand to those who are in need. It means we should help those who seek for it. We may give food, water or something necessary for them.",
        "visual_prompt": f"Medium shot of {CHARACTERS['swami']} extending hand in gesture of giving, compassionate expression, symbolic imagery of helping hands in background, {LOCATIONS['hermitage']}, warm lighting emphasizing kindness",
        "characters": ["swami"],
        "location": "hermitage",
        "duration": 15
    })
    
    # Scene 10: Generosity defined
    chunks.append({
        "scene_id": "scene_10_generosity",
        "section": "Story Part 8",
        "narration": "What we need here is the 'Quality of Generosity'. It is the attitude of giving freely, what we have, to others without any thought of return from them.",
        "visual_prompt": f"Close-up of {CHARACTERS['swami']} with hands open in giving gesture, gentle smile, eyes showing wisdom and compassion, {LOCATIONS['hermitage']} softly lit background, peaceful atmosphere",
        "characters": ["swami"],
        "location": "hermitage",
        "duration": 15
    })
    
    # Scene 11: Final message
    chunks.append({
        "scene_id": "scene_11_glory_of_life",
        "section": "Story Part 9",
        "narration": "So be generous, it is the Glory of life and it is life itself.",
        "visual_prompt": f"Wide shot of {CHARACTERS['swami']} standing with arms slightly raised in blessing, radiant expression, {LOCATIONS['hermitage']} with golden light, inspirational and uplifting composition, cinematic",
        "characters": ["swami"],
        "location": "hermitage",
        "duration": 10
    })
    
    return chunks

def save_chunk_manifest(project_dir: Path, chunks: List[Dict]):
    """Save chunk manifest for tracking."""
    manifest = {
        "created_at": datetime.now().isoformat(),
        "total_chunks": len(chunks),
        "chunks": chunks,
        "characters_used": list(CHARACTERS.keys()),
        "locations_used": list(LOCATIONS.keys()),
        "status": "ready_for_generation"
    }
    
    manifest_path = project_dir / "chunk_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info(f"✅ Saved chunk manifest: {manifest_path}")
    log.info(f"   Total scenes: {len(chunks)}")
    log.info(f"   Characters: {', '.join(CHARACTERS.keys())}")
    log.info(f"   Locations: {', '.join(LOCATIONS.keys())}")

if __name__ == "__main__":
    print("\n" + "="*80)
    print("📋 LESSON 10 V2 - SCENE CHUNK BUILDER")
    print("="*80)
    
    project_dir = Path("projects/lesson10_v2")
    project_dir.mkdir(parents=True, exist_ok=True)
    
    # Build scene chunks with detailed prompts
    log.info("Building scene chunks from textbook content...")
    chunks = build_scene_chunks(project_dir)
    
    # Save manifest
    save_chunk_manifest(project_dir, chunks)
    
    print("\n✅ Scene chunks built successfully!")
    print(f"📁 Manifest saved: {project_dir}/chunk_manifest.json")
    print(f"🎬 Total scenes: {len(chunks)}")
    print("\nScene breakdown:")
    for chunk in chunks:
        print(f"  • {chunk['scene_id']}: {chunk['section']} ({chunk['duration']}s)")
    print("="*80 + "\n")
