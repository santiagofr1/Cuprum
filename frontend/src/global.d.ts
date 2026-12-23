import type { SvgBoard } from "./board/svg";

declare global {
  interface Window {
    cuprum?: { viewer: SvgBoard }; // for the browser tests
  }
}
