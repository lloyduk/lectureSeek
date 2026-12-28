import { useEffect, useRef, useState } from "react";
import { mediaUrl } from "./api";
import { clock } from "./format";

export interface Moment {
  lectureId: string;
  filename: string;
  isVideo: boolean;
  start: number;
}

/** One player per lecture (App gives it the lecture as its key). */
export function Player({ moment, onClose }: { moment: Moment; onClose: () => void }) {
  const media = useRef<HTMLVideoElement>(null);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const player = media.current!;
    if (player.src) {
      player.currentTime = moment.start;
    } else {
      // "#t=" makes the browser start there directly instead of playing from 0 and then jumping.
      player.src = `${mediaUrl(moment.lectureId)}#t=${moment.start}`;
    }
    player.play().catch((error: Error) => {
      if (error.name === "NotAllowedError") setNotice("Press play to start.");
    });
  }, [moment]);

  const Media = moment.isVideo ? "video" : ("audio" as "video"); // the same API for both
  return (
    <section className="player" aria-label="Player">
      <div className="player-title">
        <p>
          <strong>{moment.filename}</strong> <span className="muted">from {clock(moment.start)}</span>
        </p>
        <button onClick={onClose}>Close</button>
      </div>
      <Media
        ref={media}
        controls
        playsInline
        onWaiting={() => setNotice("Loading…")}
        onPlaying={() => setNotice("")}
        onError={() =>
          setNotice(
            "This recording can't be played. The file may be missing, or your browser may not support its format.",
          )
        }
      />
      <p role="status" className="muted">{notice}</p>
    </section>
  );
}
