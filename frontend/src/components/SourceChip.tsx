import { useEffect, useState } from "react";
import type { SourceItem } from "../types";
import { KIND_LABEL, splitHighlight } from "../util";

const KIND_ICON: Record<string, string> = { summary: "📄", section: "📑", wikidata: "🗃️", image: "🖼️", related: "🔗" };

/** A clickable source reference; opens the source text with the supporting snippet highlighted. */
export function SourceChip({ source, snippet }: { source: SourceItem; snippet?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={`source-chip src-${source.kind}`} onClick={() => setOpen(true)} title="Показать источник">
        <span aria-hidden>{KIND_ICON[source.kind] ?? "📄"}</span>
        <span className="source-chip-text">{source.title}</span>
        {source.stale && <span className="tiny-tag">старая версия</span>}
      </button>
      {open && <SourceModal source={source} snippet={snippet} onClose={() => setOpen(false)} />}
    </>
  );
}

export function SourceModal({ source, snippet, onClose }: { source: SourceItem; snippet?: string; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const parts = snippet ? splitHighlight(source.text, snippet) : null;
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={source.title} onClick={(e) => e.stopPropagation()}>
        <header className="modal-head">
          <div>
            <span className={`kind-tag kind-source`}>{KIND_LABEL[source.kind] ?? source.kind}</span>
            <h3>{source.title}</h3>
          </div>
          <button className="btn btn-ghost" onClick={onClose} aria-label="Закрыть">
            ✕
          </button>
        </header>
        <div className="modal-body">
          {source.image && <img className="modal-img" src={source.image.thumb_url} alt={source.title} />}
          <p className="source-meta">
            <a href={source.url} target="_blank" rel="noreferrer">
              Открыть оригинал ↗
            </a>
            {source.kind === "section" || source.kind === "summary" ? " · ссылка на зафиксированную ревизию статьи (oldid)" : ""}
            {source.image && (
              <>
                {" · "}Автор: {source.image.author} · Лицензия:{" "}
                {source.image.license_url ? (
                  <a href={source.image.license_url} target="_blank" rel="noreferrer">
                    {source.image.license}
                  </a>
                ) : (
                  source.image.license
                )}
              </>
            )}
            {source.data_source === "cache" && " · из сохранённого снимка"}
          </p>
          {snippet && !parts && (
            <p className="warn-box">Цитата не найдена дословно в этом источнике — проверьте вопрос.</p>
          )}
          <div className="source-text">
            {parts ? (
              <>
                {parts[0]}
                <mark>{parts[1]}</mark>
                {parts[2]}
              </>
            ) : (
              source.text
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
