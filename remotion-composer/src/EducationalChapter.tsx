/**
 * EducationalChapter — one Remotion composition for a full educational lesson.
 *
 * Timing is audio-led: each shot's durationSeconds comes from measured TTS.
 * Visuals use TransitionSeries (duration-inflated so total == audio sum).
 * Audio + closed captions stay on the absolute audio timeline.
 * Educational text is a separate Remotion overlay layer (SubjectEduLayer).
 *
 * HARD RULE: All learner-facing text (titles, overlays, equations, Q&A, labels,
 * captions) is rendered by Remotion — never by generative image/video pixels.
 *
 * Media is fitted with CSS object-fit inside the compositor — no pre-resize.
 */
import React from "react";
import {
  AbsoluteFill,
  Audio,
  CalculateMetadataFunction,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { TransitionSeries, linearTiming } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { slide } from "@remotion/transitions/slide";
import { AnimeScene, type CameraMotion } from "./components/AnimeScene";
import { CaptionOverlay, type WordCaption } from "./components/CaptionOverlay";
import { TextCard } from "./components/TextCard";
import { CalloutBox } from "./components/CalloutBox";
import { SectionTitle } from "./components/SectionTitle";
import { BarChart } from "./components/charts/BarChart";
import {
  SubjectEduLayer,
  type AnimationPlan,
} from "./components/edu/SubjectEduLayer";
import { resolveAsset } from "./lib/resolveAsset";
import { resolveTheme, type ThemeConfig } from "./Root";

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

export type EduVisualType =
  | "STORY_ANIMATION"
  | "CHARACTER_SCENE"
  | "ROLEPLAY"
  | "EDUCATIONAL_TEXT"
  | "QUIZ"
  | "TABLE"
  | "DIAGRAM"
  | "MOTION_GRAPHIC"
  | string;

export type ShotTransition = "fade" | "slide" | "zoom" | "none";

export interface EduMediaRef {
  kind: "video" | "image";
  src: string;
  /** CSS object-fit — compositor-only scale/crop. */
  fit?: "cover" | "contain";
}

export interface EduOverlaySpec {
  kind?: string;
  heading?: string;
  title?: string;
  body?: string;
  text?: string;
  lines?: string[];
  word?: string;
  definition?: string;
  question?: string;
  answer?: string;
  chartData?: Array<{ label: string; value: number }>;
}

export interface EducationalShot {
  id: string;
  sectionId: string;
  visualType: EduVisualType;
  /** Absolute start on the chapter audio timeline (seconds). */
  startSeconds: number;
  /** Measured TTS / audio duration for this shot (seconds). */
  durationSeconds: number;
  media?: EduMediaRef;
  audioSrc?: string;
  cameraMotion?: CameraMotion;
  transitionIn?: ShotTransition;
  /** Incoming transition length; 0 = cut. Content-derived, not fixed chapter. */
  transitionDurationSeconds?: number;
  eduOverlay?: EduOverlaySpec | null;
  narrationEvents?: Array<{
    atSeconds: number;
    type: string;
    payload?: Record<string, unknown>;
  }>;
  animationPlan?: AnimationPlan | null;
  /** Always remotion_deterministic for learner-facing text. */
  learnerTextRenderer?: string;
  generativeMediaRendersText?: boolean;
}

export interface EducationalChapterProps {
  [key: string]: unknown;
  title?: string;
  fps?: number;
  width?: number;
  height?: number;
  theme?: string;
  shots: EducationalShot[];
  /** Step 4 word-level CC — chapter-absolute milliseconds. */
  captions: WordCaption[];
  /** Optional single mixed narration bed (prefer per-shot audioSrc). */
  narrationAudioSrc?: string;
  useTransitionSeries?: boolean;
  /** Binding: generative models must never paint learner text. */
  learnerTextRenderer?: string;
  learnerTextPolicy?: string;
  generativeMediaRendersText?: boolean;
}

const IMAGE_EXTS = [".png", ".jpg", ".jpeg", ".webp", ".bmp"];

function isImageSrc(src: string): boolean {
  const lower = src.toLowerCase();
  return IMAGE_EXTS.some((ext) => lower.endsWith(ext));
}

function transitionFramesFor(
  shot: EducationalShot,
  fps: number
): number {
  const kind = shot.transitionIn || "none";
  if (kind === "none") return 0;
  const sec =
    typeof shot.transitionDurationSeconds === "number"
      ? shot.transitionDurationSeconds
      : Math.min(0.35, Math.max(0.12, Number(shot.durationSeconds || 0) * 0.18));
  if (sec <= 0) return 0;
  return Math.max(1, Math.round(sec * fps));
}

function presentationFor(kind: ShotTransition | undefined) {
  if (kind === "slide") return slide();
  // zoom uses fade presentation; ken-burns/camera handles scale inside the shot
  if (kind === "fade" || kind === "zoom") return fade();
  return fade();
}

// ---------------------------------------------------------------------------
// Metadata — duration from shot audio, never hard-coded
// ---------------------------------------------------------------------------

export const calculateEducationalChapterMetadata: CalculateMetadataFunction<
  EducationalChapterProps
> = async ({ props }) => {
  const shots = props.shots || [];
  const fps = Math.max(1, Number(props.fps) || 30);
  const width = Number(props.width) || 1920;
  const height = Number(props.height) || 1080;

  let totalSeconds = 0;
  for (const shot of shots) {
    const end =
      Number(shot.startSeconds || 0) + Number(shot.durationSeconds || 0);
    if (end > totalSeconds) totalSeconds = end;
  }
  // Tiny pad so the last caption page can finish — derived from content.
  const pad = shots.length
    ? Math.min(0.35, Math.max(0.05, totalSeconds * 0.01))
    : 1;
  const durationInFrames = Math.max(1, Math.ceil((totalSeconds + pad) * fps));

  return {
    fps,
    width,
    height,
    durationInFrames,
  };
};

// ---------------------------------------------------------------------------
// Media layer — fit/crop only here
// ---------------------------------------------------------------------------

const FittedMedia: React.FC<{
  media: EduMediaRef;
  cameraMotion?: CameraMotion;
  durationSeconds: number;
}> = ({ media, cameraMotion, durationSeconds }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const fit = media.fit || "cover";
  const src = resolveAsset(media.src);
  const frames = Math.max(1, Math.round(durationSeconds * fps));
  const progress = interpolate(frame, [0, frames], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  let scale = 1;
  let tx = 0;
  let ty = 0;
  const motion = cameraMotion || "ken-burns";
  if (motion === "zoom-in" || motion === "ken-burns") scale = 1 + progress * 0.12;
  else if (motion === "zoom-out") scale = 1.12 - progress * 0.12;
  else if (motion === "pan-left" || motion === "parallax") tx = -progress * 4;
  else if (motion === "pan-right") tx = progress * 4;
  else if (motion === "drift-up") ty = -progress * 3;
  else if (motion === "drift-down") ty = progress * 3;

  const entrance = spring({
    frame,
    fps,
    config: { damping: 18, stiffness: 90 },
  });

  const style: React.CSSProperties = {
    width: "100%",
    height: "100%",
    objectFit: fit,
    transform: `scale(${scale}) translate(${tx}%, ${ty}%)`,
    opacity: entrance,
  };

  if (media.kind === "image" || isImageSrc(media.src)) {
    return (
      <AbsoluteFill style={{ overflow: "hidden", background: "#0a0a12" }}>
        <Img src={src} style={style} />
      </AbsoluteFill>
    );
  }

  return (
    <AbsoluteFill style={{ overflow: "hidden", background: "#0a0a12" }}>
      <OffthreadVideo src={src} style={style} muted />
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// Educational overlay layer (NOT closed captions)
// ---------------------------------------------------------------------------

const EducationalOverlayLayer: React.FC<{
  overlay: EduOverlaySpec;
  visualType: string;
  theme: ThemeConfig;
  events?: EducationalShot["narrationEvents"];
}> = ({ overlay, visualType, theme, events }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const revealAt = (events || []).find((e) => e.type === "reveal_overlay");
  const revealFrame = revealAt
    ? Math.round(Math.max(0, revealAt.atSeconds) * fps)
    : Math.round(0.15 * fps);
  if (frame < revealFrame) return null;

  const vt = (visualType || "").toUpperCase();
  const heading =
    overlay.heading || overlay.title || overlay.word || overlay.question || "";
  const body =
    overlay.body ||
    overlay.text ||
    overlay.definition ||
    overlay.answer ||
    (overlay.lines || []).join(" · ") ||
    "";

  if (overlay.chartData && overlay.chartData.length > 0) {
    return (
      <AbsoluteFill style={{ justifyContent: "center", alignItems: "center" }}>
        <div style={{ width: "70%", height: "55%" }}>
          <BarChart
            data={overlay.chartData}
            animationStyle="grow-up"
            showValues
            showGrid
          />
        </div>
      </AbsoluteFill>
    );
  }

  if (vt === "QUIZ" || overlay.kind === "comprehension") {
    return (
      <CalloutBox
        type="tip"
        title={heading || "Think"}
        text={body || overlay.question || ""}
        textColor={theme.textColor}
        containerBackgroundColor="transparent"
        backgroundColor={theme.surfaceColor}
        borderColor={theme.accentColor}
        fontFamily={theme.bodyFont}
      />
    );
  }

  if (vt === "TABLE" || overlay.kind === "grammar") {
    return (
      <CalloutBox
        type="info"
        title={heading || "Remember"}
        text={body}
        textColor={theme.textColor}
        containerBackgroundColor="transparent"
        backgroundColor={theme.surfaceColor}
        borderColor={theme.primaryColor}
        fontFamily={theme.bodyFont}
      />
    );
  }

  if (
    vt === "EDUCATIONAL_TEXT" ||
    vt === "MOTION_GRAPHIC" ||
    vt === "DIAGRAM" ||
    overlay.kind
  ) {
    // Reuse SCENE_TYPES callout + section_title — no ad-hoc text system.
    return (
      <AbsoluteFill>
        {heading ? (
          <SectionTitle
            title={heading}
            accentColor={theme.accentColor}
            textColor={theme.textColor}
            backgroundColor={theme.backgroundColor}
            position="top-left"
          />
        ) : null}
        <CalloutBox
          type="info"
          title={heading || "Remember"}
          text={body || "…"}
          textColor={theme.textColor}
          containerBackgroundColor="transparent"
          backgroundColor={theme.surfaceColor}
          borderColor={theme.primaryColor}
          fontFamily={theme.bodyFont}
        />
      </AbsoluteFill>
    );
  }

  return null;
};

// ---------------------------------------------------------------------------
// Shot visual (no audio — audio is absolute for TransitionSeries safety)
// ---------------------------------------------------------------------------

const ShotVisual: React.FC<{
  shot: EducationalShot;
  theme: ThemeConfig;
}> = ({ shot, theme }) => {
  const vt = (shot.visualType || "").toUpperCase();
  const storyLike =
    vt === "STORY_ANIMATION" ||
    vt === "CHARACTER_SCENE" ||
    vt === "ROLEPLAY" ||
    !vt;

  const media = shot.media;
  const useAnime =
    storyLike &&
    media &&
    (media.kind === "image" || isImageSrc(media.src));

  // Subject modes that own the full educational plate (SCENE_TYPES comps via SubjectEduLayer).
  // Do not also paint TextCard with shot.id underneath.
  const mode = shot.animationPlan?.mode || "";
  const subjectOwnsPlate =
    mode === "vocab_reveal" ||
    mode === "grammar_build" ||
    mode === "math_steps" ||
    mode === "process_diagram" ||
    mode === "map_timeline" ||
    mode === "gk_flow";

  // Generative stills/video are pictorial only — learner text is Remotion overlays.
  const fallbackOverlay =
    shot.eduOverlay && !shot.animationPlan?.mode ? (
      <EducationalOverlayLayer
        overlay={shot.eduOverlay}
        visualType={shot.visualType}
        theme={theme}
        events={shot.narrationEvents}
      />
    ) : shot.eduOverlay &&
      (shot.animationPlan?.mode === "edu_card" ||
        shot.animationPlan?.mode === "story_motion") ? (
      <EducationalOverlayLayer
        overlay={shot.eduOverlay}
        visualType={shot.visualType}
        theme={theme}
        events={shot.narrationEvents || shot.animationPlan?.events}
      />
    ) : null;

  return (
    <AbsoluteFill style={{ background: theme.backgroundColor }}>
      {useAnime && media ? (
        <AnimeScene
          images={[media.src]}
          animation={
            (shot.animationPlan?.cameraMotion as CameraMotion) ||
            shot.cameraMotion ||
            "parallax"
          }
          sceneDurationSeconds={shot.durationSeconds}
          backgroundColor={theme.backgroundColor}
          vignette
        />
      ) : media ? (
        <FittedMedia
          media={media}
          cameraMotion={
            (shot.animationPlan?.cameraMotion as CameraMotion) ||
            shot.cameraMotion
          }
          durationSeconds={shot.durationSeconds}
        />
      ) : subjectOwnsPlate ? (
        // Solid Remotion background — SubjectEduLayer paints learner text.
        <AbsoluteFill style={{ background: theme.backgroundColor }} />
      ) : (
        // Deterministic Remotion text card — never a generative title plate.
        <TextCard
          text={
            shot.eduOverlay?.heading ||
            shot.eduOverlay?.word ||
            shot.eduOverlay?.question ||
            shot.id
          }
          backgroundColor={theme.backgroundColor}
          color={theme.textColor}
        />
      )}

      <SubjectEduLayer
        plan={shot.animationPlan}
        theme={theme}
        fallback={fallbackOverlay}
      />
    </AbsoluteFill>
  );
};

/**
 * TransitionSeries total = sum(seqDur) - sum(trans).
 * Inflate each sequence by its *outgoing* transition so:
 *   sum(audio + tOut) - sum(tOut) = sum(audio)
 * Audio + CC remain on absolute Sequences keyed to startSeconds.
 */
const VisualTransitionTrack: React.FC<{
  shots: EducationalShot[];
  theme: ThemeConfig;
}> = ({ shots, theme }) => {
  const { fps } = useVideoConfig();

  return (
    <TransitionSeries>
      {shots.map((shot, index) => {
        const audioFrames = Math.max(1, Math.round(shot.durationSeconds * fps));
        const next = shots[index + 1];
        const tOut = next ? transitionFramesFor(next, fps) : 0;
        const seqFrames = audioFrames + tOut;
        const tIn = transitionFramesFor(shot, fps);
        const kind = shot.transitionIn || "none";

        return (
          <React.Fragment key={shot.id}>
            {index > 0 && tIn > 0 && kind !== "none" ? (
              <TransitionSeries.Transition
                presentation={presentationFor(kind)}
                timing={linearTiming({ durationInFrames: tIn })}
              />
            ) : null}
            <TransitionSeries.Sequence durationInFrames={seqFrames}>
              <ShotVisual shot={shot} theme={theme} />
            </TransitionSeries.Sequence>
          </React.Fragment>
        );
      })}
    </TransitionSeries>
  );
};

const AbsoluteVisualTrack: React.FC<{
  shots: EducationalShot[];
  theme: ThemeConfig;
}> = ({ shots, theme }) => {
  const { fps } = useVideoConfig();
  return (
    <>
      {shots.map((shot) => {
        const from = Math.round(shot.startSeconds * fps);
        const duration = Math.max(1, Math.round(shot.durationSeconds * fps));
        return (
          <Sequence key={shot.id} from={from} durationInFrames={duration}>
            <ShotVisual shot={shot} theme={theme} />
          </Sequence>
        );
      })}
    </>
  );
};

// ---------------------------------------------------------------------------
// Main composition
// ---------------------------------------------------------------------------

export const EducationalChapter: React.FC<EducationalChapterProps> = (props) => {
  const { shots = [], captions = [], narrationAudioSrc } = props;
  const { fps } = useVideoConfig();
  const theme = resolveTheme(props as Record<string, unknown>);

  const ordered = [...shots].sort(
    (a, b) => Number(a.startSeconds) - Number(b.startSeconds)
  );

  const useTS =
    props.useTransitionSeries !== false &&
    ordered.some((s) => transitionFramesFor(s, fps) > 0);

  return (
    <AbsoluteFill style={{ background: theme.backgroundColor }}>
      {useTS ? (
        <VisualTransitionTrack shots={ordered} theme={theme} />
      ) : (
        <AbsoluteVisualTrack shots={ordered} theme={theme} />
      )}

      {/* Narration audio — absolute audio-led timeline (master) */}
      {ordered.map((shot) => {
        if (!shot.audioSrc) return null;
        const from = Math.round(shot.startSeconds * fps);
        const duration = Math.max(1, Math.round(shot.durationSeconds * fps));
        return (
          <Sequence
            key={`audio-${shot.id}`}
            from={from}
            durationInFrames={duration}
            layout="none"
          >
            <Audio src={resolveAsset(shot.audioSrc)} volume={1} />
          </Sequence>
        );
      })}

      {/* Closed captions — Remotion-owned; separate from educational overlays */}
      {captions.length > 0 ? (
        <CaptionOverlay
          words={captions}
          wordsPerPage={6}
          fontSize={40}
          color={theme.textColor}
          highlightColor={theme.captionHighlightColor}
          backgroundColor={theme.captionBackgroundColor}
          fontFamily={theme.bodyFont}
        />
      ) : null}

      {narrationAudioSrc && !ordered.some((s) => s.audioSrc) ? (
        <Audio src={resolveAsset(narrationAudioSrc)} volume={1} />
      ) : null}
    </AbsoluteFill>
  );
};
