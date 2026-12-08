import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { SourcedImage } from "../components/SourcedImage";
import { Empty, ErrorState, KindTag, Loading } from "../components/ui";
import type { SourceItem } from "../types";
import { fmtDate } from "../util";

type Tab = "text" | "wikidata" | "media" | "related";

export default function MaterialsPanel({ topicId, onLoaded }: { topicId: number; onLoaded?: (s: SourceItem[]) => void }) {
  const [sources, setSources] = useState<SourceItem[] | null>(null);
  const [meta, setMeta] = useState<{ data_source: string | null; retrieved_at: string | null; warning?: string | null }>({
    data_source: null,
    retrieved_at: null,
  });
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<Tab>("text");

  const load = async (force = false) => {
    setLoading(true);
    setError(null);
    try {
      let r = force ? null : await api.materials(topicId);
      if (!r || !r.fetched) r = await api.fetchMaterials(topicId, force);
      setSources(r.sources);
      setMeta({ data_source: r.data_source, retrieved_at: r.retrieved_at, warning: "warning" in r ? (r.warning as string | null) : null });
      onLoaded?.(r.sources);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [topicId]);

  const by = (k: string) => (sources ?? []).filter((s) => s.kind === k);
  const text = [...by("summary"), ...by("section")];
  const wd = by("wikidata");
  const media = by("image");
  const related = by("related");

  return (
    <section className="panel materials">
      <header className="panel-head">
        <div>
          <KindTag kind="source">Исходные материалы</KindTag>
          <h2>Что знаем о теме</h2>
        </div>
        <button className="btn btn-ghost" onClick={() => load(true)} disabled={loading}>
          ↻ Обновить
        </button>
      </header>
      {loading && <Loading label="Собираю материалы: Википедия, Wikidata, Commons…" lines={5} />}
      {error && !loading && <ErrorState error={error} title="Материалы не загрузились" onRetry={() => load(true)} />}
      {sources && !loading && !error && (
        <>
          <p className="muted small">
            {meta.data_source === "cache" ? "💾 Из сохранённого снимка" : "📡 Загружено"} {fmtDate(meta.retrieved_at)} · каждый
            источник — ссылка на зафиксированную ревизию / файл / сущность.
            {meta.warning && <span className="warn-text"> {meta.warning}</span>}
          </p>
          <div className="tabs" role="tablist">
            <TabBtn cur={tab} id="text" set={setTab} label={`📑 Текст (${text.length})`} />
            <TabBtn cur={tab} id="wikidata" set={setTab} label={`🗃️ Wikidata (${wd.length ? wd[0].text.split("\n").length : 0})`} />
            <TabBtn cur={tab} id="media" set={setTab} label={`🖼️ Медиа (${media.length})`} />
            <TabBtn cur={tab} id="related" set={setTab} label={`🔗 Похожие (${related.length})`} />
          </div>
          {tab === "text" &&
            (text.length ? (
              <div className="src-list">
                {text.map((s, i) => (
                  <details key={s.id} className="src-item" open={i < 2}>
                    <summary>
                      <span className="src-title">{s.title}</span>
                      <span className="muted small"> · {s.text.length} симв.</span>
                    </summary>
                    <p className="src-text">{s.text}</p>
                    <a href={s.url} target="_blank" rel="noreferrer" className="small">
                      Открыть в Википедии (ревизия) ↗
                    </a>
                  </details>
                ))}
              </div>
            ) : (
              <Empty title="Нет текста" />
            ))}
          {tab === "wikidata" &&
            (wd.length ? (
              <div className="wd-box">
                <ul className="wd-list">
                  {wd[0].text.split("\n").map((l) => {
                    const [k, ...rest] = l.split(": ");
                    return (
                      <li key={l}>
                        <span className="wd-key">{k}</span> <span>{rest.join(": ")}</span>
                      </li>
                    );
                  })}
                </ul>
                <a href={wd[0].url} target="_blank" rel="noreferrer" className="small">
                  Открыть сущность в Wikidata ↗
                </a>
              </div>
            ) : (
              <Empty icon="🗃️" title="Нет данных Wikidata" />
            ))}
          {tab === "media" &&
            (media.length ? (
              <div className="media-grid">
                {media.map((s) => (
                  <div key={s.id} className="media-card">
                    <SourcedImage
                      src={s.image!.thumb_url}
                      alt={s.image!.label || s.title}
                      author={s.image!.author}
                      license={s.image!.license}
                      licenseUrl={s.image!.license_url}
                      filePage={s.image!.file_page}
                    />
                    <div className="media-label">
                      <b>{s.image!.label || "без подписи"}</b>
                      <span className="tiny-tag media">{s.image!.relation}</span>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <Empty icon="🖼️" title="Свободных изображений не найдено">
                Механика «Угадай по картинке» для этой темы может не собраться.
              </Empty>
            ))}
          {tab === "related" &&
            (related.length ? (
              <ul className="related-list">
                {related.map((s) => (
                  <li key={s.id}>
                    <a href={s.url} target="_blank" rel="noreferrer">
                      {s.title}
                    </a>
                    <span className="muted"> — {(s.meta?.description as string) || "без описания"}</span>
                  </li>
                ))}
                <li className="muted small">Похожие статьи (поиск morelike) — источник правдоподобных неверных вариантов.</li>
              </ul>
            ) : (
              <Empty icon="🔗" title="Похожих статей нет" />
            ))}
        </>
      )}
    </section>
  );
}

function TabBtn({ cur, id, set, label }: { cur: Tab; id: Tab; set: (t: Tab) => void; label: string }) {
  return (
    <button role="tab" aria-selected={cur === id} className={`tab ${cur === id ? "active" : ""}`} onClick={() => set(id)}>
      {label}
    </button>
  );
}
