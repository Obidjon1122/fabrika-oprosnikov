import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import type { PlayerInfo } from "./types";

export interface AsyncState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => Promise<void>;
  setData: (d: T | null) => void;
}

/** Load data with explicit loading / error states and a retry function. */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const seq = useRef(0);

  const reload = useCallback(async () => {
    const my = ++seq.current;
    setLoading(true);
    setError(null);
    try {
      const d = await fn();
      if (my === seq.current) setData(d);
    } catch (e) {
      if (my === seq.current) setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
    } finally {
      if (my === seq.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { data, error, loading, reload, setData };
}

/** Run an action with busy/error state (buttons). */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, run, clear: () => setError(null) };
}

const PLAYER_KEY = "qf.player";

/** Anonymous player profile: id in localStorage, rating on the server. */
export function usePlayer() {
  const [player, setPlayer] = useState<PlayerInfo | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const saved = localStorage.getItem(PLAYER_KEY);
      const parsed = saved ? (JSON.parse(saved) as { id: string; name: string }) : null;
      const p = await api.upsertPlayer(parsed?.id ?? null, parsed?.name ?? "Игрок");
      localStorage.setItem(PLAYER_KEY, JSON.stringify({ id: p.id, name: p.name }));
      setPlayer(p);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const rename = useCallback(
    async (name: string) => {
      if (!player) return;
      const p = await api.upsertPlayer(player.id, name);
      localStorage.setItem(PLAYER_KEY, JSON.stringify({ id: p.id, name: p.name }));
      setPlayer(p);
    },
    [player],
  );

  return { player, setPlayer, error, reload: load, rename };
}

/** Testing aid: make the first load of every image fail (to see the media error + retry state). */
export const brokenMedia = {
  get(): boolean {
    return localStorage.getItem("qf.brokenMedia") === "1";
  },
  set(v: boolean) {
    localStorage.setItem("qf.brokenMedia", v ? "1" : "0");
  },
};

export function useInterval(cb: () => void, ms: number | null) {
  const ref = useRef(cb);
  ref.current = cb;
  useEffect(() => {
    if (ms === null) return;
    const id = setInterval(() => ref.current(), ms);
    return () => clearInterval(id);
  }, [ms]);
}
