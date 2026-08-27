/**
 * Subject-aware educational overlays for EducationalChapter (Step 6).
 *
 * HARD RULE: learner-facing text is Remotion/deterministic only.
 * Reuses SCENE_TYPES cut/overlay components (CalloutBox, ComparisonCard,
 * ProgressBar, SectionTitle, StatCard, StatReveal, TextCard). Does not
 * create a parallel caption/text system — CC stays on CaptionOverlay.
 */
import React from "react";
import {
  AbsoluteFill,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { CalloutBox } from "../CalloutBox";
import { ComparisonCard } from "../ComparisonCard";
import { ProgressBar } from "../ProgressBar";
import { SectionTitle } from "../SectionTitle";
import { StatCard } from "../StatCard";
import { StatReveal } from "../StatReveal";
import type { ThemeConfig } from "../../Root";

export type EduEvent = {
  atSeconds: number;
  type: string;
  payload?: Record<string, unknown>;
};

export type AnimationPlan = {
  domain?: string;
  mode?: string;
  /** Existing SCENE_TYPES cut.type — e.g. anime_scene, callout, stat_card */
  remotionCutType?: string;
  /** Existing SCENE_TYPES overlay.type — e.g. section_title, stat_reveal */
  remotionOverlayType?: string;
  storyBeat?: string;
  cameraMotion?: string;
  events?: EduEvent[];
  overlay?: Record<string, unknown>;
  keywords?: string[];
  continuity?: {
    characters?: string[];
    location?: string;
    styleKey?: string;
  };
};

function eventsUpTo(events: EduEvent[] | undefined, frame: number, fps: number) {
  const t = frame / fps;
  return (events || []).filter((e) => e.atSeconds <= t + 0.001);
}

function hasEvent(
  events: EduEvent[] | undefined,
  frame: number,
  fps: number,
  type: string
) {
  return eventsUpTo(events, frame, fps).some((e) => e.type === type);
}

/** Theme-aware SectionTitle props — auto contrast via backgroundColor. */
function titleProps(theme: ThemeConfig) {
  return {
    accentColor: theme.accentColor,
    textColor: theme.textColor,
    backgroundColor: theme.backgroundColor,
  } as const;
}

/** Vocabulary: StatCard (word) + CalloutBox (meaning/example) + SectionTitle */
export const VocabReveal: React.FC<{
  overlay: Record<string, unknown>;
  events?: EduEvent[];
  theme: ThemeConfig;
}> = ({ overlay, events, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const steps = eventsUpTo(events, frame, fps).filter((e) => e.type === "diagram_step");
  const phase =
    (steps[steps.length - 1]?.payload?.phase as string) ||
    (hasEvent(events, frame, fps, "reveal_overlay") ? "word" : "");
  if (!phase) return null;

  const word = String(overlay.word || "");
  const pronunciation = String(overlay.pronunciation || "");
  const definition = String(overlay.definition || "");
  const example = String(overlay.example || "");
  const showPron =
    phase === "pronunciation" ||
    phase === "meaning" ||
    phase === "context" ||
    phase === "example";
  const showMeaning =
    phase === "meaning" || phase === "context" || phase === "example";
  const showExample = phase === "example" || phase === "context";

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <SectionTitle
        title="Vocabulary"
        subtitle={showPron ? pronunciation : undefined}
        {...titleProps(theme)}
        position="top-left"
      />
      {/* remotionCutType=stat_card — word plate; Callout only for example phase */}
      <StatCard
        stat={word}
        subtitle={showMeaning && !showExample ? definition : undefined}
        backgroundColor="transparent"
        color={theme.primaryColor}
        accentColor={theme.accentColor}
        statFontSize={96}
        subtitleFontSize={28}
      />
      {showExample && example ? (
        <AbsoluteFill style={{ justifyContent: "flex-end", paddingBottom: 48 }}>
          <CalloutBox
            type="tip"
            title="Example"
            text={`${definition ? definition + "\n\n" : ""}${example}`}
            textColor={theme.textColor}
            containerBackgroundColor="transparent"
            backgroundColor={theme.surfaceColor}
            borderColor={theme.accentColor}
            fontFamily={theme.bodyFont}
            fontSize={28}
          />
        </AbsoluteFill>
      ) : null}
    </AbsoluteFill>
  );
};

/** Grammar: SectionTitle + CalloutBox token build + ComparisonCard before/after */
export const GrammarBoard: React.FC<{
  overlay: Record<string, unknown>;
  events?: EduEvent[];
  theme: ThemeConfig;
}> = ({ overlay, events, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (
    !hasEvent(events, frame, fps, "reveal_overlay") &&
    !hasEvent(events, frame, fps, "sentence_transform")
  ) {
    return null;
  }
  const tokens = (overlay.tokens as string[]) || [];
  const revealed = eventsUpTo(events, frame, fps).filter(
    (e) => e.type === "sentence_transform"
  );
  const count = Math.max(
    1,
    revealed.length || (hasEvent(events, frame, fps, "reveal_overlay") ? 1 : 0)
  );
  const examples = (overlay.examples as string[]) || [];
  const rule = String(overlay.rule || "Grammar");
  const built = tokens.slice(0, count).join(" ");

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <SectionTitle title={rule} {...titleProps(theme)} position="top-left" />
      {/* Prefer ComparisonCard when both examples ready; else CalloutBox only */}
      {examples[0] && examples[1] && count >= Math.min(3, tokens.length) ? (
        <ComparisonCard
          leftLabel="Form"
          rightLabel="Use"
          leftValue={examples[0]}
          rightValue={examples[1]}
          title={built || "Compare"}
          backgroundColor="transparent"
          cardBackgroundColor={theme.surfaceColor}
          textColor={theme.textColor}
        />
      ) : (
        <CalloutBox
          type="info"
          title="Build the form"
          text={built}
          textColor={theme.textColor}
          containerBackgroundColor="transparent"
          backgroundColor={theme.surfaceColor}
          borderColor={theme.primaryColor}
          fontFamily={theme.bodyFont}
          fontSize={36}
        />
      )}
    </AbsoluteFill>
  );
};

/**
 * Math: remotionCutType=progress_bar.
 * Prefer StatCard + ProgressBar; suppress CalloutBox to avoid stacking.
 * Fall back to CalloutBox only when there is no current expression.
 */
export const MathBoard: React.FC<{
  overlay: Record<string, unknown>;
  events?: EduEvent[];
  theme: ThemeConfig;
}> = ({ overlay, events, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (
    !hasEvent(events, frame, fps, "reveal_overlay") &&
    !hasEvent(events, frame, fps, "diagram_step")
  ) {
    return null;
  }
  const steps =
    (overlay.steps as Array<{ label?: string; expression?: string }>) || [];
  const shown = eventsUpTo(events, frame, fps).filter(
    (e) => e.type === "diagram_step"
  ).length;
  const n = Math.max(1, shown || 1);
  const title = String(overlay.title || "Mathematics");
  const progress = Math.min(100, (n / Math.max(1, steps.length)) * 100);
  const current = steps[Math.min(n - 1, steps.length - 1)];
  const body = steps
    .slice(0, n)
    .map((s, i) => `${s.label || `Step ${i + 1}`}: ${s.expression || ""}`)
    .join("\n");
  const hasExpression = Boolean(current?.expression);

  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        background: theme.backgroundColor,
      }}
    >
      <SectionTitle title={title} {...titleProps(theme)} position="top-left" />
      {/* Prefer remotionCutType=progress_bar — never stack StatCard + ProgressBar */}
      {hasExpression ? (
        <AbsoluteFill
          style={{
            top: "22%",
            height: "48%",
            bottom: "auto",
          }}
        >
          <ProgressBar
            progress={progress}
            label={`${current?.expression}  ·  ${current?.label || `Step ${n}`}`}
            showPercentage
            animationStyle="fill"
            backgroundColor="transparent"
            textColor={theme.textColor}
            color={theme.primaryColor}
            labelFontSize={42}
          />
        </AbsoluteFill>
      ) : (
        <CalloutBox
          type="info"
          title="Worked steps"
          text={body || "…"}
          textColor={theme.textColor}
          containerBackgroundColor="transparent"
          backgroundColor={theme.surfaceColor}
          borderColor={theme.primaryColor}
          fontFamily="JetBrains Mono, Consolas, monospace"
          fontSize={26}
        />
      )}
    </AbsoluteFill>
  );
};

