import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api";
import { SourcedImage } from "../components/SourcedImage";
import { ErrorState, Loading } from "../components/ui";
import { usePlayer } from "../hooks";
import type { Feedback, PlayState, PlaySummary, Presented, PublicQuestion, StartResult } from "../types";
import { signed, sourceLabel } from "../util";
import ResultView from "./ResultView";

type Phase = "loading" | "error" | "question" | "submitting" | "feedback" | "finished";

export default function PlayPage() {
  const quizId = Number(useParams().quizId);
  const [sp] = useSearchParams();
  const preview = sp.get("preview") === "1";
  const { player, error: pErr, reload: pReload } = usePlayer();
  const [phase, setPhase] = useState<Phase>("loading");
  const [err, setErr] = useState<ApiError | null>(null);
  const [meta, setMeta] = useState<StartResult["quiz"] | null>(null);
  const [play, setPlay] = useState<PlayState | null>(null);
  const [cur, setCur] = useState<Presented | null>(null);
  const [next, setNext] = useState<Presented | null>(null);
  const [fb, setFb] = useState<Feedback | null>(null);
  const [history, setHistory] = useState<boolean[]>([]);
  const [summary, setSummary] = useState<PlaySummary | null>(null);
  const [pendingResponse, setPendingResponse] = useState<{ response: unknown; skipped: boolean; time: number } | null>(null);
  const [rating, setRating] = useState<number | null>(null);
  const startedAt = useRef(performance.now());

  const start = useCallback(async () => {
    if (!player) return;
    setPhase("loading");
    setErr(null);
    try {
      const r = await api.startPlay(quizId, player.id, preview);
      setMeta(r.quiz);
      setPlay(r.play);
      setCur({ question: r.question, reason: r.reason, position: r.position, total: r.total });
      setHistory([]);
      setFb(null);
      setSummary(null);
      setRating(r.player.rating);
      startedAt.current = performance.now();
      setPhase("question");
    } catch (e) {
      setErr(e instanceof ApiError ? e : new ApiError(0, String(e)));
      setPhase("error");
    }
  }, [player, quizId, preview]);

  useEffect(() => {
    void start();
  }, [start]);

  const submit = useCallback(
    async (response: unknown, skipped = false, forcedTime?: number) => {
      if (!play || !cur || phase === "submitting" || phase === "feedback") return;
      const time = forcedTime ?? Math.round(performance.now() - startedAt.current);
      setPendingResponse({ response, skipped, time });
      setPhase("submitting");
      setErr(null);
      try {
        const r = await api.answer(play.id, { question_id: cur.question.id, response, time_ms: time, skipped });
        setFb(r.feedback);
        setPlay(r.play);
        setRating(r.player.rating);
        setNext(r.next ?? null);
        setHistory((h) => [...h, r.feedback.is_correct]);
        setPhase("feedback");
      } catch (e) {
        setErr(e instanceof ApiError ? e : new ApiError(0, String(e)));
        setPhase("question");
      }
    },
    [play, cur, phase],
  );

  const goNext = async () => {
    if (next) {
      setCur(next);
      setNext(null);
      setFb(null);
      setPendingResponse(null);
      startedAt.current = performance.now();
      setPhase("question");
    } else if (play) {
      setPhase("loading");
      try {
        setSummary(await api.playSummary(play.id));
        setPhase("finished");
      } catch (e) {
        setErr(e instanceof ApiError ? e : new ApiError(0, String(e)));
        setPhase("error");
      }
    }
  };

  if (pErr) return <div className="player-page"><ErrorState error={pErr} title="Не удалось создать профиль игрока" onRetry={pReload} /></div>;
  if (phase === "loading" || !player) return <div className="player-page"><Loading label="Готовлю вопросы…" /></div>;
  if (phase === "error")
    return (
      <div className="player-page">
        <ErrorState error={err!} title="Игра не запустилась" onRetry={start} />
        <p>
          <Link to="/play" className="link-light">← К викторинам</Link>
        </p>
      </div>
    );
  if (phase === "finished" && summary) return <div className="player-page"><ResultView s={summary} onReplay={start} /></div>;
  if (!cur || !play) return null;

  const q = cur.question;
  return (
    <div className="player-page play">
      {preview && <div className="preview-banner">👁 Предпросмотр редактора: результат не меняет адаптацию</div>}
      <header className="play-head">
        <Link to={preview ? `/editor/quizzes/${quizId}` : "/play"} className="link-light">
          ←
        </Link>
        <div className="play-title">
          <small>{meta?.topic_title}</small>
          <b>{meta?.title}</b>
        </div>
        <div className="hud">
          <span className="hud-score" key={play.score}>
            ⭐ {play.score}
          </span>
          <span className={`hud-streak ${play.streak >= 2 ? "hot" : ""}`} key={`s${play.streak}`} title="Серия верных ответов">
            🔥 {play.streak}
          </span>
          {rating !== null && <span className="hud-rating" title="Ваш рейтинг сложности">🧠 {rating.toFixed(0)}</span>}
        </div>
      </header>
      <div className="progress" aria-label={`Вопрос ${cur.position} из ${cur.total}`}>
        {Array.from({ length: cur.total }).map((_, i) => (
          <span
            key={i}
            className={`seg ${i < history.length ? (history[i] ? "ok" : "bad") : i === history.length ? "now" : ""}`}
          />
        ))}
      </div>

      <QuestionStage
        key={q.id}
        q={q}
        position={cur.position}
        total={cur.total}
        reason={cur.reason}
        phase={phase}
        fb={fb}
        pending={pendingResponse}
        onSubmit={submit}
      />
      {err && phase === "question" && (
        <ErrorState
          error={err}
          title="Ответ не отправлен"
          compact
          onRetry={() => pendingResponse && submit(pendingResponse.response, pendingResponse.skipped, pendingResponse.time)}
        />
      )}
      {phase === "feedback" && fb && <FeedbackPanel fb={fb} onNext={goNext} last={!next} />}
    </div>
  );
}

