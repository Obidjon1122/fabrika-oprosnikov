import { useState } from "react";
import { api } from "../api";
import { InlineError } from "../components/ui";
import { useAction } from "../hooks";
import type { EditorQuestion, Option, QuizDetail } from "../types";
import { sourceLabel } from "../util";

const IDS = "abcdef";

export default function QuestionForm({
  q,
  detail,
  onSaved,
  onCancel,
}: {
  q: EditorQuestion;
  detail: QuizDetail;
  onSaved: (d: QuizDetail) => void;
  onCancel: () => void;
}) {
  const initialOptions =
    q.mechanic === "ordering"
      ? (q.answer as string[]).map((id) => q.options.find((o) => o.id === id)!).filter(Boolean)
      : q.options;
  const [prompt, setPrompt] = useState(q.prompt);
  const [options, setOptions] = useState<Option[]>(initialOptions.map((o) => ({ ...o })));
  const [answer, setAnswer] = useState<unknown>(q.answer);
  const [explanation, setExplanation] = useState(q.explanation);
  const [snippet, setSnippet] = useState(q.support_snippet);
  const [sourceIds, setSourceIds] = useState<number[]>(q.source_ids);
  const [imageId, setImageId] = useState<number | null>(q.image_source_id);
  const [difficulty, setDifficulty] = useState(q.base_difficulty);
  const save = useAction();
  const imageOptions = options.some((o) => o.image_source_id);

  const setOpt = (i: number, text: string) => setOptions((os) => os.map((o, j) => (j === i ? { ...o, text } : o)));
  const addOpt = () => {
    const used = new Set(options.map((o) => o.id));
    const id = IDS.split("").find((x) => !used.has(x));
    if (id && options.length < 6) setOptions([...options, { id, text: "" }]);
  };
  const removeOpt = (i: number) => {
    const removed = options[i];
    setOptions(options.filter((_, j) => j !== i));
    if (answer === removed.id) setAnswer(null);
  };
  const move = (i: number, d: -1 | 1) => {
    const j = i + d;
    if (j < 0 || j >= options.length) return;
    const next = [...options];
    [next[i], next[j]] = [next[j], next[i]];
    setOptions(next);
  };

  const submit = async () => {
    const body: Record<string, unknown> = {
      prompt,
      options: q.mechanic === "truefalse" ? [] : options,
      answer: q.mechanic === "ordering" ? options.map((o) => o.id) : answer,
      explanation,
      support_snippet: snippet,
      source_ids: sourceIds,
      image_source_id: imageId,
      difficulty,
    };
    const r = await save.run(() => api.editQuestion(q.id, body));
    if (r) onSaved(r.quiz);
  };

  const allSources = [
    ...detail.available_sources,
    ...q.source_ids
      .filter((id) => !detail.available_sources.some((s) => s.id === id))
      .map((id) => ({ id, kind: detail.sources[String(id)]?.kind ?? "?", title: detail.sources[String(id)]?.title ?? `#${id}` })),
  ];

  return (
    <form
      className="q-form"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <label>
        Текст вопроса
        <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={3} required />
      </label>

      {(q.mechanic === "mcq" || q.mechanic === "image") && (
        <fieldset>
          <legend>Варианты ответа (отметьте правильный)</legend>
          {options.map((o, i) => (
            <div key={o.id} className="opt-row">
              <input type="radio" name={`ans-${q.id}`} checked={answer === o.id} onChange={() => setAnswer(o.id)} aria-label="правильный" />
              {o.image_source_id && detail.sources[String(o.image_source_id)]?.image && (
                <img className="opt-thumb" src={detail.sources[String(o.image_source_id)].image!.thumb_url} alt="" referrerPolicy="no-referrer" />
              )}
              <input value={o.text} onChange={(e) => setOpt(i, e.target.value)} placeholder="Текст варианта" />
              {!imageOptions && options.length > 3 && (
                <button type="button" className="btn btn-small btn-ghost" onClick={() => removeOpt(i)} aria-label="Удалить вариант">
                  ✕
                </button>
              )}
            </div>
          ))}
          {!imageOptions && options.length < 6 && (
            <button type="button" className="btn btn-small btn-ghost" onClick={addOpt}>
              + вариант
            </button>
          )}
        </fieldset>
      )}

      {q.mechanic === "image" && !imageOptions && (
        <fieldset>
          <legend>Изображение вопроса</legend>
          <div className="img-picker">
            {detail.available_images.map((s) => (
              <button
                type="button"
                key={s.id}
                className={`img-pick ${imageId === s.id ? "active" : ""}`}
                onClick={() => setImageId(s.id)}
                title={s.image?.label || s.title}
              >
                <img src={s.image?.thumb_url} alt={s.image?.label || s.title} referrerPolicy="no-referrer" loading="lazy" />
              </button>
            ))}
          </div>
        </fieldset>
      )}

      {q.mechanic === "truefalse" && (
        <fieldset className="radio-row">
          <legend>Утверждение верно?</legend>
          <label>
            <input type="radio" checked={answer === true} onChange={() => setAnswer(true)} /> Правда
          </label>
          <label>
            <input type="radio" checked={answer === false} onChange={() => setAnswer(false)} /> Вымысел
          </label>
        </fieldset>
      )}

      {q.mechanic === "ordering" && (
        <fieldset>
          <legend>Элементы в правильном порядке (игроку они будут перемешаны)</legend>
          {options.map((o, i) => (
            <div key={o.id} className="opt-row">
              <span className="order-n">{i + 1}</span>
              <input value={o.text} onChange={(e) => setOpt(i, e.target.value)} />
              <button type="button" className="btn btn-small btn-ghost" onClick={() => move(i, -1)} aria-label="Выше">
                ↑
              </button>
              <button type="button" className="btn btn-small btn-ghost" onClick={() => move(i, 1)} aria-label="Ниже">
                ↓
              </button>
              {options.length > 3 && (
                <button type="button" className="btn btn-small btn-ghost" onClick={() => removeOpt(i)} aria-label="Удалить">
                  ✕
                </button>
              )}
            </div>
          ))}
          {options.length < 6 && (
            <button type="button" className="btn btn-small btn-ghost" onClick={addOpt}>
              + элемент
            </button>
          )}
        </fieldset>
      )}

      <label>
        Пояснение после ответа
        <textarea value={explanation} onChange={(e) => setExplanation(e.target.value)} rows={2} />
      </label>
      <label>
        Цитата-обоснование (должна дословно быть в источнике; иначе сохранится с предупреждением)
        <textarea value={snippet} onChange={(e) => setSnippet(e.target.value)} rows={3} required />
      </label>
      <fieldset>
        <legend>Источники вопроса</legend>
        <div className="src-checks">
          {allSources.map((s) => (
            <label key={s.id} className="small">
              <input
                type="checkbox"
                checked={sourceIds.includes(s.id)}
                onChange={(e) => setSourceIds(e.target.checked ? [...sourceIds, s.id] : sourceIds.filter((x) => x !== s.id))}
              />{" "}
              {sourceLabel(s.kind, s.title)}
            </label>
          ))}
        </div>
      </fieldset>
      <label className="inline">
        Сложность:{" "}
        <select value={difficulty} onChange={(e) => setDifficulty(Number(e.target.value))}>
          <option value={1}>лёгкий</option>
          <option value={2}>средний</option>
          <option value={3}>сложный</option>
        </select>
        <span className="muted small"> (смена сложности сбрасывает рейтинг вопроса)</span>
      </label>
      {save.error && (
        <div className="inline-error" role="alert">
          ⚠️ {save.error.message}
        </div>
      )}
      <InlineError error={null} />
      <div className="q-actions">
        <button type="submit" className="btn btn-primary" disabled={save.busy}>
          {save.busy ? "Сохраняю…" : "💾 Сохранить правку"}
        </button>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>
          Отмена
        </button>
      </div>
    </form>
  );
}
