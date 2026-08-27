"""Quick QA report for educational chapter Remotion props / section packages."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def qa_project(project_dir: Path) -> dict:
    project_dir = Path(project_dir)
    findings: list[dict] = []
    shots_seen: list[str] = []
    media_kinds: Counter[str] = Counter()
    cameras: Counter[str] = Counter()
    modes: Counter[str] = Counter()
    locations: list[str] = []
    characters: list[str] = []

    props_path = project_dir / "meta" / "remotion_chapter_props.json"
    if not props_path.exists():
        # try renders
        alt = list(project_dir.rglob("remotion_chapter_props.json"))
        props_path = alt[0] if alt else props_path

    if props_path.exists():
        props = _load(props_path)
        for shot in props.get("shots") or []:
            sid = str(shot.get("id") or shot.get("shotId") or "?")
            shots_seen.append(sid)
            media = shot.get("media") or {}
            kind = str(media.get("kind") or ("none" if not media.get("src") else "unknown"))
            media_kinds[kind] += 1
            plan = shot.get("animationPlan") or {}
            cam = str(plan.get("cameraMotion") or shot.get("cameraMotion") or "unset")
            cameras[cam] += 1
            mode = str(plan.get("mode") or "unset")
            modes[mode] += 1
            cont = plan.get("continuity") or shot.get("continuity") or {}
            if cont.get("location"):
                locations.append(str(cont["location"]))
            for c in cont.get("characters") or []:
                characters.append(str(c))

            # Weak / mismatched checks
            if not media.get("src") and mode == "story_motion":
                findings.append(
                    {
                        "shot_id": sid,
                        "severity": "weak",
                        "issue": "story_motion without pictorial media",
                    }
                )
            if shot.get("generativeMediaRendersText") is True:
                findings.append(
                    {
                        "shot_id": sid,
                        "severity": "mismatched",
                        "issue": "generativeMediaRendersText=true (forbidden)",
                    }
                )
            if mode in {"math_steps", "process_diagram", "vocab_reveal", "gk_flow"} and not (
                shot.get("eduOverlay") or plan.get("overlay")
            ):
                findings.append(
                    {
                        "shot_id": sid,
                        "severity": "weak",
                        "issue": f"{mode} missing educational overlay",
                    }
                )

    # Section package continuity scan
    for pkg in project_dir.rglob("section_package.json"):
        data = _load(pkg)
        for shot in data.get("shot_plan") or []:
            sid = str(shot.get("shot_id") or "?")
            vt = str(shot.get("visual_type") or "")
            if vt in {"STORY_ANIMATION", "CHARACTER_SCENE"} and not shot.get("characters"):
                findings.append(
                    {
                        "shot_id": sid,
                        "severity": "weak",
                        "issue": "character scene without characters list",
                        "section": str(pkg.parent.parent.name),
                    }
                )

    final = project_dir / "renders" / "final_chapter.mp4"
    return {
        "project": str(project_dir),
        "final_chapter_exists": final.exists(),
        "final_chapter_bytes": final.stat().st_size if final.exists() else 0,
        "shot_count": len(shots_seen),
        "media_kinds": dict(media_kinds),
        "camera_motions": dict(cameras),
        "modes": dict(modes),
        "unique_locations": sorted(set(locations)),
        "unique_characters": sorted(set(characters)),
        "findings": findings,
        "repeated_camera_ratio": (
            max(cameras.values()) / max(1, sum(cameras.values())) if cameras else 0
        ),
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: qa_chapter_visuals.py <project_dir>")
        return 2
    report = qa_project(Path(argv[1]))
    out = Path(argv[1]) / "meta" / "step61_visual_qa.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
