import { useEffect, useState } from "react";
import { Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { brokenMedia } from "./hooks";
import AdaptationPage from "./editor/AdaptationPage";
import QuizEditorPage from "./editor/QuizEditorPage";
import TopicPage from "./editor/TopicPage";
import TopicsPage from "./editor/TopicsPage";
import CatalogPage from "./player/CatalogPage";
import PlayPage from "./player/PlayPage";

export default function App() {
  const loc = useLocation();
  const isPlayer = loc.pathname.startsWith("/play");
  const [broken, setBroken] = useState(brokenMedia.get());

  useEffect(() => {
    document.body.dataset.mode = isPlayer ? "player" : "editor";
  }, [isPlayer]);

  return (
    <div className={`app mode-${isPlayer ? "player" : "editor"}`}>
      <header className="topbar">
        <NavLink to="/editor" className="brand">
          <span className="brand-mark" aria-hidden>
            Ф
          </span>
          <span className="brand-text">
            Фабрика <b>опросников</b>
          </span>
        </NavLink>
        <nav className="modes" aria-label="Режим">
          <NavLink to="/editor" className={({ isActive }) => `mode-link ${isActive || loc.pathname.startsWith("/editor/") ? "active" : ""}`} end>
            ✍️ <span>Редакция</span>
          </NavLink>
          <NavLink to="/play" className="mode-link">
            🎮 <span>Игра</span>
          </NavLink>
          <NavLink to="/adaptation" className="mode-link">
            🧠 <span>Адаптация</span>
          </NavLink>
        </nav>
      </header>
      <main className="page">
        <Routes>
          <Route path="/" element={<Navigate to="/editor" replace />} />
          <Route path="/editor" element={<TopicsPage />} />
          <Route path="/editor/topics/:id" element={<TopicPage />} />
          <Route path="/editor/quizzes/:id" element={<QuizEditorPage />} />
          <Route path="/adaptation" element={<AdaptationPage />} />
          <Route path="/play" element={<CatalogPage />} />
          <Route path="/play/:quizId" element={<PlayPage />} />
          <Route path="*" element={<Navigate to="/editor" replace />} />
        </Routes>
      </main>
      <footer className="footer">
        <span>
          Данные: Wikimedia Pageviews · Google Trends · Wikipedia · Wikidata · Wikimedia Commons. Тексты — CC BY-SA, изображения — по
          лицензиям авторов.
        </span>
        <label className="check-mode" title="Первая загрузка каждого изображения завершится ошибкой — чтобы проверить состояние ошибки и кнопку «Повторить»">
          <input
            type="checkbox"
            checked={broken}
            onChange={(e) => {
              brokenMedia.set(e.target.checked);
              setBroken(e.target.checked);
            }}
          />{" "}
          Режим проверки: ломать загрузку картинок
        </label>
      </footer>
    </div>
  );
}
