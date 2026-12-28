import { useState } from "react";
import type { SearchResult } from "./api";
import { Player, type Moment } from "./Player";
import { Recordings } from "./Recordings";
import { Search } from "./Search";

export function App() {
  const [moment, setMoment] = useState<Moment | null>(null);

  // A new object every time, so choosing the same result again jumps back to its start.
  const play = (result: SearchResult) =>
    setMoment({
      lectureId: result.lecture_id,
      filename: result.filename,
      isVideo: result.content_type.startsWith("video/"),
      start: result.start_seconds,
    });

  return (
    <>
      <header>
        <h1>LectureSeek</h1>
        <p>Find the moment something was said.</p>
      </header>
      <main>
        <Search onPlay={play} playing={moment} />
        <Recordings />
      </main>
      {moment && <Player key={moment.lectureId} moment={moment} onClose={() => setMoment(null)} />}
    </>
  );
}
