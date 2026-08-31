"""Compare textbook story vs generated chapter script narrations."""
from __future__ import annotations

import json
from pathlib import Path

root = Path("projects/lesson12_step8")
tl = json.loads((root / "artifacts" / "textbook_lesson.json").read_text(encoding="utf-8"))
script = json.loads((root / "artifacts" / "script.json").read_text(encoding="utf-8"))
plan = json.loads((root / "artifacts" / "teaching_plan.json").read_text(encoding="utf-8"))

print("=== TEXTBOOK COMPONENTS ===")
for c in tl.get("components") or []:
    text = c.get("text") or c.get("content") or c.get("body") or ""
    if isinstance(text, list):
        text = "\n".join(str(x) for x in text)
    text = str(text)
    print(f"- {c.get('id')}|{c.get('type')}|{c.get('title')}|chars={len(text)}")

print("\n=== STORY / READ COMPONENTS (full text) ===")
for c in tl.get("components") or []:
    typ = str(c.get("type") or "").lower()
    title = str(c.get("title") or "").lower()
    if any(k in typ or k in title for k in ("story", "read", "passage", "narrative", "enjoy")):
        text = c.get("text") or c.get("content") or c.get("body") or ""
        if isinstance(text, list):
            text = "\n".join(str(x) for x in text)
        print(f"\n--- {c.get('id')} {c.get('type')} {c.get('title')} ---")
        print(text)

print("\n=== TEACHING PLAN SECTIONS ===")
for s in plan.get("sections") or []:
    print(
        f"- {s.get('id')}|{s.get('type')}|{s.get('title')}|src={s.get('source_component_ids')}"
    )

print("\n=== GENERATED SCRIPT SECTIONS (narration) ===")
for s in script.get("sections") or []:
    print(f"\n[{s.get('id')}] {s.get('label')} ({s.get('start_seconds')}-{s.get('end_seconds')}s)")
    print(s.get("text") or "")

# Beat-level narration from section packages if present
print("\n=== SECTION PACKAGE NARRATION BEATS (story sections) ===")
for sec in ("section-01", "section-02", "section-03"):
    pkg_path = root / "sections" / sec / "meta" / "section_package.json"
    if not pkg_path.is_file():
        print(sec, "missing package")
        continue
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    print(f"\n## {sec} title={ (pkg.get('section') or {}).get('title') }")
    for b in pkg.get("narration_beats") or []:
        print(f"  - {b.get('beat_id')}: {(b.get('narration') or '')[:200]}")
