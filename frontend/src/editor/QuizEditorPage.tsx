import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import { Empty, ErrorState, InlineError, KindTag, Loading, MechanicBadge, StatusPill } from "../components/ui";
import { useAction, useAsync } from "../hooks";
import type { QuizDetail } from "../types";
import { fmtDate } from "../util";
import QuestionCard from "./QuestionCard";

export default function QuizEditorPage() {
  const id = Number(useParams().id);
  const st = useAsync(() => api.quiz(id), [id]);

  if (st.loading && !st.data) return <Loading label="Открываю опросник…" />;
  if (st.error && !st.data) return <ErrorState error={st.error} title="Опросник не открылся" onRetry={st.reload} />;
  if (!st.data) return null;
  return <QuizEditor data={st.data} setData={st.setData} reload={st.reload} />;
}

const STATE_HELP: Record<string, string> = {
  generating: "Опросник создаётся — дождитесь окончания генерации.",
  draft: "Редактирование: проверьте вопросы и источники, исправьте ошибки. Игроки ещё не видят этот опросник (доступен предпросмотр).",
  ready: "Готов к публикации: опросник виден в каталоге игроков. Правки редактора сразу попадут в следующее прохождение.",
  error: "Создание не завершилось — вернитесь к теме и повторите генерацию.",
};

function QuizEditor({ data, setData, reload }: { data: QuizDetail; setData: (d: QuizDetail) => void; reload: () => Promise<void> }) {
  const { quiz, questions } = data;
  const status = useAction();
  const meta = useAction();
  const [title, setTitle] = useState(quiz.title);
  const [perPlay, setPerPlay] = useState(quiz.questions_per_play);
  const [filter, setFilter] = useState<"all" | "warn" | "pending" | "off">("all");
  const dirty = title !== quiz.title || perPlay !== quiz.questions_per_play;

  const shown = questions.filter((q) =>
    filter === "warn" ? q.warnings.length > 0 : filter === "pending" ? !!q.pending : filter === "off" ? !q.enabled : true,
  );

  return (
    <div className="editor-page">
      <nav className="crumbs">
        <Link to="/editor">Темы</Link> › <Link to={`/editor/topics/${data.topic.id}`}>{data.topic.title}</Link> › {quiz.title}
      </nav>
      <section className="page-head quiz-head">
        <div className="grow">
          <KindTag kind="question">Опросник {quiz.slot} из 5</KindTag>
          <input className="title-input" value={title} onChange={(e) => setTitle(e.target.value)} aria-label="Название опросника" />
          <div className="quiz-meta">
            <MechanicBadge mechanic={quiz.mechanic} /> <StatusPill status={quiz.status} />
            <span className="muted small">
              Подтема: {quiz.subtopic || "—"} · обновлён {fmtDate(quiz.updated_at)}
            </span>
          </div>
          <p className="muted small">{quiz.description}</p>
          <label className="small">
            Вопросов за игру:{" "}
            <input type="number" min={1} max={questions.length} value={perPlay} onChange={(e) => setPerPlay(Number(e.target.value))} className="num-input" />{" "}
            из пула {questions.filter((q) => q.enabled).length} (следующий вопрос выбирается адаптивно)
          </label>
          {dirty && (
            <button
              className="btn btn-small btn-primary"
              disabled={meta.busy}
              onClick={async () => {
                const d = await meta.run(() => api.patchQuiz(quiz.id, { title, questions_per_play: perPlay }));
                if (d) setData(d);
              }}
            >
              Сохранить параметры
            </button>
          )}
          <InlineError error={meta.error} />
        </div>
        <div className="head-actions column">
          <Link className="btn btn-ghost" to={`/play/${quiz.id}?preview=1`}>
            ▶ Предпросмотр
          </Link>
          {quiz.status === "ready" ? (
            <button
              className="btn"
              disabled={status.busy}
              onClick={async () => {
                const d = await status.run(() => api.setQuizStatus(quiz.id, "draft"));
                if (d) setData(d);
              }}
            >
              ↩ Вернуть в редактирование
            </button>
          ) : (
            <button
              className="btn btn-success"
              disabled={status.busy || quiz.status !== "draft"}
              onClick={async () => {
                const d = await status.run(() => api.setQuizStatus(quiz.id, "ready"));
                if (d) setData(d);
              }}
            >
              ✅ Готов к публикации
            </button>
          )}
        </div>
      </section>

      <div className={`banner banner-state-${quiz.status}`}>
        <span className="banner-icon">{quiz.status === "ready" ? "✅" : quiz.status === "draft" ? "✏️" : quiz.status === "error" ? "⚠️" : "⏳"}</span>
        <div>
          <b>Состояние: {quiz.status === "ready" ? "готов к публикации" : quiz.status === "draft" ? "редактирование" : quiz.status === "error" ? "ошибка" : "создаётся"}.</b>{" "}
          {STATE_HELP[quiz.status]}
          {quiz.status === "draft" && data.readiness_problems.length > 0 && (
            <div className="warn-text">Чтобы отметить готовым: {data.readiness_problems.join("; ")}.</div>
          )}
          {quiz.error && <div className="error-text">{quiz.error}</div>}
        </div>
      </div>
      <InlineError error={status.error} />

      <div className="list-toolbar">
        <div className="seg">
          {(
            [
              ["all", `Все (${questions.length})`],
              ["warn", `С предупреждениями (${questions.filter((q) => q.warnings.length).length})`],
              ["pending", `Черновики ИИ (${questions.filter((q) => q.pending).length})`],
              ["off", `Выключенные (${questions.filter((q) => !q.enabled).length})`],
            ] as const
          ).map(([k, l]) => (
            <button key={k} className={`seg-btn ${filter === k ? "active" : ""}`} onClick={() => setFilter(k)}>
              {l}
            </button>
          ))}
        </div>
        <button className="btn btn-ghost btn-small" onClick={() => reload()}>
          ↻ Обновить
        </button>
      </div>

      {shown.length === 0 ? (
        <Empty title="Нет вопросов в этом фильтре" />
      ) : (
        <div className="question-list">
          {shown.map((q, i) => (
            <QuestionCard key={q.id} index={i + 1} q={q} detail={data} onDetail={setData} />
          ))}
        </div>
      )}
    </div>
  );
}
