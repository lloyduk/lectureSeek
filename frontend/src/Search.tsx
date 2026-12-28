import { type FormEvent, useRef, useState } from "react";
import { search, type SearchResult } from "./api";
import { clock } from "./format";
import type { Moment } from "./Player";

type State =
  | { name: "idle" }
  | { name: "loading" }
  | { name: "error"; message: string }
  | { name: "done"; query: string; results: SearchResult[] };

interface Props {
  onPlay: (result: SearchResult) => void;
  playing: Moment | null;
}

export function Search({ onPlay, playing }: Props) {
  const [query, setQuery] = useState("");
  const [state, setState] = useState<State>({ name: "idle" });
  const running = useRef<AbortController | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const wanted = query.trim();
    if (!wanted) {
      setState({ name: "error", message: "Type something to search for." });
      return;
    }
    // A slow old search must not replace the results of a newer one.
    running.current?.abort();
    const controller = new AbortController();
    running.current = controller;
    setState({ name: "loading" });
    try {
      const results = await search(wanted, controller.signal);
      if (!controller.signal.aborted) setState({ name: "done", query: wanted, results });
    } catch (error) {
      if (!controller.signal.aborted) setState({ name: "error", message: (error as Error).message });
    }
  }

  return (
    <section aria-label="Search">
      <form role="search" onSubmit={submit}>
        <label htmlFor="query">What do you remember?</label>
        <div className="search-row">
          <input
            id="query"
            type="search"
            value={query}
            maxLength={500}
            placeholder="why lottery winners take the lump sum"
            onChange={(event) => setQuery(event.target.value)}
          />
          <button className="primary">Search</button>
        </div>
      </form>

      <div role="status" className="search-status">
        {state.name === "loading" && <p className="muted">Searching…</p>}
        {state.name === "done" && state.results.length === 0 && (
          <p className="muted">
            Nothing found for “{state.query}”. Try other words, or check below that your recording is
            ready to search.
          </p>
        )}
        {state.name === "done" && state.results.length > 0 && (
          <p className="muted">
            Closest {state.results.length === 1 ? "moment" : `${state.results.length} moments`} for “
            {state.query}”
          </p>
        )}
      </div>
      {state.name === "error" && <p role="alert" className="error">{state.message}</p>}

      {state.name === "done" && state.results.length > 0 && (
        <ol className="results">
          {state.results.map((result) => {
            const isPlaying =
              playing?.lectureId === result.lecture_id && playing.start === result.start_seconds;
            return (
              <li key={`${result.lecture_id}-${result.start_seconds}`}>
                <button className="result" aria-pressed={isPlaying} onClick={() => onPlay(result)}>
                  <span className="where">
                    <span className="time">
                      <span aria-hidden="true">▶ </span>
                      <span className="visually-hidden">Play from </span>
                      {clock(result.start_seconds)}
                    </span>
                    <span className="lecture">{result.filename}</span>
                  </span>
                  <span className="text">{result.text}</span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