/**
 * Science/EVS: remotionCutType=progress_bar.
 * Segmented ProgressBar carries step labels — suppress CalloutBox when
 * labels exist to avoid ProgressBar + Callout stacking.
 */
export const ProcessDiagram: React.FC<{
  overlay: Record<string, unknown>;
  events?: EduEvent[];
  theme: ThemeConfig;
}> = ({ overlay, events, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (
    !hasEvent(events, frame, fps, "reveal_overlay") &&
    !hasEvent(events, frame, fps, "diagram_step")
  ) {
    return null;
  }
  const steps = (overlay.steps as Array<{ id?: string; label?: string }>) || [];
  const shown = Math.max(
    1,
    eventsUpTo(events, frame, fps).filter((e) => e.type === "diagram_step")
      .length
  );
  const chain = steps
    .slice(0, shown)
    .map((s) => s.label || "")
    .filter(Boolean)
    .join("  →  ");
  const progress = Math.min(100, (shown / Math.max(1, steps.length)) * 100);
  const labeled = steps.some((s) => Boolean(s.label));

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <SectionTitle
        title={String(overlay.title || "Process")}
        {...titleProps(theme)}
        position="top-left"
      />
      {labeled ? (
        <AbsoluteFill
          style={{
            top: "30%",
            height: "42%",
            bottom: "auto",
          }}
        >
          <ProgressBar
            progress={progress}
            label={chain || "Progress"}
            showPercentage
            animationStyle="step"
            backgroundColor="transparent"
            textColor={theme.textColor}
            color={theme.accentColor}
            segments={steps.map((s, i) => ({
              value: 100 / Math.max(1, steps.length),
              label: s.label,
              color: i < shown ? theme.accentColor : "#64748B",
            }))}
          />
        </AbsoluteFill>
      ) : (
        <CalloutBox
          type="tip"
          title="Steps"
          text={chain || "…"}
          textColor={theme.textColor}
          containerBackgroundColor="transparent"
          backgroundColor={theme.surfaceColor}
          borderColor={theme.accentColor}
          fontFamily={theme.bodyFont}
          fontSize={30}
        />
      )}
    </AbsoluteFill>
  );
};

