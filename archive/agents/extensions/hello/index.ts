// Minimal example extension: logs once when Pi loads it. Pi discovers extensions/<name>/index.ts.
// Replace with real extensions; see the Pi docs for the extension API.
export default function (pi: any) {
  console.error("[evalharness] hello extension loaded");
}
