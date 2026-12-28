import type { Lecture } from "./api";

/** 655.8 -> "10:55", 3725 -> "1:02:05" */
export function clock(seconds: number): string {
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = String(total % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

export interface Progress {
  state: "working" | "ready" | "failed";
  label: string;
  /** null: we know it is busy, but not how far along it is */
  percent: number | null;
}

const STEPS = {
  audio: "Preparing the audio",
  transcribe: "Transcribing",
  index: "Making it searchable",
  done: "Ready to search",
};

const FAILURES = {
  audio: "We couldn't read any sound in this file. Check that it plays on your device, then upload it again.",
  transcribe: "We couldn't transcribe this recording. Try uploading it again.",
  index: "We transcribed this recording but couldn't make it searchable. Try uploading it again.",
  done: "Something went wrong with this recording. Try uploading it again.",
};

export function progressOf(lecture: Lecture): Progress {
  const { stage, status } = lecture;
  if (status === "failed") return { state: "failed", label: FAILURES[stage], percent: null };
  if (stage === "done") return { state: "ready", label: STEPS.done, percent: 100 };
  // The error of the last attempt stays on the job while it waits for the next one.
  if (status === "queued" && lecture.error)
    return { state: "working", label: `${STEPS[stage]}: that didn't work, trying again soon`, percent: null };
  if (stage === "transcribe" && status === "processing")
    return { state: "working", label: STEPS.transcribe, percent: lecture.transcribed_percent };
  if (status === "queued") return { state: "working", label: `Waiting. Next: ${STEPS[stage].toLowerCase()}`, percent: null };
  return { state: "working", label: STEPS[stage], percent: null };
}
