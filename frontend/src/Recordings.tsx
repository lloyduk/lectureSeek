import { type ChangeEvent, useCallback, useEffect, useRef, useState } from "react";
import { type Lecture, listLectures, upload } from "./api";
import { progressOf } from "./format";

const BUSY_POLL_MS = 1500;
const IDLE_POLL_MS = 15000;

export function Recordings() {
  const { lectures, error, refresh } = useLectures();
  const announcement = useAnnouncements(lectures);

  return (
    <section aria-labelledby="recordings-title">
      <h2 id="recordings-title">Recordings</h2>
      <Upload onUploaded={refresh} />
      <p role="status" className="visually-hidden">{announcement}</p>
      {error && <p role="alert" className="error">{error}</p>}
      {!lectures && !error && <p className="muted">Loading your recordings…</p>}
      {lectures?.length === 0 && (
        <p className="muted">No recordings yet. Upload one and you can search it a few minutes later.</p>
      )}
      {lectures && lectures.length > 0 && (
        <ul className="recordings">
          {lectures.map((lecture) => <Recording key={lecture.id} lecture={lecture} />)}
        </ul>
      )}
    </section>
  );
}

function Recording({ lecture }: { lecture: Lecture }) {
  const { state, label, percent } = progressOf(lecture);
  return (
    <li className={state}>
      <span className="lecture">{lecture.filename}</span>
      <span className="state">
        {label}
        {state === "working" && percent !== null && ` ${percent}%`}
      </span>
      {state === "working" && (
        <progress aria-label={`${lecture.filename}: ${label}`} max={100} value={percent ?? undefined} />
      )}
      {state === "failed" && lecture.error && (
        <details>
          <summary>Technical details</summary>
          <code>{lecture.error}</code>
        </details>
      )}
    </li>
  );
}

function Upload({ onUploaded }: { onUploaded: () => void }) {
  const [sending, setSending] = useState<{ name: string; percent: number } | null>(null);
  const [error, setError] = useState("");
  const running = useRef<AbortController | null>(null);

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // so choosing the same file again works
    if (!file) return;
    setError("");
    setSending({ name: file.name, percent: 0 });
    running.current = new AbortController();
    try {
      await upload(file, (percent) => setSending({ name: file.name, percent }), running.current.signal);
    } catch (problem) {
      if ((problem as Error).name !== "AbortError") setError((problem as Error).message);
    }
    setSending(null);
    onUploaded(); // also after an error: the server may have recorded a failed job
  }

  if (sending) {
    const label = sending.percent < 100 ? "Uploading" : "Saving";
    return (
      <div className="upload">
        <p>
          <span className="lecture">{sending.name}</span>{" "}
          <span className="muted">{label} {sending.percent < 100 && `${sending.percent}%`}</span>
        </p>
        <progress aria-label={`${label} ${sending.name}`} max={100}
          value={sending.percent < 100 ? sending.percent : undefined} />
        <button onClick={() => running.current?.abort()}>Cancel</button>
      </div>
    );
  }
  return (
    <div className="upload">
      <label className="file-button">
        <input type="file" accept="audio/*,video/*" className="visually-hidden" onChange={choose} />
        Upload a recording
      </label>
      <span className="muted">Audio or video, up to 4 GB</span>
      {error && <p role="alert" className="error">{error}</p>}
    </div>
  );
}

/** Keeps the list current: often while something is being processed, rarely otherwise. */
function useLectures() {
  const [lectures, setLectures] = useState<Lecture[] | null>(null);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  const refresh = useCallback(() => setRound((n) => n + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    async function poll() {
      let wait = BUSY_POLL_MS;
      try {
        const latest = await listLectures(controller.signal);
        setLectures(latest);
        setError("");
        if (latest.every((lecture) => progressOf(lecture).state !== "working")) wait = IDLE_POLL_MS;
      } catch (problem) {
        if (controller.signal.aborted) return;
        // Keep showing the last known list, and keep trying.
        setError((problem as Error).message);
        wait = BUSY_POLL_MS * 2;
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll, wait);
    }
    poll();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [round]);

  return { lectures, error, refresh };
}

/** Tells screen reader users when a job ends, without reading out every percent. */
function useAnnouncements(lectures: Lecture[] | null): string {
  const before = useRef(new Map<string, string>());
  const [message, setMessage] = useState("");
  useEffect(() => {
    for (const lecture of lectures ?? []) {
      const { state, label } = progressOf(lecture);
      if (before.current.get(lecture.id) === "working" && state !== "working")
        setMessage(`${lecture.filename}: ${label}`);
      before.current.set(lecture.id, state);
    }
  }, [lectures]);
  return message;
}