/** Social: CalloutBox / StatReveal (map pin or timeline) */
export const MapTimeline: React.FC<{
  overlay: Record<string, unknown>;
  events?: EduEvent[];
  theme: ThemeConfig;
}> = ({ overlay, events, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const kind = String(overlay.kind || "map_highlight");
  if (
    !hasEvent(events, frame, fps, "reveal_overlay") &&
    !hasEvent(events, frame, fps, "map_pin") &&
    !hasEvent(events, frame, fps, "timeline_tick")
  ) {
    return null;
  }

  if (kind === "timeline") {
    const items =
      (overlay.items as Array<{ label?: string; text?: string }>) || [];
    const n = Math.max(
      1,
      eventsUpTo(events, frame, fps).filter((e) => e.type === "timeline_tick")
        .length
    );
    const body = items
      .slice(0, n)
      .map((item) => `${item.label || ""} — ${item.text || ""}`)
      .join("\n");
    return (
      <AbsoluteFill style={{ pointerEvents: "none" }}>
        <SectionTitle title="Timeline" {...titleProps(theme)} position="top-left" />
        <CalloutBox
          type="info"
          title="Key moments"
          text={body || "…"}
          textColor={theme.textColor}
          containerBackgroundColor="transparent"
          backgroundColor={theme.surfaceColor}
          borderColor={theme.accentColor}
          fontFamily={theme.bodyFont}
        />
      </AbsoluteFill>
    );
  }

  const pins = eventsUpTo(events, frame, fps).filter(
    (e) => e.type === "map_pin"
  ).length;
  const place = String(overlay.place || "Location");
  const fact = String(overlay.fact || "");
  const enter = spring({ frame, fps, config: { damping: 16 } });

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {/* remotionOverlayType=stat_reveal — prefer pin reveal; Callout only after pin */}
      {pins > 0 ? (
        <CalloutBox
          type="quote"
          title={place}
          text={fact || place}
          textColor={theme.textColor}
          containerBackgroundColor="transparent"
          backgroundColor={theme.surfaceColor}
          borderColor={theme.accentColor}
          fontFamily={theme.bodyFont}
        />
      ) : (
        <>
          <StatReveal
            stat={place}
            label="Locate…"
            accentColor={theme.accentColor}
            textColor={theme.textColor}
            backgroundColor={theme.backgroundColor}
            position="bottom-right"
          />
          <AbsoluteFill
            style={{
              opacity: enter * 0.35,
              background:
                "radial-gradient(circle at 50% 45%, rgba(15,118,110,0.55), transparent 55%)",
            }}
          />
        </>
      )}
    </AbsoluteFill>
  );
};

