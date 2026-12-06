import React from "react";
import { Composition } from "remotion";
import { Demo } from "./Demo";
import T from "./timeline.json";

export const Root: React.FC = () => (
  <Composition
    id="Demo"
    component={Demo}
    durationInFrames={T.total}
    fps={T.fps}
    width={1920}
    height={1080}
  />
);
