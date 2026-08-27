# Remotion Composer — Scene & Overlay Cheat Sheet

Authoritative list of `cut.type` and `overlay.type` values the `Explainer` composition accepts. Each row maps to a dispatch case in `src/Explainer.tsx`.

When you add a new component, append it here and in `src/components/index.ts`.

---

## EducationalChapter composition

Full-lesson compositor for the educational-chapter pipeline (`id="EducationalChapter"` in `Root.tsx`).

- **HARD RULE — learner text:** All learner-facing text (titles, subtitles, educational overlays, equations, questions, answers, labels, captions) is rendered by Remotion / deterministic overlays. Generative image/video models must never paint educational text into pixels.
- **Subject layers:** `SubjectEduLayer` is a **dispatcher only**. It sequences existing SCENE_TYPES cut/overlay components from `animationPlan` (built in `lib/educational_chapter/subject_animation.py`). It does **not** add a second caption, transition, chart, or text system — CC stays on `CaptionOverlay`.
- **Visual polish (6.1):** `SectionTitle` / `StatReveal` auto-correct light/dark contrast via `backgroundColor`. ProgressBar and CalloutBox are never stacked — prefer `remotionCutType` (ProgressBar or Callout), suppress the other.
- **Props builder:** `lib/educational_chapter/remotion_compose.py`
- **Timing:** audio-led — title cards use **probed TTS/WAV duration** (not package `max_duration`). Shot durations come from Step 4 timelines. `calculateEducationalChapterMetadata` derives `durationInFrames` from shots. Animation events, educational text, and captions share the same audio-led timeline.
- **Transitions:** `TransitionSeries` + `@remotion/transitions` (fade/slide) on the visual track. Sequence durations are inflated by outgoing transition length so `sum(seq) - sum(trans) = sum(audio)`. Narration audio and CC stay on absolute `Sequence`s.
- **CC ownership:** Remotion `CaptionOverlay` (burned) + chapter-absolute SRT/VTT under `renders/captions/`; soft track muxed with stream copy. Does **not** depend on section FFmpeg burn/mux for the Remotion path.
- **Engine switch:** `EDUCATIONAL_COMPOSE_ENGINE=remotion|ffmpeg|auto` (default `auto`). FFmpeg section-stitch remains the fallback.
- **Media fit:** CSS `object-fit` cover/contain inside the composition; prefer native `assets/videos` / `assets/images` (not `videos_normalized`).
- **One final render:** Remotion → `final_chapter.mp4` (no stitch of section intermediates on the Remotion path).

### `animationPlan.mode` → existing SCENE_TYPES

| `mode` | Domain | `remotionCutType` | `remotionOverlayType` | Components reused |
|---|---|---|---|---|
| `story_motion` | story_english | `anime_scene` | `section_title` | `AnimeScene`, `SectionTitle`, `StatReveal` (keyword cue) |
| `vocab_reveal` | vocabulary | `stat_card` | `callout` | `StatCard`, `CalloutBox`, `SectionTitle` |
| `grammar_build` | grammar | `callout` | `section_title` | `CalloutBox`, `ComparisonCard`, `SectionTitle` |
| `math_steps` | mathematics | `progress_bar` | `callout` | `ProgressBar`, `CalloutBox`, `StatCard`, `SectionTitle` |
| `process_diagram` | science_evs | `progress_bar` | `callout` | `ProgressBar`, `CalloutBox`, `SectionTitle` |
| `map_timeline` | social_science | `callout` | `stat_reveal` | `CalloutBox`, `StatReveal`, `SectionTitle` |
| `gk_flow` | gk | `callout` | `section_title` | `CalloutBox`, `ComparisonCard`, `SectionTitle` |
| `edu_card` | general | `text_card` | `section_title` | `TextCard`, `CalloutBox`, `SectionTitle` |

**Reuse policy:** extend an existing cut/overlay type before adding a new one. Document any genuinely new type in this file and export it from `src/components/index.ts` + Explainer/`EducationalChapter` dispatch.

Render:

```bash
npx remotion render remotion-composer/src/index.tsx EducationalChapter out.mp4 --props=path/to/remotion_chapter_props.json
```

---

## Cut types (`cut.type`)

