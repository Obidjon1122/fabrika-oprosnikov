import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import { ErrorState, InlineError, KindTag, Loading, MechanicBadge, StatusPill } from "../components/ui";
import { useAction, useAsync, useInterval } from "../hooks";
import type { Job, QuizBrief, TopicDetail } from "../types";
import { fmtDate } from "../util";
import MaterialsPanel from "./MaterialsPanel";

export default function TopicPage() {
  const id = Number(useParams().id);
  const st = useAsync(() => api.topic(id), [id]);

  if (st.loading && !st.data) return <Loading label="Открываю тему…" />;
  if (st.error && !st.data) return <ErrorState error={st.error} title="Тема не открылась" onRetry={st.reload} />;
  if (!st.data) return null;
  const { topic } = st.data;

  return (
    <div className="editor-page">
      <nav className="crumbs">
        <Link to="/editor">← Все темы</Link>
      </nav>
      <section className="page-head topic-head">
        <div>
          <KindTag kind="topic">Тема · балл {topic.score.toFixed(0)}</KindTag>
          <h1>{topic.title}</h1>
          {topic.description && <p className="lead">{topic.description}</p>}
          <ul className="reasons inline">
            {topic.reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
        {topic.thumbnail_url && <img className="head-thumb" src={topic.thumbnail_url} alt="" referrerPolicy="no-referrer" />}
      </section>
      <div className="two-col">
        <MaterialsPanel topicId={id} />
        <GenerationPanel detail={st.data} reload={st.reload} />
      </div>
    </div>
  );
}

const STAGE_HELP: Record<string, string> = {
  materials: "Википедия (текст по разделам, ревизия), Wikidata (факты), Commons (изображения с лицензией), похожие статьи",
  facts: "Предложения с датами, числами и именами; факты Wikidata; изображения с известным объектом",
  questions: "Шаблоны по правилам (или LLM): пропуск в цитате, правда/вымысел с подменой, хронология, фото",
  validation: "Схема вопроса + цитата-обоснование должна дословно найтись в источнике",
  media: "Проверка, что каждое изображение реально загружается",
  assemble: "Раскладка по 5 опросникам с учётом весов адаптации; один факт — один опросник",
};

function GenerationPanel({ detail, reload }: { detail: TopicDetail; reload: () => Promise<void> }) {
  const [generator, setGenerator] = useState<"rule" | "llm">("rule");
  const [failStage, setFailStage] = useState<string>("");
  const [job, setJob] = useState<Job | null>(detail.jobs[0] ?? null);
  const gen = useAction();
  const retry = useAction();
  const running = job && (job.status === "queued" || job.status === "running");

  useInterval(
    async () => {
      if (!job) return;
      try {
        const j = await api.job(job.id);
        setJob(j);
        if (j.status === "done" || j.status === "error") void reload();
      } catch {
        /* keep polling */
      }
    },
    running ? 900 : null,
  );

  const start = async () => {
    const r = await gen.run(() => api.generate(detail.topic.id, generator, failStage || null));
    if (r) setJob(r.job);
  };
  const doRetry = async () => {
    if (!job) return;
    const j = await retry.run(() => api.retryJob(job.id));
    if (j) setJob({ ...j, status: "running" });
  };

  const jobQuizzes = job?.quizzes ?? [];
  const older = detail.quizzes.filter((q) => q.job_id !== job?.id);

  return (
    <section className="panel generation">
      <header className="panel-head">
        <div>
          <KindTag kind="question">Опросники</KindTag>
          <h2>Создание пяти опросников</h2>
        </div>
      </header>

      <details className="howto">
        <summary>Как создаются вопросы?</summary>
        <ol>
          {Object.entries(detail.stages).map(([k, label]) => (
            <li key={k}>
              <b>{label}.</b> {STAGE_HELP[k]}
            </li>
          ))}
        </ol>
        <p className="muted small">
          Пять опросников различаются механикой, частью материала и сложностью: «Главное о теме» (выбор ответа, вступление и
          Wikidata), «Угадай по картинке» (фото Commons), «Правда или вымысел», «Хронология» (упорядочивание), «Эксперт» (смешанные,
          глубокие разделы).
        </p>
      </details>

      <div className="gen-controls">
        <fieldset className="radio-row">
          <legend>Генератор</legend>
          <label>
            <input type="radio" checked={generator === "rule"} onChange={() => setGenerator("rule")} /> По правилам (без ключа)
          </label>
          <label className={detail.llm_provider === "none" ? "disabled" : ""}>
            <input
              type="radio"
              disabled={detail.llm_provider === "none"}
              checked={generator === "llm"}
              onChange={() => setGenerator("llm")}
            />{" "}
            ИИ ({detail.llm_provider === "none" ? "нет ключа в .env" : detail.llm_provider})
          </label>
        </fieldset>
        <details className="check-mode-box">
          <summary>Режим проверки ошибок</summary>
          <label>
            Имитировать сбой этапа:{" "}
            <select value={failStage} onChange={(e) => setFailStage(e.target.value)}>
              <option value="">— не имитировать —</option>
              {Object.entries(detail.stages).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <p className="muted small">Сбой произойдёт один раз; «Повторить» продолжит с этого этапа.</p>
        </details>
        <button className="btn btn-primary btn-big" onClick={start} disabled={gen.busy || !!running}>
          {running ? "Идёт генерация…" : gen.busy ? "Запускаю…" : "⚙️ Создать 5 опросников"}
        </button>
        <InlineError error={gen.error} />
      </div>

      {job && (
        <div className={`job job-${job.status}`}>
          <div className="job-head">
            <b>Генерация #{job.id}</b> · {fmtDate(job.created_at)} · генератор: {job.generator === "llm" ? "ИИ" : "правила"}
            {job.status === "done" && <span className="pill pill-ready">готово</span>}
            {job.status === "error" && <span className="pill pill-error">ошибка</span>}
            {running && <span className="pill pill-generating"><span className="dot-pulse" /> выполняется</span>}
          </div>
          <ol className="stepper">
            {job.stages.map((s) => (
              <li key={s.key} className={`step step-${s.status}`}>
                <span className="step-icon" aria-hidden>
                  {s.status === "done" ? "✓" : s.status === "error" ? "✕" : s.status === "running" ? "" : "•"}
                </span>
                <div>
                  <b>{s.label}</b>
                  {s.detail && <div className="small muted">{s.detail}</div>}
                  {s.error && <div className="small error-text">{s.error}</div>}
                </div>
              </li>
            ))}
          </ol>
          {job.status === "error" && (
            <div className="job-error">
              <p>
                <b>{job.error}</b>
              </p>
              <button className="btn btn-danger" onClick={doRetry} disabled={retry.busy}>
                ↻ Повторить с этапа «{job.stages.find((s) => s.status === "error")?.label}»
              </button>
              <InlineError error={retry.error} />
            </div>
          )}
          {job.log.length > 0 && (
            <div className="adapt-note">
              <b>🧠 Влияние адаптации на эту генерацию:</b>
              <ul>
                {job.log.map((l) => (
                  <li key={l}>{l}</li>
                ))}
              </ul>
            </div>
          )}
          {job.rejected.length > 0 && (
            <details className="small">
              <summary>Отклонено проверкой: {job.rejected.length}</summary>
              <ul>
                {job.rejected.map((r, i) => (
                  <li key={i}>
                    {r.prompt} — <span className="error-text">{r.errors.join("; ")}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}

      {jobQuizzes.length > 0 && (
        <div className="quiz-cards">
          {jobQuizzes.map((q) => (
            <QuizCard key={q.id} q={q} onRegenerate={start} busy={gen.busy || !!running} />
          ))}
        </div>
      )}
      {!job && <p className="muted">Опросников по теме пока нет — нажмите «Создать 5 опросников».</p>}

      {older.length > 0 && (
        <details className="older">
          <summary>Опросники из прошлых генераций ({older.length})</summary>
          <div className="quiz-cards">
            {older.map((q) => (
              <QuizCard key={q.id} q={q} onRegenerate={start} busy={gen.busy || !!running} />
            ))}
          </div>
        </details>
      )}
    </section>
  );
}

function QuizCard({ q, onRegenerate, busy }: { q: QuizBrief; onRegenerate: () => void; busy: boolean }) {
  return (
    <article className={`card quiz-card status-${q.status}`}>
      <div className="quiz-card-head">
        <span className="slot">{q.slot}</span>
        <h3>{q.title}</h3>
      </div>
      <div className="quiz-card-meta">
        <MechanicBadge mechanic={q.mechanic} />
        <span className="muted small">{q.difficulty === "easy" ? "лёгкий" : q.difficulty === "hard" ? "сложный" : "средний"}</span>
        <StatusPill status={q.status} />
      </div>
      {q.status === "generating" && <div className="skeleton" style={{ width: "80%" }} />}
      {q.subtopic && <p className="small muted">Подтема: {q.subtopic}</p>}
      {q.status === "error" ? (
        <div className="quiz-error">
          <p className="small error-text">{q.error}</p>
          <button className="btn btn-small btn-danger" onClick={onRegenerate} disabled={busy}>
            ↻ Повторить генерацию
          </button>
        </div>
      ) : q.status !== "generating" ? (
        <>
          <p className="small">
            Вопросов: <b>{q.questions_total}</b> (за игру {q.questions_per_play})
            {q.pending_drafts > 0 && <span className="tiny-tag warn"> черновиков ИИ: {q.pending_drafts}</span>}
            {q.warnings > 0 && <span className="tiny-tag warn"> предупреждений: {q.warnings}</span>}
          </p>
          <div className="card-actions">
            <Link className="btn btn-primary btn-small" to={`/editor/quizzes/${q.id}`}>
              ✏️ Редактировать
            </Link>
            <Link className="btn btn-ghost btn-small" to={`/play/${q.id}?preview=1`}>
              ▶ Предпросмотр
            </Link>
          </div>
        </>
      ) : null}
    </article>
  );
}