function QuestionStage({
  q,
  position,
  total,
  reason,
  phase,
  fb,
  pending,
  onSubmit,
}: {
  q: PublicQuestion;
  position: number;
  total: number;
  reason: string;
  phase: Phase;
  fb: Feedback | null;
  pending: { response: unknown } | null;
  onSubmit: (r: unknown, skipped?: boolean, t?: number) => void;
}) {
  const locked = phase !== "question";
  const [order, setOrder] = useState(q.options.map((o) => o.id));
  const [left, setLeft] = useState(q.time_limit_s);
  const [why, setWhy] = useState(false);
  const t0 = useRef(performance.now());

  useEffect(() => {
    if (locked) return;
    const id = setInterval(() => {
      const l = Math.max(0, q.time_limit_s - (performance.now() - t0.current) / 1000);
      setLeft(l);
      if (l <= 0) {
        clearInterval(id);
        onSubmit(null, false, q.time_limit_s * 1000 + 1);
      }
    }, 200);
    return () => clearInterval(id);
  }, [locked, q.time_limit_s, onSubmit]);

  const chosen = pending?.response;
  const correct = fb?.correct_answer;
  const cls = (id: string) => {
    if (!fb) return chosen === id ? "picked" : "";
    if (id === correct) return "right";
    if (id === chosen) return "wrong";
    return "dim";
  };
  const frac = left / q.time_limit_s;
  const byId = Object.fromEntries(q.options.map((o) => [o.id, o]));
  const imageOptions = q.options.some((o) => o.image);

  return (
    <section className={`q-stage ${fb ? (fb.is_correct ? "is-right" : "is-wrong") : ""}`}>
      <div className="q-top">
        <span className="q-pos">
          Вопрос {position}/{total}
        </span>
        <span className={`lvl-chip l${q.level}`}>{q.level_label}</span>
        <button className="why-btn" onClick={() => setWhy(!why)} aria-expanded={why}>
          🧠 почему этот вопрос?
        </button>
        <div className={`timer ${frac < 0.25 ? "low" : ""}`} aria-label={`Осталось ${Math.ceil(left)} секунд`}>
          <svg viewBox="0 0 36 36">
            <circle cx="18" cy="18" r="15.5" className="t-bg" />
            <circle cx="18" cy="18" r="15.5" className="t-fg" strokeDasharray={`${Math.max(0, frac) * 97.4} 97.4`} />
          </svg>
          <span>{Math.ceil(left)}</span>
        </div>
      </div>
      {why && <p className="why-text">{reason}</p>}

      {q.image && (
        <SourcedImage className="q-photo" src={q.image.thumb_url} alt="Изображение к вопросу" author={q.image.author} license={q.image.license} licenseUrl={q.image.license_url} />
      )}
      <h2 className="q-text">{q.prompt}</h2>

      {(q.mechanic === "mcq" || q.mechanic === "image") && (
        <div className={`answers ${imageOptions ? "image-answers" : ""}`}>
          {q.options.map((o, i) => (
            <button key={o.id} className={`answer ${cls(o.id)}`} disabled={locked} onClick={() => onSubmit(o.id)}>
              <span className="key">{"ABCDEF"[i]}</span>
              {o.image ? (
                <SourcedImage src={o.image.thumb_url} alt={o.text} author={o.image.author} license={o.image.license} showCredit={false} />
              ) : null}
              <span className="answer-text">{o.text}</span>
            </button>
          ))}
        </div>
      )}

      {q.mechanic === "truefalse" && (
        <div className="answers tf">
          {[true, false].map((v) => (
            <button
              key={String(v)}
              className={`answer big ${fb ? (v === correct ? "right" : v === chosen ? "wrong" : "dim") : chosen === v ? "picked" : ""}`}
              disabled={locked}
              onClick={() => onSubmit(v)}
            >
              {v ? "✔ Правда" : "✘ Вымысел"}
            </button>
          ))}
        </div>
      )}

      {q.mechanic === "ordering" && (
        <div className="ordering">
          <p className="dim small">Расставьте элементы от ранних к поздним (кнопки ↑ ↓)</p>
          <ol>
            {order.map((id, i) => {
              const ok = fb && Array.isArray(correct) ? (correct as string[])[i] === id : null;
              return (
                <li key={id} className={ok === null ? "" : ok ? "right" : "wrong"}>
                  <span className="order-n">{i + 1}</span>
                  <span className="answer-text">{byId[id]?.text}</span>
                  {!locked && (
                    <span className="order-btns">
                      <button aria-label="Выше" disabled={i === 0} onClick={() => setOrder(swap(order, i, i - 1))}>
                        ↑
                      </button>
                      <button aria-label="Ниже" disabled={i === order.length - 1} onClick={() => setOrder(swap(order, i, i + 1))}>
                        ↓
                      </button>
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
          {!locked && (
            <button className="btn-game" onClick={() => onSubmit(order)}>
              Проверить порядок
            </button>
          )}
        </div>
      )}

      {!locked && (
        <button className="skip" onClick={() => onSubmit(null, true)}>
          Пропустить →
        </button>
      )}
      {phase === "submitting" && <div className="dim small">Проверяю…</div>}
    </section>
  );
}

function swap(a: string[], i: number, j: number) {
  const n = [...a];
  [n[i], n[j]] = [n[j], n[i]];
  return n;
}

function FeedbackPanel({ fb, onNext, last }: { fb: Feedback; onNext: () => void; last: boolean }) {
  const p = fb.points;
  const title = p.skipped
    ? "Пропущено"
    : p.timed_out
      ? "Время вышло ⏰"
      : fb.is_correct
        ? ["Верно! 🎉", "Точно! ✨", "Есть! 💪"][fb.question_id % 3]
        : fb.partial > 0
          ? `Почти! Порядок верен на ${Math.round(fb.partial * 100)}%`
          : "Неверно";
  return (
    <section className={`feedback ${fb.is_correct ? "ok" : "bad"}`} aria-live="polite">
      <div className="fb-head">
        <h3>{title}</h3>
        <span className="fb-points">+{p.points}</span>
      </div>
      <div className="fb-break small">
        база {p.base} × сложность {p.difficulty_mult}
        {p.partial < 1 && p.partial > 0 && ` × ${Math.round(p.partial * 100)}%`}
        {p.time_bonus > 0 && ` + скорость ${p.time_bonus}`}
        {p.streak_mult > 1 && ` × серия ${p.streak_mult.toFixed(1)}`}
      </div>
      {!fb.is_correct && (
        <p>
          Правильный ответ: <b>{fb.correct_text}</b>
        </p>
      )}
      {fb.explanation && <p className="fb-expl">{fb.explanation}</p>}
      <div className="fb-src">
        <span className="dim small">Источник:</span>{" "}
        {fb.sources.map((s) => (
          <a key={s.id} href={s.url} target="_blank" rel="noreferrer" className="src-link">
            {sourceLabel(s.kind, s.title)} ↗
          </a>
        ))}
      </div>
      <div className="fb-rating small">
        {fb.rating.applied ? (
          <>
            🧠 Рейтинг сложности: {fb.rating.before.toFixed(0)} → <b>{fb.rating.after.toFixed(0)}</b> ({signed(fb.rating.delta, 1)}); ожидаемый
            шанс был {Math.round(fb.rating.expected * 100)}%{fb.rating.time_note && ` · ${fb.rating.time_note}`}
          </>
        ) : (
          <>🧠 Предпросмотр: рейтинг не меняется</>
        )}
      </div>
      <button className="btn-game" onClick={onNext} autoFocus>
        {last ? "Результаты 🏁" : "Дальше →"}
      </button>
    </section>
  );
}
