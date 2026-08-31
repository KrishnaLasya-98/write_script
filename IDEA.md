# Project Overview & Goal

### Overview
You are building an **Automated AI Educational Video Generation System** tailored for primary school textbooks (Classes 1–5 across Math, Science, English, GK, and EVS). 

The system automates video production by converting raw chapter PDFs/scripts into fully edited, synchronized educational videos using a hybrid AI and programmatic rendering pipeline:
* **ModelsLab API:** Generates dynamic base images and Image-to-Video (I2V) character animations (`Wan 2.2 I2V`, `Krea 2 Turbo`, `Minimax`).
* **Remotion Framework:** Composites video timelines, manages scene sequencing, renders kinetic subtitles, and generates visual text/diagram overlays.
* **TTS & Audio Processing:** Aligns word-level speech-to-text timing with character motion and subtitle cards.
* **FFmpeg Pipeline:** Stitches individual section renders into a final unified chapter MP4 deliverable (`final_chapter.mp4`).

---

### Key Goals
* **Automate Script-to-Video Workflow:** Convert book chapters directly into structured section videos (Warm-Up, Reading, Vocab, Grammar, Discussion) with zero manual video editing.
* **Maintain Dynamic Character Consistency:** Eliminate legacy hardcoded assets (`character.py`) in favor of dynamic, chapter-scoped character bibles using seed-based prompting.
* **Ensure Zero AI Text Corruption:** Strictly enforce programmatic text/math/graph rendering in Remotion layers, prohibiting burned-in text on AI-generated background images.
* **Achieve True Motion:** Implement real character animation via Image-to-Video models, completely eliminating static camera zooms (Ken Burns effects).
* **Smart Content Routing:** Automatically route narrative beats to AI video models and structural exercises (Grammar tables, Vocab lists, Math equations) to Remotion UI cards.
* **Deliver Proof-of-Concept:** Validate the full pipeline based on input PDF and chapters in the PDF.
