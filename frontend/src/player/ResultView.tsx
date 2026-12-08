import { Link } from "react-router-dom";
import type { PlaySummary } from "../types";
import { MECH_ICON, signed, sourceLabel } from "../util";

export default function ResultView({ s, onReplay }: { s: PlaySummary; onReplay: () => void }) {
  const acc = Math.round(s.accuracy * 100);
  const delta = (s.play.rating_end ?? s.play.rating_start) - s.play.rating_start;
  return (
    <div className="results">
      {s.accuracy >= 0.7 && <Confetti />}
      <section className="result-hero">
        <div className="ring" style={{ ["--p" as string]: `${acc}` }}>
          <span>{acc}%</span>
        </div>
        <div>
          <small>{s.quiz.topic_title}</small>
          <h1>{s.grade.title}</h1>
          <p>{s.grade.text}</p>
          <div className="result-stats">
            <span>
              ⭐ <b>{s.play.score}</b> очков
            </span>
            <span>
              ✔ {Math.round(s.play.correct * 10) / 10} из {s.play.answered}
            </span>
            <span>🔥 лучшая серия {s.play.max_streak}</span>
            {!s.play.preview && (
              <span>
                🧠 рейтинг {s.play.rating_start.toFixed(0)} → {(s.play.rating_end ?? s.play.rating_start).toFixed(0)} ({signed(delta)})
              </span>
            )}
          </div>
          <div className="result-actions">
            <button className="btn-game" onClick={onReplay}>
              ↻ Сыграть ещё
            </button>
            <Link className="btn-game ghost" to="/play">
              К викторинам
            </Link>
          </div>
          {!s.play.preview && (
            <p className="dim small">
              Следующая игра начнётся с вопросов уровня «{s.player.level_label}» — сложность подбирается по вашему рейтингу.
            </p>
          )}
        </div>
      </section>
      <section className="review">
        <h2>Разбор ответов</h2>
        <ol>
          {s.answers.map((a) => (
            <li key={a.question_id} className={a.is_correct ? "ok" : "bad"}>
              <div className="rv-head">
                <span>{a.is_correct ? "✅" : a.skipped ? "⏭" : "❌"}</span>
                <span>{MECH_ICON[a.mechanic]}</span>
                <b>{a.prompt}</b>
                <span className="rv-points">+{a.points}</span>
              </div>
              {a.image && <img className="rv-img" src={a.image.thumb_url} alt="" referrerPolicy="no-referrer" />}
              <div className="small">
                Правильно: <b>{a.correct_text}</b> · {(a.time_ms / 1000).toFixed(1)} с
                {a.current_version !== a.version_played && <span className="tiny-tag"> вопрос с тех пор исправлен редактором</span>}
              </div>
              {a.explanation && <div className="small dim">{a.explanation}</div>}
              <div className="small">
                {a.sources.map((src) => (
                  <a key={src.id} href={src.url} target="_blank" rel="noreferrer" className="src-link">
                    {sourceLabel(src.kind, src.title)} ↗
                  </a>
                ))}
              </div>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function Confetti() {
  return (
    <div className="confetti" aria-hidden>
      {Array.from({ length: 36 }).map((_, i) => (
        <i key={i} style={{ left: `${(i * 37) % 100}%`, animationDelay: `${(i % 9) * 0.12}s`, background: `hsl(${(i * 47) % 360} 90% 60%)` }} />
      ))}
    </div>
  );
}
