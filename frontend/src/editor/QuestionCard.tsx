import { useState } from "react";
import { api } from "../api";
import { SourceChip } from "../components/SourceChip";
import { SourcedImage } from "../components/SourcedImage";
import { InlineError, LevelChip, MechanicBadge } from "../components/ui";
import { useAction } from "../hooks";
import type { EditorQuestion, Option, QuizDetail, Revision } from "../types";
import { authorLabel, fmtDate, LEVEL_LABEL, pct } from "../util";
import QuestionForm from "./QuestionForm";

export default function QuestionCard({
  index,
  q,
  detail,
  onDetail,
}: {
  index: number;
  q: EditorQuestion;
  detail: QuizDetail;
  onDetail: (d: QuizDetail) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [history, setHistory] = useState<Revision[] | null>(null);
  const [voteNote, setVoteNote] = useState<string | null>(null);
  const act = useAction();
  const src = (id: number | null | undefined) => (id ? detail.sources[String(id)] : undefined);
  const img = src(q.image_source_id);

  const vote = async (v: "up" | "down") => {
    const r = await act.run(() => api.vote(q.id, v));
    if (r) {
      setVoteNote(
        v === "up"
          ? "Спасибо! Вопрос будет чаще в игре; механика и тип источника получили больший вес для будущих генераций."
          : "Учтено: вопрос реже в игре; вес механики и типа источника снижен — см. «Адаптация».",
      );
      const d = await api.quiz(detail.quiz.id);
      onDetail(d);
    }
  };

  return (
    <article className={`card question-card q-${q.status} ${q.enabled ? "" : "is-off"}`} id={`q-${q.id}`}>
      <header className="q-head">
        <span className="q-num">№{index}</span>
        <MechanicBadge mechanic={q.mechanic} />
        <span className="q-level" title={`Рейтинг вопроса ${q.rating} (начальный ${q.initial_rating})`}>
          {q.level_changed ? (
            <>
              <LevelChip level={q.base_difficulty} /> → <LevelChip level={q.level} /> <span className="tiny-tag adapt">изменено игроками</span>
            </>
          ) : (
            <LevelChip level={q.level} />
          )}
        </span>
        <span className={`tiny-tag ${q.status === "approved" ? "ok" : ""}`}>{q.status === "approved" ? "проверен" : "черновик"}</span>
        <span className="tiny-tag">{q.origin === "llm" ? "ИИ" : q.origin === "editor" ? "редактор" : "правила"} · v{q.version}</span>
        {!q.enabled && <span className="tiny-tag warn">выключен</span>}
      </header>

      {editing ? (
        <QuestionForm
          q={q}
          detail={detail}
          onCancel={() => setEditing(false)}
          onSaved={(d) => {
            onDetail(d);
            setEditing(false);
          }}
        />
      ) : (
        <div className="q-body">
          {img?.image && (
            <SourcedImage
              className="q-image"
              src={img.image.thumb_url}
              alt="Изображение вопроса"
              author={img.image.author}
              license={img.image.license}
              licenseUrl={img.image.license_url}
              filePage={img.image.file_page}
            />
          )}
          <p className="q-prompt">{q.prompt}</p>
          <AnswerView q={q} detail={detail} />
          {q.explanation && <p className="q-expl">💡 {q.explanation}</p>}
          <div className="trace">
            <div className="trace-title">🔎 На чём основан вопрос</div>
            <blockquote>{q.support_snippet}</blockquote>
            <div className="chips">
              {q.source_ids.map((sid) => {
                const s = src(sid);
                return s ? <SourceChip key={sid} source={s} snippet={q.support_snippet} /> : <span key={sid} className="tiny-tag">источник #{sid}</span>;
              })}
            </div>
          </div>
          {q.warnings.length > 0 && (
            <ul className="warnings">
              {q.warnings.map((w) => (
                <li key={w}>⚠️ {w}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="q-stats">
        <span title="Ответов игроков">🎯 {q.stats.attempts} отв.</span>
        <span title="Доля верных">✔ {pct(q.stats.accuracy)}</span>
        <span title="Пропуски">⏭ {q.stats.skips}</span>
        <span title="Среднее время">⏱ {q.stats.avg_time_s ?? "—"} с</span>
        <span title="Рейтинг сложности (Эло)">📊 {q.rating.toFixed(0)}</span>
        <span title="Вес при выборе следующего вопроса">⚖️ вес {q.weight.toFixed(2)}</span>
      </div>

      {q.pending && <PendingDraft q={q} rev={q.pending} detail={detail} onDetail={onDetail} />}

      {!editing && (
        <div className="q-actions">
          <button className="btn btn-small" onClick={() => setEditing(true)}>
            ✏️ Править
          </button>
          <button className="btn btn-small btn-ghost" disabled={act.busy} onClick={() => vote("up")} title="Хороший вопрос">
            👍 {q.stats.thumbs_up}
          </button>
          <button className="btn btn-small btn-ghost" disabled={act.busy} onClick={() => vote("down")} title="Плохой вопрос">
            👎 {q.stats.thumbs_down}
          </button>
          <button
            className="btn btn-small btn-ghost"
            disabled={act.busy || !!q.pending}
            title="Создать новый вариант вопроса (ИИ, если задан ключ в .env, иначе генератор по правилам). Он попадёт в черновик и не заменит текущий без вашей проверки."
            onClick={async () => {
              const r = await act.run(() => api.regenerate(q.id, "auto"));
              if (r) onDetail(r.quiz);
            }}
          >
            🔄 Перегенерировать
          </button>
          <button
            className="btn btn-small btn-ghost"
            onClick={async () => {
              if (history) return setHistory(null);
              const r = await act.run(() => api.revisions(q.id));
              if (r) setHistory(r.revisions);
            }}
          >
            🕘 История
          </button>
          <button
            className="btn btn-small btn-ghost"
            disabled={act.busy}
            onClick={async () => {
              const r = await act.run(() => api.setEnabled(q.id, !q.enabled));
              if (r) onDetail(r.quiz);
            }}
          >
            {q.enabled ? "🚫 Выключить" : "✅ Включить"}
          </button>
        </div>
      )}
      {voteNote && <p className="adapt-inline">🧠 {voteNote}</p>}
      <InlineError error={act.error} />
      {history && (
        <ol className="history">
          {history.map((r) => (
            <li key={r.id} className={`rev rev-${r.status}`}>
              <b>{r.version ? `v${r.version}` : "черновик"}</b> · {r.status === "current" ? "текущая" : r.status === "superseded" ? "заменена" : r.status === "pending" ? "ждёт проверки" : "отклонена"} ·{" "}
              {authorLabel(r.author)} · {fmtDate(r.created_at)}
              <div className="small">{r.content.prompt}</div>
              {r.note && <div className="small muted">{r.note}</div>}
            </li>
          ))}
        </ol>
      )}
    </article>
  );
}

function optText(o: Option) {
  return o.text;
}

export function AnswerView({ q, detail }: { q: { mechanic: string; options: Option[]; answer: unknown }; detail: QuizDetail }) {
  if (q.mechanic === "truefalse") {
    return (
      <p className="answer-line">
        Правильный ответ: <b className={q.answer ? "tf-true" : "tf-false"}>{q.answer ? "Правда" : "Вымысел"}</b>
      </p>
    );
  }
  if (q.mechanic === "ordering") {
    const byId = Object.fromEntries(q.options.map((o) => [o.id, o]));
    return (
      <ol className="order-answer">
        {(q.answer as string[]).map((id) => (
          <li key={id}>
            {byId[id] ? optText(byId[id]) : id}
            {byId[id]?.year && <span className="tiny-tag">{byId[id].year}</span>}
          </li>
        ))}
      </ol>
    );
  }
  const withImages = q.options.some((o) => o.image_source_id);
  return (
    <ul className={`options-view ${withImages ? "img-options" : ""}`}>
      {q.options.map((o) => {
        const s = o.image_source_id ? detail.sources[String(o.image_source_id)] : undefined;
        return (
          <li key={o.id} className={o.id === q.answer ? "correct" : ""}>
            {s?.image && <img src={s.image.thumb_url} alt={o.text} loading="lazy" referrerPolicy="no-referrer" />}
            <span>
              {o.id === q.answer ? "✓ " : ""}
              {o.text}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function PendingDraft({ q, rev, detail, onDetail }: { q: EditorQuestion; rev: Revision; detail: QuizDetail; onDetail: (d: QuizDetail) => void }) {
  const act = useAction();
  const c = rev.content;
  return (
    <div className="pending">
      <div className="pending-head">
        🤖 <b>Черновик перегенерации ждёт проверки.</b> Текущий вопрос не изменён, пока вы не примете черновик.
        {rev.note && rev.note.includes(" · ") && <div className="muted small">{rev.note.split(" · ").slice(1).join(" · ")}</div>}
      </div>
      <div className="diff">
        <div>
          <div className="diff-label">Сейчас (v{q.version})</div>
          <p>{q.prompt}</p>
          <AnswerView q={q} detail={detail} />
        </div>
        <div>
          <div className="diff-label new">Черновик · {authorLabel(rev.author)} · {LEVEL_LABEL[c.difficulty]}</div>
          <p>{c.prompt}</p>
          <AnswerView q={{ mechanic: c.mechanic, options: c.options, answer: c.answer }} detail={detail} />
          <blockquote className="small">{c.support_snippet}</blockquote>
          <div className="chips">
            {c.source_ids.map((sid) => {
              const s = detail.sources[String(sid)];
              return s ? <SourceChip key={sid} source={s} snippet={c.support_snippet} /> : null;
            })}
          </div>
          {rev.warnings.length > 0 && <div className="warn-text small">⚠️ {rev.warnings.join("; ")}</div>}
        </div>
      </div>
      <div className="q-actions">
        <button
          className="btn btn-small btn-success"
          disabled={act.busy}
          onClick={async () => {
            const r = await act.run(() => api.approve(rev.id));
            if (r) onDetail(r.quiz);
          }}
        >
          ✓ Принять черновик
        </button>
        <button
          className="btn btn-small btn-ghost"
          disabled={act.busy}
          onClick={async () => {
            const r = await act.run(() => api.reject(rev.id));
            if (r) onDetail(r.quiz);
          }}
        >
          ✕ Отклонить
        </button>
      </div>
      <InlineError error={act.error} />
    </div>
  );
}
