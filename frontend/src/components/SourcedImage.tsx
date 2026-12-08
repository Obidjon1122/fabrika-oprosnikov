import { useState } from "react";
import { brokenMedia } from "../hooks";

interface Props {
  src: string;
  alt: string;
  author?: string;
  license?: string;
  licenseUrl?: string | null;
  filePage?: string;
  className?: string;
  showCredit?: boolean;
}

/** Image with a visible error state + retry, and attribution (author, licence, file page). */
export function SourcedImage({ src, alt, author, license, licenseUrl, filePage, className = "", showCredit = true }: Props) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");
  // Testing aid: first attempt uses a broken URL when "broken media" mode is on.
  const url = attempt === 0 && brokenMedia.get() ? "https://upload.wikimedia.org/__broken__/x.jpg" : src;

  return (
    <figure className={`sourced-image ${className} state-${state}`}>
      <div className="img-frame">
        {state !== "error" && (
          <img
            key={attempt}
            src={url}
            alt={alt}
            loading="lazy"
            referrerPolicy="no-referrer"
            onLoad={() => setState("ok")}
            onError={() => setState("error")}
          />
        )}
        {state === "loading" && <div className="img-loading" aria-hidden />}
        {state === "error" && (
          <div className="img-error" role="alert">
            <span>🖼️ Не удалось загрузить изображение</span>
            <small>Этап: загрузка медиа (Wikimedia Commons)</small>
            <button
              type="button"
              className="btn btn-small"
              onClick={() => {
                setState("loading");
                setAttempt((a) => a + 1);
              }}
            >
              ↻ Повторить
            </button>
          </div>
        )}
      </div>
      {showCredit && (author || license) && (
        <figcaption className="credit">
          {author && <span>Автор: {author}</span>}
          {license && (
            <span>
              {" · "}
              {licenseUrl ? (
                <a href={licenseUrl} target="_blank" rel="noreferrer">
                  {license}
                </a>
              ) : (
                license
              )}
            </span>
          )}
          {filePage && (
            <span>
              {" · "}
              <a href={filePage} target="_blank" rel="noreferrer">
                файл на Commons ↗
              </a>
            </span>
          )}
        </figcaption>
      )}
    </figure>
  );
}