| `type` | Component | Required fields | Common fields | Purpose |
|---|---|---|---|---|
| *(none — video)* | `OffthreadVideo` | `source` (path to mp4) | `source_in_seconds`, `animation` (zoom-in, ken-burns), `in_seconds`, `out_seconds` | Play an MP4 clip directly |
| *(none — image)* | `Img` | `source` (path to png/jpg) | `animation`, `in_seconds`, `out_seconds` | Play a still with Ken Burns |
| `text_card` | `TextCard` | `text` | `fontSize`, `backgroundVideo`, `backgroundOverlay`, `color` | Large-typography beat |
| `hero_title` | `HeroTitle` | `text` | `heroSubtitle`, `backgroundVideo`, `backgroundOverlay` | Title/end card |
| `stat_card` | `StatCard` | `stat` | `subtitle`, `accentColor`, `backgroundVideo` | A single big number |
| `callout` | `CalloutBox` | `text` | `callout_type` (info/warning/tip/quote), `title`, `backgroundVideo` | Boxed message with bullets |
| `comparison` | `ComparisonCard` | `leftLabel`, `leftValue`, `rightLabel`, `rightValue` | `title`, `backgroundColor` | Side-by-side compare |
| `bar_chart` | `BarChart` | `chartData` | `chartAnimation`, `showValues`, `showGrid`, `backgroundVideo` | Animated bars |
| `line_chart` | `LineChart` | `chartSeries` | `chartAnimation`, `xLabel`, `yLabel`, `showMarkers` | Animated line |
| `pie_chart` | `PieChart` | `chartData` | `donut`, `centerLabel`, `centerValue`, `showLegend` | Pie / donut |
| `kpi_grid` | `KPIGrid` | `chartData` | `title`, `columns`, `chartAnimation` | 2–4 column KPI grid |
| `progress_bar` | `ProgressBar` | `progress` | `progressLabel`, `progressColor`, `progressSegments` | Animated progress |
| `anime_scene` | `AnimeScene` | `images` (list) | `particles`, `lightingFrom`, `lightingTo`, `vignette` | Still-image anime scene with particles + camera motion |
| **`terminal_scene`** | **`TerminalScene`** | **`steps`** (list of cmd/out/pause/pill) | **`terminalTitle`, `prompt`, `accentColor`** | **Synthetic terminal animation — NO real capture needed. See [`.agents/skills/synthetic-screen-recording/SKILL.md`](../.agents/skills/synthetic-screen-recording/SKILL.md)** |
| **`screenshot_scene`** | **`ScreenshotScene`** | **`backgroundImage`** (path in `public/`), **`screenshotSteps`** (list of overlays) | **`screenshotSize` (natural px w/h), `cursorStartAt`, `accentColor`** | **Approach-1 synthetic UI — drop any screenshot, animate scripted overlays on top (cursor, click_pulse, type_into, bubble_append, typing_dots, highlight_box, callout_balloon). Viewer-indistinguishable from a real recording for 15–30s focused demos. Coordinates are normalized (0–1) against the contain-fit rect. See [`.agents/skills/synthetic-ui-recording/SKILL.md`](../.agents/skills/synthetic-ui-recording/SKILL.md) (planned).** |

---

## Overlay types (`overlay.type`)

| `type` | Component | Required fields | Common fields | Purpose |
|---|---|---|---|---|
| `section_title` | `SectionTitle` | `text` | `accentColor`, `position` (top-left, etc.) | Tiny section label |
| `stat_reveal` | `StatReveal` | `text` | `subtitle`, `accentColor`, `position` | Corner stat badge |
| `hero_title` | `HeroTitle` (as overlay) | `text` | `subtitle` | Full-frame title overlay |
| **`provider_chip`** | **`ProviderChip`** | **`providers`** (list of strings) | **`cycleSeconds`, `position`, `accentColor`, `label`** | **Rotating badge that cycles through provider names — used in AI-generated-motion scenes to show which model produced the clip** |

---

## Adding a new scene type

1. Create the React component in `src/components/MyScene.tsx`. Use `interpolate(frame, [inFrame, outFrame], [from, to])` and `spring(...)` for motion. Read `useCurrentFrame()` and `useVideoConfig()`.
2. Export it in `src/components/index.ts`.
3. Add the `type` to the `Cut` interface in `src/Explainer.tsx` (and any new prop fields).
4. Add a dispatch case in `SceneRenderer`:
   ```tsx
   if (cut.type === "my_scene" && cut.mySceneData) {
     return maybeWrapWithBg(<MyScene ... />);
   }
   ```
5. Document it in this file. That's what makes it discoverable to the next agent.

## Existing synthetic-UI components

Currently only `TerminalScene` exists. The pattern generalizes — likely candidates to add next, if a pipeline needs them:

- `ChatTranscript` — Claude/Cursor/GPT chat-bubble timeline with typing animation
- `EditorScene` — VS Code-style code editor with syntax highlight + cursor motion
- `PrReview` — GitHub PR diff view with inline-comment reveals
- `SlackThread` — Slack thread with avatars + reaction pops
- `TicketBoard` — Jira / Linear card moving across columns

Pattern: follow `TerminalScene.tsx` — a `steps` list of timeline primitives, cursor-advancing durations, spring-based reveals, optional non-blocking pills/badges.
