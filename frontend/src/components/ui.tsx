import type { ReactNode } from "react";
import type { ApiError } from "../api";
import type { QuizMechanic, QuizStatus } from "../types";
import { LEVEL_LABEL, MECH_ICON, MECH_LABEL, STAGE_LABEL, STATUS_LABEL } from "../util";

export function Loading({ label = "Загрузка…", lines = 3 }: { label?: string; lines?: number }) {
  return (
    <div className="state state-loading" role="status" aria-live="polite">
      <div className="spinner" aria-hidden />
      <span>{label}</span>
      <div className="skeleton-stack" aria-hidden>
        {Array.from({ length: lines }).map((_, i) => (
          <div key={i} className="skeleton" style={{ width: `${90 - i * 12}%` }} />
        ))}
      </div>
    </div>
  );
}

export function ErrorState({
  error,
  title = "Что-то пошло не так",
  onRetry,
  retryLabel = "Повторить",
  compact = false,
}: {
  error: ApiError | { message: string; stage?: string | null } | string;
  title?: string;
  onRetry?: () => void;
  retryLabel?: string;
  compact?: boolean;
}) {
  const msg = typeof error === "string" ? error : error.message;
  const stage = typeof error === "string" ? null : error.stage;
  return (
    <div className={`state state-error ${compact ? "compact" : ""}`} role="alert">
      <div className="state-icon" aria-hidden>
        ⚠️
      </div>
      <div className="state-body">
        <strong>{title}</strong>
        {stage && (
          <div className="stage-tag">
            Этап, который не завершился: <b>{STAGE_LABEL[stage] ?? stage}</b>
          </div>
        )}
        <p>{msg}</p>
        {onRetry && (
          <button className="btn btn-danger" onClick={onRetry}>
            ↻ {retryLabel}
          </button>
        )}
      </div>
    </div>
  );
}

export function Empty({ icon = "🗂️", title, children }: { icon?: string; title: string; children?: ReactNode }) {
  return (
    <div className="state state-empty">
      <div className="state-icon" aria-hidden>
        {icon}
      </div>
      <div className="state-body">
        <strong>{title}</strong>
        {children && <div className="muted">{children}</div>}
      </div>
    </div>
  );
}

export function StatusPill({ status }: { status: QuizStatus }) {
  return (
    <span className={`pill pill-${status}`}>
      {status === "generating" && <span className="dot-pulse" aria-hidden />}
      {STATUS_LABEL[status]}
    </span>
  );
}

export function MechanicBadge({ mechanic, short = false }: { mechanic: QuizMechanic; short?: boolean }) {
  return (
    <span className={`mech mech-${mechanic}`} title={MECH_LABEL[mechanic]}>
      <span aria-hidden>{MECH_ICON[mechanic]}</span> {short ? null : MECH_LABEL[mechanic]}
    </span>
  );
}

export function LevelChip({ level, label }: { level: number; label?: string }) {
  return <span className={`level level-${level}`}>{label ?? LEVEL_LABEL[level]}</span>;
}

export function KindTag({ kind, children }: { kind: "topic" | "source" | "media" | "question" | "result"; children: ReactNode }) {
  return <span className={`kind-tag kind-${kind}`}>{children}</span>;
}

export function Bar({ value, max = 1, color, marker }: { value: number; max?: number; color?: string; marker?: number }) {
  const w = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className="bar">
      <div className="bar-fill" style={{ width: `${w}%`, background: color }} />
      {marker !== undefined && <div className="bar-marker" style={{ left: `${Math.min(100, (marker / max) * 100)}%` }} />}
    </div>
  );
}

export function InlineError({ error }: { error: ApiError | null }) {
  if (!error) return null;
  return (
    <div className="inline-error" role="alert">
      ⚠️ {error.stage && <b>{STAGE_LABEL[error.stage] ?? error.stage}: </b>}
      {error.message}
    </div>
  );
}