/** GK: CalloutBox question/answer + ComparisonCard for match */
export const GkFlow: React.FC<{
  overlay: Record<string, unknown>;
  events?: EduEvent[];
  theme: ThemeConfig;
}> = ({ overlay, events, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!hasEvent(events, frame, fps, "reveal_overlay")) return null;

  const kind = String(overlay.kind || "gk_rapid");
  const think = hasEvent(events, frame, fps, "thinking_pause");
  const answered = hasEvent(events, frame, fps, "answer_reveal");
  const explain = hasEvent(events, frame, fps, "emphasize");
  const clue = hasEvent(events, frame, fps, "choice_reveal");

  const question = String(
    overlay.question || overlay.statement || overlay.prompt || overlay.clue || ""
  );
  const answer = String(overlay.answer || "");
  const choices = (overlay.choices as string[]) || [];
  const pulse = think
    ? interpolate(frame % Math.round(fps * 0.8), [0, Math.round(fps * 0.4)], [0.85, 1], {
        extrapolateRight: "clamp",
      })
    : 1;

  const choiceText =
    kind === "gk_mcq" && clue && !answered
      ? choices
          .slice(0, 4)
          .map((c, i) => `${String.fromCharCode(65 + i)}. ${c}`)
          .join("\n")
      : "";

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {/* Callout owns the question title — skip duplicate SectionTitle */}
      <CalloutBox
        type={answered ? "tip" : "info"}
        title={answered ? "Answer" : think ? "Think…" : "Question"}
        text={
          answered && answer
            ? `${answer}${explain && overlay.explanation ? ` — ${overlay.explanation}` : ""}`
            : choiceText
              ? `${question}\n\n${choiceText}`
              : question
        }
        textColor={theme.textColor}
        containerBackgroundColor="transparent"
        backgroundColor={theme.surfaceColor}
        borderColor={theme.accentColor}
        fontFamily={theme.bodyFont}
      />
      {kind === "gk_match" ? (
        <AbsoluteFill style={{ inset: "18% 8% 12% 8%", opacity: pulse }}>
          <ComparisonCard
            leftLabel="Column A"
            rightLabel="Column B"
            leftValue={String(((overlay.left as string[]) || [])[0] || "…")}
            rightValue={
              answered
                ? String(((overlay.right as string[]) || [])[0] || "…")
                : clue
                  ? "?"
                  : "…"
            }
            title="Match"
            backgroundColor="transparent"
            cardBackgroundColor={theme.surfaceColor}
            textColor={theme.textColor}
          />
        </AbsoluteFill>
      ) : null}
    </AbsoluteFill>
  );
};

/** Story chrome: SectionTitle keyword cue only — CC remains CaptionOverlay */
export const StoryBeatChrome: React.FC<{
  plan: AnimationPlan;
  events?: EduEvent[];
  theme: ThemeConfig;
}> = ({ plan, events, theme }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const beat = plan.storyBeat || "";
  const keywords = eventsUpTo(events, frame, fps)
    .filter((e) => e.type === "keyword_pop")
    .map((e) => String(e.payload?.word || ""))
    .filter(Boolean);
  const reacting = hasEvent(events, frame, fps, "reaction");
  const pop = spring({ frame, fps, config: { damping: 14, stiffness: 110 } });
  const latest = keywords[keywords.length - 1];

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {beat.startsWith("dialogue") ? (
        <SectionTitle
          title={beat === "dialogue_a" ? "Speaker A" : "Speaker B"}
          {...titleProps(theme)}
          position="top-left"
        />
      ) : null}
      {reacting ? (
        <div
          style={{
            position: "absolute",
            inset: 0,
            boxShadow: `inset 0 0 ${40 * pop}px ${theme.accentColor}55`,
          }}
        />
      ) : null}
      {latest ? (
        <StatReveal
          stat={latest}
          label="Key word"
          accentColor={theme.accentColor}
          textColor={theme.textColor}
          backgroundColor={theme.backgroundColor}
          position="right"
        />
      ) : null}
    </AbsoluteFill>
  );
};

/** Dispatcher — modes map to SCENE_TYPES components via MODE_TO_SCENE_TYPES */
export const SubjectEduLayer: React.FC<{
  plan?: AnimationPlan | null;
  theme: ThemeConfig;
  fallback?: React.ReactNode;
}> = ({ plan, theme, fallback }) => {
  if (!plan) return <>{fallback}</>;
  const overlay = plan.overlay || {};
  const events = plan.events || [];
  const mode = plan.mode || "edu_card";

  if (mode === "vocab_reveal") {
    return <VocabReveal overlay={overlay} events={events} theme={theme} />;
  }
  if (mode === "grammar_build") {
    return <GrammarBoard overlay={overlay} events={events} theme={theme} />;
  }
  if (mode === "math_steps") {
    return <MathBoard overlay={overlay} events={events} theme={theme} />;
  }
  if (mode === "process_diagram") {
    return <ProcessDiagram overlay={overlay} events={events} theme={theme} />;
  }
  if (mode === "map_timeline") {
    return <MapTimeline overlay={overlay} events={events} theme={theme} />;
  }
  if (mode === "gk_flow") {
    return <GkFlow overlay={overlay} events={events} theme={theme} />;
  }
  if (mode === "story_motion") {
    return (
      <>
        <StoryBeatChrome plan={plan} events={events} theme={theme} />
        {fallback}
      </>
    );
  }
  // edu_card → TextCard / CalloutBox via EducationalOverlayLayer fallback
  return <>{fallback}</>;
};
