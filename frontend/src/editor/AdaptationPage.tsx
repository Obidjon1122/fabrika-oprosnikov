import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Bar, Empty, ErrorState, InlineError, KindTag, Loading } from "../components/ui";
import { useAction, useAsync } from "../hooks";
import type { AdaptationOverview, AdaptationParam } from "../types";
import { fmtDate, MECH_LABEL, pct, signed } from "../util";

const GROUPS: Record<string, { title: string; help: string }> = {
  popularity: {
    title: "Веса формулы популярности",
    help: "Сигнал: редактор выбирает тему для генерации (+) или отклоняет её (−). Вес фактора сдвигается к профилю выбранной темы: w += 0.05·(C_темы − C_среднее), затем нормировка (сумма = 1), границы 0.05…0.9.",
  },
  mechanics: {
    title: "Веса механик (генерация)",
    help: "Сигнал: 👍/👎 редактора (+0.05 / −0.10) и правки сгенерированных вопросов (−0.03). Вес масштабирует размер пула опросника механики (×0.5…×1.5) и долю механики в «Эксперте». Границы 0.3…2.0.",
  },
  sources: {
    title: "Веса типов источников (генерация)",
    help: "Сигнал: 👍/👎 (+0.03 / −0.05) и правки (−0.02) по типу материала вопроса. Влияет на ранжирование кандидатов при сборке опросников. Границы 0.3…2.0.",
  },
  rules: {
    title: "Неизменяемые правила (константы)",
    help: "Параметры алгоритмов. Хранятся рядом с адаптивными, чтобы правила были видны и проверяемы.",
  },
};

const SIGNAL_LABEL: Record<string, string> = {
  answer: "ответ игрока",
  skip: "пропуск",
  editor_vote: "оценка редактора",
  editor_edit: "правка редактора",
  topic_pick: "выбор темы",
  topic_dismiss: "отклонение темы",
  reset: "сброс",
};

export default function AdaptationPage() {
  const st = useAsync(() => api.adaptation(), []);
  return (
    <div className="editor-page">
      <section className="page-head">
        <div>
          <KindTag kind="result">Адаптация</KindTag>
          <h1>Как система подстраивается</h1>
          <p className="lead">
            Все параметры хранятся в SQLite (таблицы <code>adaptation_params</code>, <code>adaptation_events</code>, рейтинги в{" "}
            <code>players</code> и <code>questions</code>). Ниже — текущие значения, какие данные их изменили, и сброс.
          </p>
        </div>
      </section>
      {st.loading && !st.data && <Loading />}
      {st.error && !st.data && <ErrorState error={st.error} onRetry={st.reload} />}
      {st.data && <Overview data={st.data} setData={st.setData} reload={st.reload} />}
    </div>
  );
}

