export interface Lecture {
  id: string;
  filename: string;
  content_type: string;
  stage: "audio" | "transcribe" | "index" | "done";
  status: "queued" | "processing" | "done" | "failed";
  attempts: number;
  transcribed_percent: number;
  error: string | null;
}

export interface SearchResult {
  lecture_id: string;
  filename: string;
  content_type: string;
  start_seconds: number;
  end_seconds: number;
  text: string;
}

const UNREACHABLE = "Can't reach the server. Check that it is running, then try again.";

export const mediaUrl = (lectureId: string) => `/api/lectures/${lectureId}/media`;

/** Turn a failed response into one sentence a person can act on. */
function explain(status: number, body: string): string {
  if (status === 413) return "This file is too large. The limit is 4 GB.";
  if (status === 502 || status === 504) return UNREACHABLE;
  try {
    const { detail } = JSON.parse(body);
    if (typeof detail === "string") return detail;
    if (typeof detail?.message === "string") return detail.message;
  } catch {
    // Not JSON. Fall through to the general message.
  }
  return `Something went wrong on the server (error ${status}). Try again in a moment.`;
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Error(UNREACHABLE);
  }
  if (!response.ok) throw new Error(explain(response.status, await response.text()));
  return response.json();
}

export const listLectures = (signal?: AbortSignal) => getJson<Lecture[]>("/lectures", signal);

export async function search(query: string, signal?: AbortSignal): Promise<SearchResult[]> {
  const parameters = new URLSearchParams({ q: query, limit: "5" });
  const body = await getJson<{ results: SearchResult[] }>(`/search?${parameters}`, signal);
  return body.results;
}

/** Uses XMLHttpRequest because fetch cannot report how much of an upload was sent. */
export function upload(
  file: File,
  onProgress: (percent: number) => void,
  signal: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.floor((100 * event.loaded) / event.total));
    };
    request.onload = () => {
      if (request.status === 202) resolve();
      else if (request.status === 415) reject(new Error(`"${file.name}" is not an audio or video file.`));
      else reject(new Error(explain(request.status, request.responseText)));
    };
    request.onerror = () => reject(new Error(UNREACHABLE));
    request.onabort = () => reject(new DOMException("Cancelled", "AbortError"));
    signal.addEventListener("abort", () => request.abort());

    const form = new FormData();
    form.append("file", file);
    request.open("POST", "/api/lectures");
    request.send(form);
  });
}
