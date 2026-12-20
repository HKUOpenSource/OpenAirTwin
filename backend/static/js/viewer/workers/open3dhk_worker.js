import {buildGrid} from "./open3dhk_grid.js";

self.onmessage = ({data}) => {
  const result = buildGrid(data);
  self.postMessage(result, [
    ...result.levels.map(level => level.buffer),
    ...result.cells.map(cell => cell.runs.buffer),
  ]);
};