function Overview({ data, setData, reload }: { data: AdaptationOverview; setData: (d: AdaptationOverview) => void; reload: () => Promise<void> }) {
  const reset = useAction();
  const [signal, setSignal] = useState<string>("");
  const groups = ["popularity", "mechanics", "sources", "rules"];
  const changed = data.params.filter((p) => p.changed);
  const events = data.events.filter((e) => !signal || e.signal === signal);

  const doReset = async (scope: string) => {
    if (!window.confirm(`Сбросить: ${data.reset_scopes[scope]}? Параметры вернутся к начальным значениям.`)) return;
    const d = await reset.run(() => api.resetAdaptation(scope));
    if (d) setData(d);
  };

  return (
    <>
      <div className="adapt-summary">
        <div className="card stat">
          <span className="stat-n">{changed.length}</span>
          <span>параметров изменено</span>
        </div>
        {Object.entries(data.signal_counts).map(([k, v]) => (
          <div key={k} className="card stat">
            <span className="stat-n">{v}</span>
            <span>{SIGNAL_LABEL[k] ?? k}</span>
          </div>
        ))}
        <div className="card stat reset-box">
          <b>Сбросить адаптацию</b>
          <div className="reset-btns">
            <button className="btn btn-danger" disabled={reset.busy} onClick={() => doReset("all")}>
              ⟲ Сбросить всё
            </button>
            {Object.entries(data.reset_scopes)
              .filter(([k]) => k !== "all")
              .map(([k, l]) => (
                <button key={k} className="btn btn-small btn-ghost" disabled={reset.busy} onClick={() => doReset(k)}>
                  {l}
                </button>
              ))}
          </div>
          <InlineError error={reset.error} />
        </div>
      </div>

      <div className="adapt-grid">
        {groups.map((g) => (
          <section key={g} className="card param-group">
            <h3>{GROUPS[g].title}</h3>
            <p className="muted small">{GROUPS[g].help}</p>
            {data.params
              .filter((p) => p.group === g)
              .map((p) => (
                <ParamRow key={p.key} p={p} />
              ))}
          </section>
        ))}
      </div>

      <div className="adapt-grid two">
        <section className="card">
          <h3>Игроки: рейтинг сложности (Эло)</h3>
          <p className="muted small">
            Сигнал: каждый ответ. E = 1/(1+10^((R_вопроса − R_игрока)/400)); R_игрока += K·f·(результат − E), f = 1.25 за быстрый верный
            ответ, 0.75 за медленный. Следующий вопрос — с рейтингом ближе всего к R_игрока + 50.
          </p>
          {data.players.length === 0 ? (
            <Empty icon="🎮" title="Игроков пока нет">
              <Link to="/play">Сыграйте опросник</Link> — рейтинг появится здесь.
            </Empty>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Игрок</th>
                  <th>Рейтинг</th>
                  <th>Уровень</th>
                  <th>Ответов</th>
                </tr>
              </thead>
              <tbody>
                {data.players.map((p) => (
                  <tr key={p.id}>
                    <td>{p.name}</td>
                    <td>
                      {p.rating.toFixed(0)} <span className="muted small">({signed(p.rating - 1000)})</span>
                    </td>
                    <td>{p.level}</td>
                    <td>{p.answers}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
        <section className="card">
          <h3>Вопросы, сложность которых изменили ответы</h3>
          <p className="muted small">R_вопроса −= 16·(результат − E): если на вопрос часто отвечают верно, он становится «легче».</p>
          {data.questions.length === 0 ? (
            <Empty icon="📊" title="Ответов ещё не было" />
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Вопрос</th>
                  <th>Сложность</th>
                  <th>Рейтинг</th>
                  <th>Точность</th>
                </tr>
              </thead>
              <tbody>
                {data.questions.map((q) => (
                  <tr key={q.id}>
                    <td>
                      <Link to={`/editor/quizzes/${q.quiz_id}#q-${q.id}`}>#{q.id}</Link> {q.prompt.slice(0, 70)}…{" "}
                      <span className="muted small">({MECH_LABEL[q.mechanic]})</span>
                    </td>
                    <td>
                      {q.base_level} → <b>{q.level}</b>
                    </td>
                    <td>
                      {q.initial_rating.toFixed(0)} → {q.rating.toFixed(0)}
                    </td>
                    <td>
                      {pct(q.accuracy)} ({q.attempts})
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <section className="card events">
        <div className="list-toolbar">
          <h3>История: какие данные изменили поведение</h3>
          <div>
            <select value={signal} onChange={(e) => setSignal(e.target.value)} aria-label="Фильтр сигналов">
              <option value="">все сигналы</option>
              {Object.keys(SIGNAL_LABEL).map((k) => (
                <option key={k} value={k}>
                  {SIGNAL_LABEL[k]}
                </option>
              ))}
            </select>{" "}
            <button className="btn btn-small btn-ghost" onClick={() => reload()}>
              ↻
            </button>
          </div>
        </div>
        {events.length === 0 ? (
          <Empty icon="🕊️" title="Событий нет">
            Выберите тему для генерации, оцените вопрос 👍/👎 или сыграйте — изменения появятся здесь.
          </Empty>
        ) : (
          <ol className="timeline">
            {events.map((e) => (
              <li key={e.id} className={`ev ev-${e.signal}`}>
                <span className="ev-time">{fmtDate(e.created_at)}</span>
                <span className="ev-signal">{SIGNAL_LABEL[e.signal] ?? e.signal}</span>
                <span className="ev-target">{e.target_label}</span>
                {e.old_value !== null && e.new_value !== null && (
                  <span className="ev-change">
                    {fmtVal(e.old_value)} → <b>{fmtVal(e.new_value)}</b>
                  </span>
                )}
                <div className="ev-reason">{e.reason}</div>
              </li>
            ))}
          </ol>
        )}
      </section>
    </>
  );
}

function fmtVal(v: number) {
  return Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(3);
}

function ParamRow({ p }: { p: AdaptationParam }) {
  const diff = p.value - p.default;
  return (
    <div className={`param ${p.changed ? "changed" : ""}`} title={p.description}>
      <div className="param-top">
        <span>{p.label}</span>
        <span>
          <b>{fmtVal(p.value)}</b>{" "}
          {p.changed ? <span className={`delta ${diff > 0 ? "up" : "down"}`}>{signed(diff, Math.abs(diff) >= 1 ? 0 : 3)}</span> : <span className="muted small">по умолчанию</span>}
        </span>
      </div>
      {p.adaptive && <Bar value={p.value - p.min} max={p.max - p.min} marker={p.default - p.min} color={p.changed ? "var(--c-result)" : "var(--c-muted-bar)"} />}
    </div>
  );
}
