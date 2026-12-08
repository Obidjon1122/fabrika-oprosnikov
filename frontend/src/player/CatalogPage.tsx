import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Empty, ErrorState, Loading, MechanicBadge } from "../components/ui";
import { useAction, useAsync, usePlayer } from "../hooks";
import type { QuizBrief } from "../types";

export default function CatalogPage() {
  const st = useAsync(() => api.quizzes("ready"), []);
  const { player, error: pErr, reload: pReload, rename, setPlayer } = usePlayer();
  const [name, setName] = useState<string | null>(null);
  const act = useAction();

  const groups = new Map<string, QuizBrief[]>();
  for (const q of st.data?.quizzes ?? []) {
    const k = q.topic_title ?? "Без темы";
    groups.set(k, [...(groups.get(k) ?? []), q]);
  }

  return (
    <div className="player-page">
      <section className="hero">
        <div>
          <h1>Выбирай викторину</h1>
          <p>Темы, о которых сейчас читают и ищут. Каждый ответ можно проверить по источнику.</p>
        </div>
        <div className="player-card">
          {pErr && <ErrorState error={pErr} compact onRetry={pReload} />}
          {!player && !pErr && <div className="spinner" />}
          {player && (
            <>
              <div className="avatar" aria-hidden>
                {player.name.slice(0, 1).toUpperCase()}
              </div>
              <div>
                {name === null ? (
                  <button className="link-btn" onClick={() => setName(player.name)} title="Изменить имя">
                    {player.name} ✎
                  </button>
                ) : (
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      await rename(name);
                      setName(null);
                    }}
                  >
                    <input className="name-input" value={name} onChange={(e) => setName(e.target.value)} maxLength={40} autoFocus />
                  </form>
                )}
                <div className="lvl">
                  Уровень: <b>{player.level_label}</b> · рейтинг {player.rating.toFixed(0)}
                </div>
                <div className="small dim">
                  Сложность вопросов подбирается по рейтингу.{" "}
                  <button
                    className="link-btn"
                    disabled={act.busy}
                    onClick={async () => {
                      const p = await act.run(() => api.resetPlayer(player.id));
                      if (p) setPlayer(p);
                    }}
                  >
                    Сбросить уровень
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
      </section>

      {st.loading && <Loading label="Загружаю викторины…" />}
      {st.error && <ErrorState error={st.error} onRetry={st.reload} />}
      {st.data && st.data.quizzes.length === 0 && (
        <Empty icon="🎲" title="Пока нет опубликованных викторин">
          В редакции создайте опросники и отметьте их «Готов к публикации». <Link to="/editor">Перейти в редакцию →</Link>
        </Empty>
      )}
      {[...groups.entries()].map(([topic, qs]) => (
        <section key={topic} className="catalog-group">
          <h2>{topic}</h2>
          <div className="catalog-grid">
            {qs.map((q) => (
              <Link key={q.id} to={`/play/${q.id}`} className={`game-card gc-${q.mechanic}`}>
                <MechanicBadge mechanic={q.mechanic} />
                <h3>{q.title}</h3>
                <p>{q.description}</p>
                <div className="gc-foot">
                  <span>{q.questions_per_play} вопросов</span>
                  <span className="play-arrow">Играть ▶</span>
                </div>
              </Link>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
