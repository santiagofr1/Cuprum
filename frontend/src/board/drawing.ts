// What the interface needs of a board drawing. SvgBoard (svg.ts) is one; a WebGL one can take its place.
import type {
  Board, BoardEvents, ClickInfo, Marker, OverlayContent, Pin, Severity, ViewState, Visibility, Where,
} from "./types";

export interface BoardDrawing extends EventTarget {
  // what is drawn now
  readonly board: Board | null;
  readonly layerNames: readonly string[];
  readonly layerColors: Readonly<Record<string, string>>;
  readonly layerVisible: Readonly<Record<string, boolean>>;
  readonly visible: Readonly<Visibility>;
  readonly flipped: boolean;
  readonly selectedNet: number | null;

  setBoard(board: Board, options?: { keepView?: boolean }): void;
  /** A `view` event says it changed; `setView` takes that of another drawing and says nothing. */
  viewState(): ViewState;
  setView(state: ViewState): void;
  fit(): void;
  zoomAt(px: number, py: number, factor: number): void;
  zoomTo(x: number, y: number, mm: number): void;
  setFlipped(flag: boolean): void;
  setLayerVisible(name: string, on: boolean): void;
  setVisible(key: keyof Visibility, on: boolean): void;
  selectNet(code: number): void;
  selectFootprint(refs: string | string[]): void;
  clearSelection(): void;
  setOverlay(name: string, content: OverlayContent, layer?: string | null, opacity?: number): void;
  setOverlayOpacity(name: string, opacity: number): void;
  /** Numbered markers, as big on the screen at any zoom. */
  setMarkers(markers: Marker[], selected?: string | null): void;
  /** Is the board point on screen. */
  isShown(x: number, y: number): boolean;
  clearOverlay(name: string): void;
  mark(id: string, x: number, y: number, severity?: Severity, r?: number): void;
  clearMarks(): void;
  clearMark(id: string): void;
  showFinding(where: Where, mark?: Severity): void;
  setPicker(fn: ((info: ClickInfo) => void) | null): void;
  /** The tool that takes the clicks; a `tool` event says it was changed. */
  setTool(fn: ((info: ClickInfo) => void) | null): void;
  readonly activeTool: ((info: ClickInfo) => void) | null;
  /** Numbered pins, as big on the screen at any zoom. */
  setPins(pins: Pin[]): void;
  destroy(): void;

  addEventListener<K extends keyof BoardEvents>(type: K, listener: (event: BoardEvents[K]) => void): void;
  addEventListener(type: string, listener: EventListenerOrEventListenerObject | null,
    options?: boolean | AddEventListenerOptions): void;
  removeEventListener<K extends keyof BoardEvents>(type: K, listener: (event: BoardEvents[K]) => void): void;
  removeEventListener(type: string, listener: EventListenerOrEventListenerObject | null,
    options?: boolean | EventListenerOptions): void;
}
