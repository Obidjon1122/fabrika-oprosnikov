import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { Bar, Empty, ErrorState, InlineError, KindTag, Loading } from "../components/ui";
import { useAction, useAsync, useInterval } from "../hooks";
import type { Topic, TopicsResponse } from "../types";
import { FACTOR_COLOR, fmtDate, fmtInt } from "../util";

export default function TopicsPage() {
  const [showHidden, setShowHidden] = useState(false);
  const st = useAsync(() => api.topics(showHidden), [showHidden]);
  const refresh = useAction();

  const doRefresh = async () => {
    const d = await refresh.run(() => api.refreshTopics());
    if (d) st.setData(d);
  };

  // live data is loaded in the background on the server: poll until it is done
  useInterval(
    () => {
      api.topics(showHidden).then(st.setData, () => undefined);
    },
    st.data?.refreshing ? 2000 : null,
  );

  return (
    <div className="editor-page">
      <section className="page-head">
        <div>
          <KindTag kind="topic">Шаг 1 · Темы</KindTag>
          <h1>Популярные темы сегодня</h1>
          <p className="lead">
            Темы берутся из реальных источников: топ просмотров Википедии (Wikimedia Pageviews) и тренды поиска (Google Trends).
            Выберите тему — откроются исходные материалы и создание пяти опросников.
          </p>
        </div>
        <div className="head-actions">
          <button className="btn btn-primary" onClick={doRefresh} disabled={refresh.busy || st.loading || !!st.data?.refreshing}>
            {refresh.busy || st.data?.refreshing ? "Обновляю…" : "↻ Обновить темы"}
          </button>
        </div>
      </section>
      <InlineError error={refresh.error} />

      {st.loading && !st.data && <Loading label="Загружаю популярные темы из Wikimedia Pageviews и Google Trends…" lines={6} />}
      {st.error && !st.data && <ErrorState error={st.error} title="Не удалось загрузить темы" onRetry={st.reload} />}
      {st.data && (
        <TopicsBody data={st.data} reload={st.reload} onRefresh={doRefresh} showHidden={showHidden} setShowHidden={setShowHidden} />
      )}
    </div>
  );
}

function TopicsBody({
  data,
  reload,
  onRefresh,
  showHidden,
  setShowHidden,
}: {
  data: TopicsResponse;
  reload: () => Promise<void>;
  onRefresh: () => void;
  showHidden: boolean;
  setShowHidden: (v: boolean) => void;
}) {
  const { meta, weights, formula } = data;
  const estimated = meta.baseline?.estimated ?? 0;
  if (data.topics.length === 0 && data.refreshing) {
    return <Loading label="Загружаю популярные темы из Wikimedia Pageviews и Google Trends…" lines={6} />;
  }
  if (data.topics.length === 0 && meta.error) {
    return <ErrorState error={{ message: meta.error, stage: "topics" }} title="Не удалось загрузить темы" onRetry={onRefresh} />;
  }
  return (
    <>
      {data.refreshing && (
        <div className="banner banner-ok" role="status">
          <div className="spinner" aria-hidden />
          <div>
            <b>Загружаю свежие темы</b> из Wikimedia Pageviews и Google Trends… Пока показаны{" "}
            {meta.source === "cache" ? "темы из сохранённого снимка" : "темы прошлой загрузки"} — список обновится сам.
          </div>
        </div>
      )}
      <div className={`banner ${meta.source === "cache" ? "banner-warn" : "banner-ok"}`}>
        <span className="banner-icon">{meta.source === "cache" ? "💾" : "📡"}</span>
        <div>
          {meta.source === "cache" ? (
            <b>Показан сохранённый снимок реальных данных</b>
          ) : (
            <b>Живые данные</b>
          )}{" "}
          · просмотры за {meta.pageviews_date || "—"} · загружено {fmtDate(meta.fetched_at)}
          {meta.trends_ok === false && <span className="warn-text"> · Google Trends недоступен: {meta.trends_error}</span>}
          {meta.trends_ok && meta.trends_count ? <span> · трендов Google: {meta.trends_count}</span> : null}
          {estimated > 0 && (
            <div className="muted small">
              Для {estimated} тем часть прошлой недели оценена по порогу топ-1000 (API Wikimedia ограничил частоту запросов) — рост
              у них показан как «не меньше».
            </div>
          )}
          {meta.error && <div className="warn-text">{meta.error}</div>}
        </div>
      </div>

      <details className="formula card">
        <summary>
          <b>Почему тема считается популярной?</b> Формула и текущие веса (они адаптируются по выбору редактора)
        </summary>
        <p className="mono">{formula.text}</p>
        <ul className="formula-list">
          {Object.entries(formula.components).map(([k, v]) => (
            <li key={k}>
              <span className="swatch" style={{ background: FACTOR_COLOR[k] }} /> {v}
              <div className="weight-row">
                <span>
                  вес {formula.labels[k]}: <b>{weights[k]?.toFixed(3)}</b>
                </span>
                <Bar value={weights[k] ?? 0} max={1} color={FACTOR_COLOR[k]} />
              </div>
            </li>
          ))}
        </ul>
        <p className="muted">
          Отфильтрованы служебные страницы, заглавная, списки и материалы 18+.{" "}
          {meta.rejected && meta.rejected.length > 0 && (
            <>Примеры отсеянных: {meta.rejected.slice(0, 5).map((r) => `${r.title} (${r.reason})`).join(", ")}.</>
          )}{" "}
          <Link to="/adaptation">История изменения весов →</Link>
        </p>
      </details>

      <div className="list-toolbar">
        <span className="muted">
          {data.topics.length} тем, отсортировано по баллу популярности
        </span>
        {data.hidden_count > 0 && (
          <label className="muted">
            <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} /> показать отклонённые ({data.hidden_count})
          </label>
        )}
      </div>

      {data.topics.length === 0 ? (
        <Empty icon="🔍" title="Тем нет">
          Все темы отфильтрованы или отклонены. Нажмите «Обновить темы».
        </Empty>
      ) : (
        <div className="topic-grid">
          {data.topics.map((t, i) => (
            <TopicCard key={t.id} topic={t} place={i + 1} weights={weights} onChanged={reload} />
          ))}
        </div>
      )}

      {data.earlier.length > 0 && (
        <section className="earlier">
          <h2>Темы с опросниками, которых сейчас нет в топе</h2>
          <p className="muted small">Данные популярности — на момент, когда тема была выбрана.</p>
          <div className="topic-grid">
            {data.earlier.map((t) => (
              <TopicCard key={t.id} topic={t} place={null} weights={weights} onChanged={reload} />
            ))}
          </div>
        </section>
      )}
    </>
  );
}

function TopicCard({
  topic: t,
  place,
  weights,
  onChanged,
}: {
  topic: Topic;
  place: number | null;
  weights: Record<string, number>;
  onChanged: () => Promise<void>;
}) {
  const nav = useNavigate();
  const act = useAction();
  const totalQ = Object.values(t.quizzes).reduce((a, b) => a + (b ?? 0), 0);
  return (
    <article className={`card topic-card ${t.hidden ? "is-hidden" : ""}`}>
      <div className="topic-top">
        <span className="rank">{place === null ? "★" : `#${place}`}</span>
        {t.thumbnail_url ? (
          <img className="topic-thumb" src={t.thumbnail_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
        ) : (
          <div className="topic-thumb placeholder" aria-hidden>
            📰
          </div>
        )}
        <div className="topic-title">
          <h3>
            <Link to={`/editor/topics/${t.id}`}>{t.title}</Link>
          </h3>
          {t.description && <p className="muted">{t.description}</p>}
        </div>
        <div className="score" title="Балл популярности (0–100)">
          <span>{t.score.toFixed(0)}</span>
          <small>балл</small>
        </div>
      </div>

      <div className="stacked" aria-label="Вклад факторов в балл">
        {Object.entries(t.contributions).map(([k, v]) => (
          <div key={k} className="stacked-seg" style={{ width: `${v}%`, background: FACTOR_COLOR[k] }} title={`${k}: ${v}`} />
        ))}
      </div>
      <div className="metrics">
        <span>👁 {fmtInt(t.views_1d)} за сутки</span>
        <span className={t.growth >= 1.15 ? "up" : ""} title={t.views_7d_estimated ? "Оценка снизу: часть недели статьи не было в топ-1000" : undefined}>
          📈 {t.views_7d_estimated ? "≥" : ""}×{t.growth.toFixed(1)} к неделе
        </span>
        {t.trend && <span className="trend">🔥 Google Trends: «{t.trend.query}»</span>}
      </div>
      <ul className="reasons">
        {t.reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
      <div className="topic-links">
        <a href={t.links.wikipedia} target="_blank" rel="noreferrer">
          Википедия ↗
        </a>
        <a href={t.links.pageviews} target="_blank" rel="noreferrer">
          График просмотров ↗
        </a>
        {t.links.trends && (
          <a href={t.links.trends} target="_blank" rel="noreferrer">
            Google Trends ↗
          </a>
        )}
        {t.data_source === "cache" && <span className="tiny-tag">снимок</span>}
      </div>
      <InlineError error={act.error} />
      <div className="card-actions">
        <button className="btn btn-primary" onClick={() => nav(`/editor/topics/${t.id}`)}>
          Материалы и опросники →
        </button>
        {totalQ > 0 && <span className="tiny-tag ok">опросников: {totalQ}</span>}
        {t.hidden ? (
          <button className="btn btn-ghost" disabled={act.busy} onClick={async () => { await act.run(() => api.restoreTopic(t.id)); await onChanged(); }}>
            Вернуть
          </button>
        ) : (
          <button
            className="btn btn-ghost"
            disabled={act.busy}
            title={`Скрыть тему. Веса формулы сдвинутся от её профиля (сейчас просмотры ${weights.views?.toFixed(2)}, рост ${weights.growth?.toFixed(2)})`}
            onClick={async () => {
              await act.run(() => api.dismissTopic(t.id));
              await onChanged();
            }}
          >
            👎 Неинтересно
          </button>
        )}
      </div>
    </article>
  );
}
