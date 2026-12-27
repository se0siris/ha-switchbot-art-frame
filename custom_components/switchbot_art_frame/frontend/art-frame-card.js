/*
 * SwitchBot Art Frame card: pick an image and show it on the frame.
 *
 * Served by the switchbot_art_frame integration, which also loads it into the
 * frontend, so it only needs adding to a dashboard:
 *
 *   type: custom:switchbot-art-frame-card
 *   entity: sensor.art_frame_eeff_local_images
 *
 * The frame's size and orientation are set in the integration, and read from
 * the sensor's attributes. `size` and `orientation` in the card's config, from
 * before that was possible, still override them.
 *
 * `show_frame_image: true` adds a picture of the image on display, which the
 * integration fetches from the frame's SwitchBot album when the card asks.
 * `frame_image_style` is how it's shown (see STYLES), and `frame_image_size` is
 * small, medium or large. Selecting it opens a larger view, which can be zoomed.
 *
 * `fit` (fill or fit) and `background` (white, black, blur or #rrggbb) are what
 * the card starts with; both can be changed on it once an image is picked.
 *
 * `show_image_count: false` hides how many images the frame holds.
 *
 * An image to send is fitted to the frame in the browser and uploaded as a file to
 * the integration's show_image endpoint, which does what the show_image action
 * does. The file isn't kept on HA, and the image doesn't go through the event
 * bus as action data.
 */

const CARD_TAG = "switchbot-art-frame-card";
const INTEGRATION = "switchbot_art_frame";
const MAX_IMAGES = 10;
// Screen resolution of each frame size (in inches), as [long side, short side].
const SIZES = {
  "13.3": [1600, 1200],
  "7.3": [800, 480],
  "31.5": [2560, 1440],
};
const DEFAULT_SIZE = "13.3"; // if the sensor can't be found
// The frames themselves, in cm: the long and short sides, and the width of the
// border, which is measured from a photo of them.
const MOUNTS = {
  "13.3": { outside: [41, 31], border: 1.5 },
  "7.3": { outside: [25, 20], border: 1.5 },
  "31.5": { outside: [91, 61], border: 1.1 },
};
// JPEG qualities to try, best first, when the PNG is too large to send.
const JPEG_QUALITIES = [0.92, 0.85, 0.75, 0.65, 0.5, 0.4, 0.3];
// SwitchBot's upload endpoint rejects large bodies (413). Its limit isn't
// documented; the error comes from Fastify, whose default is 1 MiB. The image
// is sent to it as base64, a third larger, so keep the file under this
// (the integration's MAX_FILE_BYTES).
const MAX_FILE_BYTES = 674_000;
// When sending gives up, in seconds: the integration's LIST_TIMEOUT (for the
// upload to reach the frame's album) plus its DOWNLOAD_TIMEOUT.
const SEND_TIMEOUT = 180;
const DONE_FOR = 30_000; // how long the tick for "Done" stays up
// How changes to what the card shows are eased: as HA's own cards are.
const EASING = { duration: 300, easing: "ease-out" };
const UPLOAD_URL = "/api/switchbot_art_frame/show_image";
const PICTURE_URL = "/api/switchbot_art_frame/frame_image";
// How the image on display is shown. Each has its own block of CSS, under
// [data-style="..."].
const STYLES = ["framed", "full", "fixed", "backdrop", "footer"];
const DEFAULT_STYLE = "framed";
// Its size, as a fraction of the largest.
const PICTURE_SCALES = { small: 0.5, medium: 0.75, large: 1 };
const DEFAULT_PICTURE_SIZE = "large";
// How long to wait before asking again for a picture that couldn't be had.
const PICTURE_RETRY = 5 * 60_000;
// What goes in the borders, and behind transparent areas: one of these or a
// colour. The same choices as the show_image action (resize.py, services.py).
const BACKGROUNDS = ["white", "black", "blur"];
const COLOUR = /^#[0-9a-fA-F]{6}$/;
const DEFAULT_COLOUR = "#0a1a2f"; // where the colour picker starts
// How far Fill can be zoomed in. At 1 the image just covers the frame.
const MAX_ZOOM = 3;
// How far an arrow key moves the image, as a fraction of the frame.
const KEY_STEP = 0.02;
const ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
// The larger view: how far it zooms in (1 fits the window), how far a tap does,
// and how far a press can stray, in pixels, and still be a tap.
const VIEWER_MAX_ZOOM = 5;
const VIEWER_TAP_ZOOM = 2.5;
const TAP_SLOP = 8;
// Marks the history entry that lets the back button close the larger view.
const VIEWER_STATE = "artFrameViewer";

// The visual editor's fields, as [label, help text].
const FIELDS = {
  entity: ["Art Frame", "The frame's Local images sensor"],
  title: ["Title", "The card's heading. Art Frame if not set"],
  fit: ["Image fit", "How to fit images you send. Can also be switched on the card. Fill if not set"],
  background: [
    "Background",
    "What fills the borders and any transparent areas. A colour can be typed in, such as #0a1a2f. Can also be changed on the card. White if not set",
  ],
  show_image_count: ["Show image count", "Shows how many images the frame holds"],
  show_frame_image: [
    "Show frame image",
    "Shows the image on display, downloaded from SwitchBot. Needs a SwitchBot account",
  ],
  frame_image_style: ["Style", "Framed if not set"],
  frame_image_size: ["Size", "Large if not set"],
};

// The integration's only entities are the Local images sensors. Going by the
// integration finds them even if they've been renamed.
const isArtFrame = (hass, entityId) => hass.entities[entityId]?.platform === INTEGRATION;

// The config a new card starts with. The default fit is spelled out so that the
// editor shows it as selected.
const newConfig = (entity) => ({ entity, fit: "fill" });

/** A frame's proportions as CSS variables: its shape, then the width of its
 *  border and the size of its picture as percentages of its own. */
const mountStyle = (size, landscape) => {
  const { outside, border } = MOUNTS[size];
  const [long, short] = SIZES[size];
  const cm = (Number(size) * 2.54) / Math.hypot(long, short); // per pixel
  const [width, height] = landscape ? outside : outside.toReversed();
  const [w, h] = (landscape ? [long, short] : [short, long]).map((side) => side * cm);
  const percent = (part, whole) => `${((100 * part) / whole).toFixed(3)}%`;
  return {
    "--mount-shape": `${width} / ${height}`,
    "--border-x": percent(border, width),
    "--border-y": percent(border, height),
    "--picture-width": percent(w, width),
    "--picture-height": percent(h, height),
  };
};

const newCanvas = (width, height) =>
  Object.assign(document.createElement("canvas"), { width, height });

/** Whether an image has any transparent areas, going by a small copy of it. */
const hasTransparency = (image) => {
  const ctx = newCanvas(256, 256).getContext("2d", { willReadFrequently: true });
  ctx.drawImage(image, 0, 0, 256, 256);
  const { data } = ctx.getImageData(0, 0, 256, 256);
  for (let i = 3; i < data.length; i += 4) if (data[i] < 250) return true;
  return false;
};

/** Gaussian-blur a canvas in place, extending its edges outwards. */
const blur = (canvas, sigma) => {
  const { width, height } = canvas;
  const ctx = canvas.getContext("2d");
  const pixels = ctx.getImageData(0, 0, width, height);
  const reach = Math.ceil(3 * sigma);
  const weights = Array.from({ length: 2 * reach + 1 }, (_, i) =>
    Math.exp(-((i - reach) ** 2) / (2 * sigma ** 2)),
  );
  const total = weights.reduce((a, b) => a + b);
  // One pass along the rows, then one down the columns.
  const pass = (from, to, length, step, lines, lineStep) => {
    for (let line = 0; line < lines; line++) {
      for (let at = 0; at < length; at++) {
        for (let channel = 0; channel < 3; channel++) {
          let sum = 0;
          for (let i = 0; i < weights.length; i++) {
            const near = Math.min(Math.max(at + i - reach, 0), length - 1);
            sum += weights[i] * from[line * lineStep + near * step + channel];
          }
          to[line * lineStep + at * step + channel] = sum / total;
        }
      }
    }
  };
  const rows = new Float32Array(pixels.data.length);
  pass(pixels.data, rows, width, 4, height, 4 * width);
  pass(rows, pixels.data, height, 4 * width, width, 4);
  ctx.putImageData(pixels, 0, 0);
};

/** Black or white, whichever is easier to read on a #rrggbb colour. */
const textOn = (colour) => {
  const [r, g, b] = [1, 3, 5].map((at) => Number.parseInt(colour.slice(at, at + 2), 16));
  return 0.299 * r + 0.587 * g + 0.114 * b > 150 ? "#000000" : "#ffffff";
};

class SwitchBotArtFrameCard extends HTMLElement {
  /** The config a new card starts with, also used for the card picker's preview. */
  static getStubConfig(hass) {
    return newConfig(Object.keys(hass.states).find((id) => isArtFrame(hass, id)) ?? "");
  }

  /** The visual editor, which HA builds from this. */
  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { filter: { integration: INTEGRATION, domain: "sensor" } } },
        },
        { name: "title", selector: { text: {} } },
        {
          name: "fit",
          selector: {
            select: {
              mode: "dropdown",
              options: [
                { value: "fill", label: "Fill: crop to fill the frame" },
                { value: "fit", label: "Fit: whole image, with borders" },
              ],
            },
          },
        },
        {
          name: "background",
          selector: {
            select: {
              mode: "dropdown",
              custom_value: true,
              options: [
                { value: "white", label: "White" },
                { value: "black", label: "Black" },
                { value: "blur", label: "Blurred copy of the image" },
              ],
            },
          },
        },
        // The default is what the switch shows until it's changed.
        { name: "show_image_count", default: true, selector: { boolean: {} } },
        { name: "show_frame_image", selector: { boolean: {} } },
        {
          name: "frame_image_style",
          visible: { field: "show_frame_image", value: true },
          selector: {
            select: {
              mode: "dropdown",
              options: [
                { value: "framed", label: "Framed: as it looks on the wall" },
                { value: "full", label: "Full picture: the picture fills the card" },
                { value: "fixed", label: "Fixed shape: the card is always 4:3" },
                { value: "backdrop", label: "Backdrop: in front of a blurred copy" },
                { value: "footer", label: "Footer: with the title below" },
              ],
            },
          },
        },
        {
          name: "frame_image_size",
          visible: [
            { field: "show_frame_image", value: true },
            { field: "frame_image_style", operator: "not_eq", value: "fixed" },
          ],
          selector: {
            select: {
              mode: "dropdown",
              options: [
                { value: "small", label: "Small" },
                { value: "medium", label: "Medium" },
                { value: "large", label: "Large" },
              ],
            },
          },
        },
      ],
      computeLabel: (field) => FIELDS[field.name]?.[0],
      computeHelper: (field) => FIELDS[field.name]?.[1],
    };
  }

  setConfig(config) {
    if (!config.entity) throw new Error("Set entity to the frame's Local images sensor");
    // YAML reads `size: 13.3` as a number, so compare it as a string.
    if (config.size != null && !Object.hasOwn(SIZES, String(config.size))) {
      throw new Error(`size must be one of ${Object.keys(SIZES).join(", ")} (inches)`);
    }
    const style = config.frame_image_style ?? DEFAULT_STYLE;
    if (!STYLES.includes(style)) {
      throw new Error(`frame_image_style must be one of ${STYLES.join(", ")}`);
    }
    const pictureSize = config.frame_image_size ?? DEFAULT_PICTURE_SIZE;
    if (!Object.hasOwn(PICTURE_SCALES, pictureSize)) {
      throw new Error(
        `frame_image_size must be one of ${Object.keys(PICTURE_SCALES).join(", ")}`,
      );
    }
    const background = config.background ?? "white";
    if (!BACKGROUNDS.includes(background) && !COLOUR.test(background)) {
      throw new Error(
        `background must be ${BACKGROUNDS.join(", ")} or a colour such as "${DEFAULT_COLOUR}"`,
      );
    }
    this._config = {
      fit: "fill",
      ...config,
      background,
      frame_image_style: style,
      frame_image_size: pictureSize,
    };
    this._syncHeight();
    this._fit = this._config.fit;
    this._background = background;
    this._colour = COLOUR.test(background) ? background : DEFAULT_COLOUR;
    this._busy = false;
    clearInterval(this._countdown);
    clearTimeout(this._statusExpiry);
    this._setImage(null);
    if (this._root) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._root) this._render();
    this._updateCount();
    this._updateShape();
    this._updatePicture();
  }

  connectedCallback() {
    this._updatePicture();
  }

  disconnectedCallback() {
    this._resetPicture();
  }

  getCardSize() {
    if (this._image) return 11;
    if (!this._config.show_frame_image) return 2;
    if (this._config.frame_image_style === "fixed") return 6;
    return 2 + Math.ceil(8 * PICTURE_SCALES[this._config.frame_image_size]);
  }

  /** What HA's Layout tab allows, in a section's 12 columns and 56 px rows. */
  getGridOptions() {
    const min_rows = this._config.show_frame_image ? 3 : 2;
    return { columns: 12, rows: "auto", min_columns: 6, min_rows };
  }

  /** HA says where the card is: "grid" in a section, where it can be given a height. */
  set layout(layout) {
    this._layout = layout;
    this._syncHeight();
  }

  /** Fill the height chosen in the Layout tab, if there is one. */
  _syncHeight() {
    const rows = this._config?.grid_options?.rows;
    this.toggleAttribute("fill", this._layout === "grid" && typeof rows === "number");
  }

  /** The frame's size in inches, and whether it's mounted landscape. */
  get _mounted() {
    const frame = this._hass?.states[this._config.entity]?.attributes ?? {};
    const size = String(this._config.size ?? frame.frame_size);
    const orientation = this._config.orientation ?? frame.orientation;
    return {
      size: Object.hasOwn(SIZES, size) ? size : DEFAULT_SIZE,
      landscape: orientation === "landscape",
    };
  }

  /** The frame's resolution as it's mounted, as [width, height]. */
  get _size() {
    const { size, landscape } = this._mounted;
    const [long, short] = SIZES[size];
    return landscape ? [long, short] : [short, long];
  }

  _render() {
    this._resetPicture();
    if (!this._root) this._root = this.attachShadow({ mode: "open" });
    this._root.innerHTML = `
      <style>
        :host { display: block; }
        /* Not on ha-card, which animates changes to its own padding. */
        .body { padding: 16px; box-sizing: border-box; container-type: inline-size; }
        .header { display: flex; align-items: flex-start; gap: 8px; }
        .heading { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: 2px; }
        /* Set into the card's padding, so that the icon lines up with its edge. */
        .add {
          display: flex; align-items: center; justify-content: center; flex: none;
          width: 40px; height: 40px; margin: -8px -8px -8px 0; padding: 0;
          border: 0; border-radius: 50%; background: none; color: var(--primary-color);
        }
        .add:hover { background: color-mix(in srgb, currentColor 12%, transparent); }
        .title { font-size: 1.2em; font-weight: 500; }
        .count { color: var(--secondary-text-color); font-size: 0.9em; }
        .full { margin-top: 12px; color: var(--warning-color, #e6a700); font-size: 0.9em; }
        [hidden] { display: none !important; }
        button { font: inherit; cursor: pointer; }
        button:focus-visible, .preview:focus-visible, .colour:focus-within {
          outline: 2px solid var(--primary-color); outline-offset: 2px;
        }
        .pick {
          margin-top: 12px; width: 100%; min-height: 56px; padding: 12px;
          border: 2px dashed var(--divider-color); border-radius: 12px; box-sizing: border-box;
          background: var(--secondary-background-color); color: var(--secondary-text-color);
        }
        .change, .cancel, .send {
          border: 0; border-radius: 8px; padding: 10px 18px; font-weight: 500;
        }
        .change {
          background: color-mix(in srgb, var(--primary-color) 15%, transparent);
          color: var(--primary-color);
        }
        /* The card's width, or less if that would make it over 60% of the window's height. */
        .preview {
          display: block; margin: 12px auto 0; border-radius: 12px;
          width: min(100%, 60vh * var(--frame-shape)); aspect-ratio: var(--frame-shape);
          box-shadow: 0 0 0 1px var(--divider-color);
          user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;
        }
        .preview.pannable { cursor: grab; }
        .preview.pannable:active { cursor: grabbing; }
        .zoom {
          display: flex; flex-direction: column; gap: 4px; margin-top: 12px;
          font-size: 0.9em; color: var(--secondary-text-color);
        }
        .zoom label { display: flex; align-items: center; gap: 8px; }
        .zoom input { flex: 1; min-width: 0; margin: 0; accent-color: var(--primary-color); }
        .frame, .backdrop, .mat { display: none; }
        .picture img { display: block; width: 100%; height: 100%; object-fit: contain; }
        .loading .picture img { opacity: 0.4; }
        /* Covers the picture unseen, to open the larger view. */
        .enlarge {
          position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; padding: 0;
          border: 0; background: none;
        }
        .picture .enlarge:focus-visible { outline-offset: -3px; }
        /* Clear of the picture's faded edges. */
        [data-style="fixed"] .picture .enlarge:focus-visible { outline-offset: -9cqw; }
        /* Layouts showing the image on display. The card is "plain" without one.
           Those with :where can be overridden by a style's own block. */
        ha-card:not([data-style="plain"]) { overflow: hidden; }
        ha-card:not([data-style="plain"]) .body { padding: 0; }
        ha-card:not([data-style="plain"]) .progress { margin: 0; padding: 10px 16px; }
        ha-card:not([data-style="plain"]) .progress:has(.status:empty) { padding: 0; }
        :where(ha-card:not([data-style="plain"])) .stage {
          display: flex; flex-direction: column; position: relative; isolation: isolate;
        }
        :where(ha-card:not([data-style="plain"])) .header {
          order: 1; align-items: center; padding: 6px 8px 6px 16px;
        }
        :where(ha-card:not([data-style="plain"])) .add { width: 44px; height: 44px; margin: 0; }
        :where(ha-card:not([data-style="plain"])) .frame { display: block; }
        /* Framed: the frame as it hangs, to its real proportions. The wall is the
           theme's card background, so the card doesn't stand out from the others.
           The glow and the light edge are for dark themes, where the frame's border
           would be lost. */
        [data-style="framed"] .stage {
          background: radial-gradient(closest-side, rgb(255 255 255 / 0.1), transparent);
        }
        [data-style="framed"] .header { padding-top: 14px; }
        [data-style="framed"] .add { color: inherit; }
        [data-style="framed"] .frame { padding: 24px 28px 0; }
        [data-style="framed"] .mount {
          position: relative; margin: 0 auto; aspect-ratio: var(--mount-shape);
          width: calc(var(--picture-scale) * min(100%, 60vh * var(--mount-shape)));
          background: #2b2422;
          box-shadow: inset 0 0 0 1px rgb(255 255 255 / 0.14), 0 10px 20px rgb(0 0 0 / 0.35),
            0 2px 6px rgb(0 0 0 / 0.3);
        }
        [data-style="framed"] .mat {
          display: block; position: absolute; inset: var(--border-y) var(--border-x);
          background: #ece6e0; box-shadow: inset 2px 3px 5px rgb(0 0 0 / 0.28);
        }
        [data-style="framed"] .picture {
          position: absolute; inset: 0; margin: auto;
          width: var(--picture-width); height: var(--picture-height);
          box-shadow: 0 0 0 1px rgb(0 0 0 / 0.14);
        }
        /* Full picture and Footer: the picture across the card. If it's to be smaller,
           or that would be too tall, a blurred copy of it fills the sides. */
        :is([data-style="full"], [data-style="footer"]) .frame {
          position: relative; overflow: hidden; width: 100%;
          aspect-ratio: calc(var(--frame-shape) / var(--picture-scale));
          max-height: calc(var(--picture-scale) * 80vh);
          background: var(--secondary-background-color);
        }
        :is([data-style="full"], [data-style="footer"]) .picture { position: absolute; inset: 0; }
        .backdrop {
          position: absolute; left: -10%; top: -10%; width: 120%; height: 120%;
          object-fit: cover; filter: blur(24px) brightness(0.6);
        }
        ha-card:not([data-style="plain"], [data-style="framed"]) .backdrop { display: block; }
        /* Full picture and Fixed shape: the title over the bottom of the picture. The
           shade is at least 60% black behind the text, for white to be read on it. */
        :is([data-style="full"], [data-style="fixed"]) .header {
          position: absolute; inset: auto 0 0; z-index: 1; padding-top: 44px; color: #ffffff;
          background: linear-gradient(transparent, rgb(0 0 0 / 0.6) 44px, rgb(0 0 0 / 0.8));
          --secondary-text-color: #e6e6e6;
        }
        /* Selecting the title's text selects the picture behind it. */
        :is([data-style="full"], [data-style="fixed"]) .header { pointer-events: none; }
        :is([data-style="full"], [data-style="fixed"]) .add { color: inherit; pointer-events: auto; }
        :is([data-style="full"], [data-style="fixed"]) .title {
          display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
        }
        /* Fixed shape: always 4:3 (unless that's taller than the window). An edge of
           the picture fades into a blurred copy of it if there's a gap beside it. */
        [data-style="fixed"] .frame {
          position: relative; overflow: hidden; width: 100%; aspect-ratio: 4 / 3; max-height: 80vh;
          container-type: size; background: var(--secondary-background-color);
        }
        [data-style="fixed"] .backdrop {
          object-fit: fill; filter: blur(max(18px, 5cqw)) brightness(0.95);
        }
        [data-style="fixed"] .picture {
          --width: min(100cqw, 100cqh * var(--frame-shape));
          --fade-x: min(9cqw, 100cqw - var(--width));
          --fade-y: min(9cqw, 100cqh - var(--width) / (var(--frame-shape)));
          position: absolute; inset: 0; margin: auto;
          width: var(--width); aspect-ratio: var(--frame-shape);
          mask-image:
            linear-gradient(to right, transparent, #000 var(--fade-x), #000 calc(100% - var(--fade-x)), transparent),
            linear-gradient(transparent, #000 var(--fade-y), #000 calc(100% - var(--fade-y)), transparent);
          mask-composite: intersect;
        }
        /* Backdrop: the picture in front of a dark, blurred copy filling the card. */
        [data-style="backdrop"] .stage {
          overflow: hidden; background: #262626; color: #ffffff; --secondary-text-color: #e6e6e6;
        }
        [data-style="backdrop"] .backdrop {
          z-index: -1; filter: blur(30px) brightness(0.35);
        }
        [data-style="backdrop"] .header { order: 0; }
        [data-style="backdrop"] .add { color: inherit; }
        [data-style="backdrop"] .frame { padding: 2px 28px 24px; }
        [data-style="backdrop"] .picture {
          position: relative; margin: 0 auto; aspect-ratio: var(--frame-shape); overflow: hidden;
          width: calc(var(--picture-scale) * min(100%, 60vh * var(--frame-shape)));
          border-radius: 6px; box-shadow: 0 8px 24px rgb(0 0 0 / 0.5);
        }
        /* Given a height, the picture takes what the title leaves, whatever its size
           is set to. The plain layout can be taller, as the editor is, and then covers
           what's below the card. */
        :host([fill]) { height: 100%; }
        :host([fill]) ha-card {
          display: grid; grid-template: minmax(0, 1fr) / minmax(0, 1fr); min-height: 100%;
        }
        :host([fill]) ha-card:has(.editor:not([hidden])) {
          z-index: 2; box-shadow: 0 8px 24px rgb(0 0 0 / 0.5);
        }
        :host([fill]) ha-card:not([data-style="plain"]) .body { display: flex; flex-direction: column; }
        :host([fill]) ha-card:not([data-style="plain"]) .stage { flex: 1; }
        :host([fill]) ha-card:not([data-style="plain"]) .frame {
          flex: 1; aspect-ratio: auto; max-height: none; container-type: size;
        }
        :host([fill]) :is([data-style="framed"], [data-style="backdrop"]) .frame {
          display: flex; align-items: center; justify-content: center;
        }
        :host([fill]) [data-style="framed"] .mount {
          width: min(100cqw, 100cqh * var(--mount-shape));
        }
        :host([fill]) [data-style="backdrop"] .picture {
          width: min(100cqw, 100cqh * var(--frame-shape));
        }
        .note { margin-top: 12px; font-size: 0.9em; color: var(--secondary-text-color); }
        .options, .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; align-items: center; }
        .segments { display: flex; border: 1px solid var(--divider-color); border-radius: 8px; overflow: hidden; }
        .segments > * {
          border: 0; padding: 8px 12px; background: none; color: var(--primary-text-color);
          cursor: pointer;
        }
        .segments > .on { background: var(--primary-color); color: var(--text-primary-color); }
        .segments > :focus-visible, .colour:focus-within { outline-offset: -3px; }
        /* The colour input covers its label unseen, so that a tap opens the picker directly. */
        .colour { position: relative; }
        /* Filled with the chosen colour, so it needs the ring to look selected. */
        .segments > .colour.on {
          background: var(--chosen); color: var(--on-chosen);
          box-shadow: inset 0 0 0 2px var(--primary-color); border-radius: 0 7px 7px 0;
        }
        .colour input {
          position: absolute; inset: 0; width: 100%; height: 100%;
          margin: 0; padding: 0; border: 0; opacity: 0; cursor: inherit;
        }
        .actions { justify-content: flex-end; }
        .change { margin-right: auto; }
        .cancel { background: none; color: var(--primary-color); padding: 10px 12px; }
        .send { background: var(--primary-color); color: var(--text-primary-color); }
        .controls { display: flow-root; }
        /* At half a section's width, there's less space around the picture and its
           title, and the editor's buttons share out two to a row. */
        @container (max-width: 260px) {
          :where(ha-card:not([data-style="plain"])) .header { gap: 4px; padding-left: 12px; padding-right: 4px; }
          [data-style="framed"] .frame { padding: 16px 16px 0; }
          [data-style="backdrop"] .frame { padding: 2px 16px 16px; }
          .background { display: grid; grid-template-columns: 1fr 1fr; flex: 1 1 100%; }
          .background > * { padding: 8px 4px; text-align: center; }
          .segments > .colour.on { border-radius: 0 0 7px 0; }
          .actions > * { flex: 1; padding: 10px 4px; }
          .change { flex-basis: 100%; }
        }
        button[disabled], .segments > .disabled { opacity: 0.5; cursor: default; }
        .progress {
          display: flex; justify-content: space-between; gap: 12px; margin-top: 10px;
          font-size: 0.9em; line-height: 1.4; color: var(--secondary-text-color);
        }
        .timer { font-variant-numeric: tabular-nums; }
        .status.error { color: var(--error-color); }
        .status.ok { color: var(--success-color, var(--primary-color)); }
        .progress:has(.status:empty) { margin: 0; }
        /* "Done" is a tick in place of the button's icon, so that the card doesn't
           change height when it goes. The text is left for screen readers. */
        .progress:has(.status.ok) { position: absolute; margin: 0; clip-path: inset(50%); }
        .add.spare { margin-block: -10px; }
        .add.spare:not(.done) { visibility: hidden; }
        ha-card .add.done { color: var(--success-color, var(--primary-color)); }
        ha-card:is([data-style="full"], [data-style="fixed"], [data-style="backdrop"]) .add.done {
          color: color-mix(in srgb, var(--success-color, #43a047) 55%, #ffffff);
        }
        /* The larger view, over the whole window. */
        .viewer {
          position: fixed; inset: 0; box-sizing: border-box; overflow: hidden;
          width: 100%; height: 100%; max-width: none; max-height: none;
          margin: 0; padding: 0; border: 0; outline: none; background: rgb(0 0 0 / 0.9);
          touch-action: none; user-select: none; -webkit-user-select: none;
        }
        .viewer[open] { display: grid; place-items: center; }
        .viewer::backdrop { background: none; }
        .viewer img {
          display: block; aspect-ratio: var(--shape, 1);
          width: min(100vw, 100vh * var(--shape, 1)); width: min(100vw, 100dvh * var(--shape, 1));
          cursor: zoom-in; -webkit-touch-callout: none;
        }
        .viewer.zoomed img { cursor: zoom-out; }
        .close {
          position: absolute; display: flex; align-items: center; justify-content: center;
          top: calc(12px + env(safe-area-inset-top, 0px));
          right: calc(12px + env(safe-area-inset-right, 0px));
          width: 44px; height: 44px; padding: 0; border: 0; border-radius: 50%;
          background: rgb(0 0 0 / 0.6); color: #ffffff;
        }
        .close:hover { background: rgb(60 60 60 / 0.8); }
      </style>
      <ha-card>
        <div class="body">
          <div class="stage">
            <div class="header">
              <div class="heading">
                <div class="title"></div>
                <div class="count"></div>
              </div>
              <button class="add" type="button" title="Choose an image" aria-label="Choose an image">
                <ha-icon icon="mdi:image-plus"></ha-icon>
              </button>
            </div>
            <div class="frame">
              <img class="backdrop" alt="" hidden>
              <div class="mount">
                <div class="mat"></div>
                <div class="picture">
                  <img alt="The image on the frame" hidden>
                  <button class="enlarge" type="button" aria-label="View the image larger" hidden></button>
                </div>
              </div>
            </div>
          </div>
          <div class="note" hidden></div>
          <button class="pick" type="button">Choose an image <small>(PNG or JPEG)</small></button>
          <input class="file" type="file" accept="image/png,image/jpeg" hidden>
          <div class="editor" hidden>
            <canvas class="preview"></canvas>
            <div class="controls">
              <div class="options">
                <div class="segments" role="group" aria-label="How to fit the image">
                  <button type="button" data-fit="fill" title="Crop to fill the frame">Fill</button>
                  <button type="button" data-fit="fit" title="Show the whole image, with borders">Fit</button>
                </div>
                <div class="segments background" role="group" aria-label="Background">
                  <button type="button" data-background="white">White</button>
                  <button type="button" data-background="black">Black</button>
                  <button type="button" data-background="blur" title="A blurred copy of the image">Blur</button>
                  <label class="colour" title="Choose a colour">Colour<input type="color"></label>
                </div>
              </div>
              <div class="zoom">
                <label>Zoom <input type="range" min="1" step="0.01"></label>
                <span class="hint"></span>
              </div>
            </div>
            <div class="full" hidden>The frame is full: this will replace its oldest image</div>
            <div class="actions">
              <button class="change" type="button" title="Choose another image">Change</button>
              <button class="cancel" type="button">Cancel</button>
              <button class="send" type="button">Upload</button>
            </div>
          </div>
          <div class="progress">
            <div class="status" role="status"></div>
            <div class="timer" role="timer" aria-label="Time left"></div>
          </div>
        </div>
      </ha-card>
      <dialog class="viewer" aria-label="The image on the frame">
        <img alt="The image on the frame" draggable="false" hidden>
        <button class="close" type="button" title="Close" aria-label="Close">
          <ha-icon icon="mdi:close"></ha-icon>
        </button>
      </dialog>`;

    const $ = (s) => this._root.querySelector(s);
    // Config values are set as text so that values containing markup are not parsed as HTML.
    $(".title").textContent = this._config.title ?? "Art Frame";
    this._els = {
      card: $("ha-card"),
      body: $(".body"),
      stage: $(".stage"),
      frame: $(".frame"),
      images: [$(".backdrop"), $(".picture img"), $(".viewer img")],
      enlarge: $(".enlarge"),
      viewer: $(".viewer"),
      viewed: $(".viewer img"),
      closeViewer: $(".close"),
      note: $(".note"),
      count: $(".count"),
      full: $(".full"),
      add: $(".add"),
      addIcon: $(".add ha-icon"),
      pick: $(".pick"),
      file: $(".file"),
      editor: $(".editor"),
      preview: $(".preview"),
      controls: $(".controls"),
      zoomRow: $(".zoom"),
      zoom: $(".zoom input"),
      hint: $(".hint"),
      background: $(".background"),
      colour: $(".colour"),
      colourInput: $(".colour input"),
      change: $(".change"),
      cancel: $(".cancel"),
      send: $(".send"),
      status: $(".status"),
      timer: $(".timer"),
      fitButtons: [...this._root.querySelectorAll("[data-fit]")],
      backgroundButtons: [...this._root.querySelectorAll("[data-background]")],
    };
    const els = this._els;
    for (const b of [els.add, els.pick, els.change]) {
      b.addEventListener("click", () => els.file.click());
    }
    els.file.addEventListener("change", () => this._load(els.file.files[0]));
    els.send.addEventListener("click", () => this._send());
    els.cancel.addEventListener("click", () => {
      this._switchView(() => {
        this._clear();
        this._status("");
      });
    });
    for (const b of els.fitButtons) {
      b.addEventListener("click", () => {
        this._ease(els.controls, () => {
          this._fit = b.dataset.fit;
          this._draw();
          this._sync();
          return b.dataset.fit === "fill" ? els.zoomRow : els.background;
        });
      });
    }
    for (const b of els.backgroundButtons) {
      b.addEventListener("click", () => this._setBackground(b.dataset.background));
    }
    // Opening the picker selects the colour it starts from.
    for (const type of ["click", "input"]) {
      els.colourInput.addEventListener(type, () => {
        this._colour = els.colourInput.value;
        this._setBackground(this._colour);
      });
    }
    els.zoom.max = MAX_ZOOM;
    els.zoom.addEventListener("input", () => {
      this._zoom = Number(els.zoom.value);
      this._redraw();
    });
    this._listenForPanning();
    this._listenToViewer();
    this._els.card.style.setProperty(
      "--picture-scale",
      PICTURE_SCALES[this._config.frame_image_size],
    );
    this._shape = null;
    this._sync();
    this._updateCount();
    this._updateShape();
    this._updatePicture();
  }

  /** Show the image on display, if the card is set to, asking only when it changes. */
  _updatePicture() {
    if (!this._els || !this._hass || !this._config.show_frame_image || !this.isConnected) {
      return;
    }
    const st = this._hass.states[this._config.entity];
    const id = st?.attributes.current_image_id;
    let problem = null;
    if (!st) problem = "Entity not found";
    else if (st.state === "unavailable") problem = "The frame is unavailable";
    // What the frame says when the image on display was deleted from it.
    else if (id === 0) problem = "The image on display is no longer stored on the frame";
    else if (!id) problem = "The frame's current image isn't known";
    const wanted = problem ?? id;
    if (wanted === this._wanted) return;
    this._wanted = wanted;
    clearTimeout(this._pictureRetry);
    this._pictureRequest = null;
    if (problem) {
      this._showPicture(null, problem);
      return;
    }
    this._els.note.textContent = "";
    this._loadPicture(id);
  }

  /** Download a picture. Any note about the last try stays up until it's here. */
  async _loadPicture(id) {
    const request = {};
    this._pictureRequest = request; // a reply to an earlier one is ignored
    this._els.frame.classList.add("loading");
    this._syncStyle();
    let url = null;
    let problem = "";
    try {
      const query = new URLSearchParams({ entity_id: this._config.entity, image_id: id });
      const resp = await this._hass.fetchWithAuth(`${PICTURE_URL}?${query}`);
      if (resp.ok) {
        url = URL.createObjectURL(await resp.blob());
      } else {
        const body = await resp.json().catch(() => ({}));
        problem = body.message ?? `HTTP ${resp.status}`;
      }
    } catch (err) {
      problem = err?.message ?? String(err);
    }
    if (request !== this._pictureRequest) {
      if (url) URL.revokeObjectURL(url);
      return;
    }
    this._showPicture(url, url ? "" : `No picture: ${problem}`);
    if (!url) this._pictureRetry = setTimeout(() => this._loadPicture(id), PICTURE_RETRY);
  }

  /** Show a picture, or a note saying why there isn't one. */
  _showPicture(url, text) {
    const { enlarge, frame, images, note } = this._els;
    if (!url) this._closeViewer();
    enlarge.hidden = !url;
    for (const img of images) {
      if (url) img.src = url;
      else img.removeAttribute("src");
      img.hidden = !url;
    }
    if (this._pictureUrl) URL.revokeObjectURL(this._pictureUrl);
    this._pictureUrl = url;
    frame.classList.remove("loading");
    note.textContent = text;
    this._syncStyle();
  }

  /** Use the chosen style while there's a picture, or one on its way. Choosing
   *  an image to send, or saying why there's no picture, takes the plain one. */
  _syncStyle() {
    const { card, note } = this._els;
    const idle = !!this._config.show_frame_image && !this._image;
    const problem = note.textContent !== "";
    card.dataset.style = idle && !problem ? this._config.frame_image_style : "plain";
    note.hidden = !idle || !problem;
  }

  /** Let go of the picture, so that the next update asks for it again. */
  _resetPicture() {
    clearTimeout(this._pictureRetry);
    this._pictureRequest = null;
    this._wanted = undefined;
    if (this._els) this._showPicture(null, "");
  }

  /** Open the larger view of the picture. */
  _openViewer() {
    // Not in the dashboard's editor, whose own dialogs use the back button.
    if (this._viewing || !this._pictureUrl || this.preview) return;
    const { viewer } = this._els;
    this._resetViewer();
    viewer.showModal();
    this._viewing = new AbortController();
    const { signal } = this._viewing;
    // An entry of its own in the history, so that going back closes the view
    // rather than leaving the dashboard. It keeps what HA has on the page's entry.
    // In one of HA's dialogs, going back is left to close that.
    if (!history.state?.dialog) {
      history.pushState({ ...history.state, [VIEWER_STATE]: true }, "");
      window.addEventListener("popstate", () => this._closeViewer(), { signal });
    }
    window.addEventListener("resize", () => this._resetViewer(), { signal });
  }

  /** Close the larger view, however that came about, and drop its history entry. */
  _closeViewer() {
    if (!this._viewing) return;
    this._viewing.abort();
    this._viewing = null;
    this._els.viewer.close();
    if (history.state?.[VIEWER_STATE]) history.back();
  }

  /** Fit the picture to the window again. */
  _resetViewer() {
    this._view = { scale: 1, x: 0, y: 0 };
    this._zoomViewer(1, [0, 0]);
  }

  /** Zoom the larger view, moving what's at one point of the window to another. */
  _zoomViewer(scale, from, to = from, smooth = false) {
    const { viewer, viewed } = this._els;
    const old = this._view;
    const next = Math.min(Math.max(scale, 1), VIEWER_MAX_ZOOM);
    const sides = [
      [window.innerWidth, viewed.offsetWidth, old.x],
      [window.innerHeight, viewed.offsetHeight, old.y],
    ];
    const [x, y] = sides.map(([space, side, offset], i) => {
      const middle = space / 2;
      const moved = to[i] - middle - (next / old.scale) * (from[i] - middle - offset);
      const limit = Math.max(0, (side * next - space) / 2); // stops at the edge
      return Math.min(Math.max(moved, -limit), limit);
    });
    this._view = { scale: next, x, y };
    const ease = smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    viewed.style.transition = ease ? "transform 0.2s ease-out" : "none";
    viewed.style.transform = `translate(${x}px, ${y}px) scale(${next})`;
    viewer.classList.toggle("zoomed", next > 1);
  }

  /** The larger view: a tap or click on the picture zooms in and out, and one
   *  beside it closes the view. It can also be pinched, scrolled and dragged. */
  _listenToViewer() {
    const { closeViewer, enlarge, viewed, viewer } = this._els;
    const pointers = new Map(); // where each finger, or the mouse, is
    let start = null;
    let tapped = true; // false once a press turns into a drag or a pinch

    enlarge.addEventListener("click", () => this._openViewer());
    closeViewer.addEventListener("click", () => this._closeViewer());
    viewer.addEventListener("close", () => {
      if (viewer.open) return; // a late event, and it has been opened again since
      pointers.clear();
      this._closeViewer(); // closed by Escape
    });
    viewed.addEventListener("load", () => {
      viewed.style.setProperty("--shape", viewed.naturalWidth / viewed.naturalHeight);
      this._resetViewer(); // the frame may have changed image
    });

    /** The middle of the fingers, and how far apart they are. */
    const grip = () => {
      const points = [...pointers.values()];
      const middle = [0, 1].map((i) => points.reduce((sum, p) => sum + p[i], 0) / points.length);
      const [a, b] = points;
      return { middle, spread: b ? Math.hypot(a[0] - b[0], a[1] - b[1]) : 0 };
    };
    viewer.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 || closeViewer.contains(ev.target) || pointers.size === 2) return;
      viewer.setPointerCapture(ev.pointerId);
      pointers.set(ev.pointerId, [ev.clientX, ev.clientY]);
      tapped = pointers.size === 1;
      start = [ev.clientX, ev.clientY];
    });
    viewer.addEventListener("pointermove", (ev) => {
      if (!pointers.has(ev.pointerId)) return;
      if (Math.hypot(ev.clientX - start[0], ev.clientY - start[1]) > TAP_SLOP) tapped = false;
      const before = grip();
      pointers.set(ev.pointerId, [ev.clientX, ev.clientY]);
      if (tapped) return;
      const after = grip();
      const ratio = before.spread && after.spread ? after.spread / before.spread : 1;
      this._zoomViewer(this._view.scale * ratio, before.middle, after.middle);
    });
    viewer.addEventListener("lostpointercapture", (ev) => pointers.delete(ev.pointerId));
    viewer.addEventListener("click", (ev) => {
      if (closeViewer.contains(ev.target) || !tapped) return;
      // By position, as the click goes to the element that captured the pointer.
      const { left, right, top, bottom } = viewed.getBoundingClientRect();
      const { clientX: x, clientY: y } = ev;
      if (x < left || x > right || y < top || y > bottom) this._closeViewer();
      else this._zoomViewer(this._view.scale > 1 ? 1 : VIEWER_TAP_ZOOM, [x, y], [x, y], true);
    });
    viewer.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        // Firefox can count in lines. Trackpad pinches come as small steps with Ctrl.
        const pixels = ev.deltaY * (ev.deltaMode === WheelEvent.DOM_DELTA_LINE ? 30 : 1);
        const factor = Math.exp(-pixels * (ev.ctrlKey ? 0.01 : 0.002));
        this._zoomViewer(this._view.scale * factor, [ev.clientX, ev.clientY]);
      },
      { passive: false },
    );
    viewer.addEventListener("keydown", (ev) => {
      const middle = [window.innerWidth / 2, window.innerHeight / 2];
      const arrow = ARROWS[ev.key];
      const step = { "+": 1.25, "=": 1.25, "-": 0.8 }[ev.key];
      if (ev.ctrlKey || ev.metaKey || ev.altKey || !(arrow || step)) return;
      ev.preventDefault();
      if (step) this._zoomViewer(this._view.scale * step, middle);
      // The arrows look around, so the picture goes the other way.
      else this._zoomViewer(this._view.scale, middle, middle.map((m, i) => m - arrow[i] * 60));
    });
  }

  /** Move the image by dragging the preview, or with the arrow keys. */
  _listenForPanning() {
    const { preview } = this._els;
    let last = null;
    preview.addEventListener("pointerdown", (ev) => {
      if (!ev.isPrimary || ev.button !== 0 || this._busy || !this._pannable) return;
      preview.setPointerCapture(ev.pointerId);
      last = ev;
    });
    preview.addEventListener("pointermove", (ev) => {
      if (!last || ev.pointerId !== last.pointerId) return;
      const { width, height } = preview.getBoundingClientRect();
      this._pan((ev.clientX - last.clientX) / width, (ev.clientY - last.clientY) / height);
      last = ev;
    });
    // Comes after the pointer is lifted, and when the browser takes it over to scroll.
    preview.addEventListener("lostpointercapture", () => {
      last = null;
    });
    preview.addEventListener("keydown", (ev) => {
      const arrow = ARROWS[ev.key];
      if (!arrow || this._busy || !this._pannable) return;
      ev.preventDefault();
      this._pan(arrow[0] * KEY_STEP, arrow[1] * KEY_STEP);
    });
  }

  /** Move the image by a fraction of the frame's width and height. */
  _pan(x, y) {
    if (this._busy || !this._image) return;
    const [w, h] = this._size;
    const { dw, dh } = this._place();
    this._centre = [this._centre[0] - (x * w) / dw, this._centre[1] - (y * h) / dh];
    this._place(); // stops at the edge, so that dragging back responds at once
    this._redraw();
  }

  /** Back to the middle of the image, zoomed out. */
  _resetView() {
    this._zoom = 1;
    this._centre = [0.5, 0.5];
  }

  _setBackground(background) {
    this._background = background;
    this._redraw();
    this._sync();
  }

  /** Follow the frame's size and orientation, redrawing any picked image. */
  _updateShape() {
    const shape = this._size.join(" / ");
    // Leave an image that's being sent alone; the next update catches up.
    if (this._busy || shape === this._shape) return;
    this._shape = shape;
    const { size, landscape } = this._mounted;
    const style = { "--frame-shape": shape, ...mountStyle(size, landscape) };
    for (const [name, value] of Object.entries(style)) {
      this._els.card.style.setProperty(name, value);
    }
    this._resetView();
    this._draw();
  }

  _updateCount() {
    if (!this._els || !this._hass) return;
    const st = this._hass.states[this._config.entity];
    const { count: el, full } = this._els;
    // A missing entity is worth saying even if the count isn't wanted.
    el.hidden = !!st && this._config.show_image_count === false;
    const n = st ? Number.parseInt(st.state, 10) : Number.NaN;
    if (Number.isNaN(n)) {
      el.textContent = st ? "Image count unknown" : "Entity not found";
      full.hidden = true;
      return;
    }
    el.textContent = `${n} of ${MAX_IMAGES} images`;
    // Sending makes room first, so leave the warning alone until it's over.
    if (this._busy) return;
    // free_slots follows the frame's own count, which on some frames is one
    // more than the images it holds; show_image goes by that too.
    full.hidden = n < MAX_IMAGES && st.attributes.free_slots !== 0;
  }

  _sync() {
    const els = this._els;
    const picked = !!this._image;
    const showFrame = !!this._config.show_frame_image;
    // Idle, the card only has a button to choose an image: an icon beside the
    // title if it shows the image on display, or else a large one. The preview
    // and its controls take over once an image is picked. With the large one, the
    // icon's place is kept for the tick that says an image was sent.
    this._syncStyle();
    els.add.hidden = picked;
    els.add.classList.toggle("spare", !showFrame);
    els.pick.hidden = picked || showFrame;
    els.editor.hidden = !picked;
    els.zoomRow.hidden = this._fit !== "fill";
    // Cropped to fill, only a transparent image lets the background through.
    els.background.hidden = this._fit === "fill" && !this._transparent;

    const select = (button, on) => {
      button.classList.toggle("on", on);
      button.setAttribute("aria-pressed", on);
    };
    for (const b of els.fitButtons) select(b, b.dataset.fit === this._fit);
    for (const b of els.backgroundButtons) select(b, b.dataset.background === this._background);
    els.colour.classList.toggle("on", !BACKGROUNDS.includes(this._background));
    els.colour.classList.toggle("disabled", this._busy);
    els.colourInput.value = this._colour;
    els.colour.style.setProperty("--chosen", this._colour);
    els.colour.style.setProperty("--on-chosen", textOn(this._colour));

    for (const control of [
      ...els.fitButtons,
      ...els.backgroundButtons,
      els.colourInput,
      els.zoom,
      els.pick,
      els.change,
      els.cancel,
      els.send,
    ]) {
      control.disabled = this._busy;
    }
    this._updateCount();
  }

  /** Keep a newly picked image, or null. A large photo takes tens of megabytes
   *  once decoded, so the last one is released rather than left to the browser. */
  _setImage(image) {
    this._image?.close();
    this._image = image;
  }

  /** Make a change, easing an element from its old height to its new one while
   *  what the change returns, the part that it shows, fades in. */
  _ease(element, change) {
    const height = () => element.getBoundingClientRect().height;
    const from = height(); // part way, if it's still moving
    const shown = change();
    for (const animation of element.getAnimations()) animation.cancel();
    const to = height();
    if (from === to || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    element.animate(
      [from, to].map((px) => ({ height: `${px}px`, overflow: "hidden" })),
      EASING,
    );
    shown.animate([{ opacity: 0 }, { opacity: 1 }], EASING);
  }

  /** Make a change that opens or closes the editor. */
  _switchView(change) {
    const { body, editor, pick, stage } = this._els;
    this._ease(body, () => {
      change();
      return [editor, pick, stage].find((el) => !el.hidden);
    });
  }

  /** Drop the picked image and go back to the button for choosing one. */
  _clear() {
    this._setImage(null);
    this._els.preview.width = 0; // frees its pixels
    this._sync();
  }

  _status(text, kind = "") {
    this._els.status.textContent = text;
    this._els.status.className = `status ${kind}`;
    this._els.timer.textContent = "";
    this._els.add.classList.toggle("done", kind === "ok");
    this._els.addIcon.setAttribute("icon", kind === "ok" ? "mdi:check-circle" : "mdi:image-plus");
    clearInterval(this._countdown);
    clearTimeout(this._statusExpiry);
    if (kind === "ok") this._statusExpiry = setTimeout(() => this._status(""), DONE_FOR);
  }

  /** Say that the image is being sent, counting down to when that gives up. */
  _startCountdown() {
    this._status("Uploading\u2026");
    const end = Date.now() + SEND_TIMEOUT * 1000;
    const tick = () => {
      const left = Math.ceil((end - Date.now()) / 1000);
      if (left > 0) {
        const seconds = String(left % 60).padStart(2, "0");
        this._els.timer.textContent = `${Math.floor(left / 60)}:${seconds}`;
      } else {
        // The integration's limits leave out waiting for another action on
        // the frame to finish, so it may still succeed.
        this._status("Still waiting for the frame\u2026");
      }
    };
    tick();
    this._countdown = setInterval(tick, 1000);
  }

  async _load(file) {
    if (!file) return;
    if (!["image/png", "image/jpeg"].includes(file.type)) {
      this._status("Choose a PNG or JPEG image", "error");
      return;
    }
    try {
      this._setImage(await createImageBitmap(file, { imageOrientation: "from-image" }));
    } catch (err) {
      this._status(`Couldn't read that image: ${err.message ?? err}`, "error");
      return;
    } finally {
      this._els.file.value = "";
    }
    this._transparent = file.type === "image/png" && hasTransparency(this._image);
    this._resetView();
    this._switchView(() => {
      this._status("");
      this._draw();
      this._sync();
    });
  }

  /** Where the image goes on the frame, keeping it covered if it's to be filled. */
  _place() {
    const [w, h] = this._size;
    const img = this._image;
    const fill = this._fit === "fill";
    const scale = fill
      ? Math.max(w / img.width, h / img.height) * this._zoom
      : Math.min(w / img.width, h / img.height);
    const dw = img.width * scale;
    const dh = img.height * scale;
    if (!fill) return { x: (w - dw) / 2, y: (h - dh) / 2, dw, dh };
    const x = Math.min(0, Math.max(w - dw, w / 2 - this._centre[0] * dw));
    const y = Math.min(0, Math.max(h - dh, h / 2 - this._centre[1] * dh));
    this._centre = [(w / 2 - x) / dw, (h / 2 - y) / dh];
    return { x, y, dw, dh };
  }

  /** Redraw while something is being dragged: roughly at first, as a large
   *  photo is slow to resize well, then properly once it stops. */
  _redraw() {
    clearTimeout(this._settle);
    this._settle = setTimeout(() => this._draw(), 150);
    this._frameRequest ??= requestAnimationFrame(() => this._draw("low"));
  }

  /** Draw the image fitted to the frame's size; return the canvas. */
  _draw(quality = "high") {
    cancelAnimationFrame(this._frameRequest);
    this._frameRequest = null;
    if (quality === "high") clearTimeout(this._settle);
    if (!this._image) return null;
    const [w, h] = this._size;
    const canvas = this._els.preview;
    if (canvas.width !== w) canvas.width = w;
    if (canvas.height !== h) canvas.height = h;
    const ctx = canvas.getContext("2d");
    const { x, y, dw, dh } = this._place();
    // Transparent areas stay white with blur, as in the show_image action.
    ctx.fillStyle = this._background === "blur" ? "#ffffff" : this._background;
    ctx.fillRect(0, 0, w, h);
    ctx.imageSmoothingQuality = quality;
    if (this._background === "blur" && this._fit === "fit") {
      ctx.drawImage(this._blurred(w, h), 0, 0, w, h);
      ctx.fillRect(x, y, dw, dh);
    }
    ctx.drawImage(this._image, x, y, dw, dh);
    this._syncView(dw - w > 1, dh - h > 1);
    return canvas;
  }

  /** The image enlarged to cover the frame and blurred, as resize.py does it.
   *
   *  It's worked out at a tenth of the size, which the blur hides, and in
   *  JavaScript because Safari has no canvas filters. */
  _blurred(w, h) {
    const canvas = newCanvas(Math.round(w / 10), Math.round(h / 10));
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    const img = this._image;
    const scale = Math.max(canvas.width / img.width, canvas.height / img.height);
    const dw = img.width * scale;
    const dh = img.height * scale;
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(img, (canvas.width - dw) / 2, (canvas.height - dh) / 2, dw, dh);
    blur(canvas, Math.min(w, h) / 20 / 10);
    return canvas;
  }

  /** Say how the preview can be moved: sideways, up and down, both or neither. */
  _syncView(sideways, upDown) {
    const { preview, zoom, hint } = this._els;
    this._pannable = this._fit === "fill" && (sideways || upDown);
    preview.classList.toggle("pannable", this._pannable);
    // A swipe the image can't follow still scrolls the dashboard.
    let touch = "auto";
    if (this._pannable) touch = sideways && upDown ? "none" : sideways ? "pan-y" : "pan-x";
    preview.style.touchAction = touch;
    preview.tabIndex = this._pannable ? 0 : -1;
    preview.setAttribute("role", "img");
    preview.setAttribute(
      "aria-label",
      this._pannable ? "Preview. Use the arrow keys to move the image" : "Preview",
    );
    zoom.value = this._zoom;
    zoom.setAttribute("aria-valuetext", `${Math.round(this._zoom * 100)}%`);
    hint.textContent = this._pannable ? "Drag the image to move it" : "Zoom in to move the image";
  }

  async _encode(canvas) {
    // PNG keeps flat colours clean for the frame's dithering; fall back to
    // JPEG for photos that would make the upload too large. The lowest
    // qualities are only reached on the largest frames.
    const toBlob = (type, quality) =>
      new Promise((resolve, reject) =>
        canvas.toBlob(
          (blob) => (blob ? resolve(blob) : reject(new Error("Couldn't encode the image"))),
          type,
          quality,
        ),
      );
    let blob = await toBlob("image/png");
    for (const q of JPEG_QUALITIES) {
      if (blob.size <= MAX_FILE_BYTES) break;
      blob = await toBlob("image/jpeg", q);
    }
    if (blob.size > MAX_FILE_BYTES) {
      throw new Error("The image is too large to send, even as a low-quality JPEG");
    }
    return blob;
  }

  /** Upload the image to the integration's endpoint, and wait until it's on the frame. */
  async _upload(blob) {
    const form = new FormData();
    form.append("entity_id", this._config.entity);
    form.append("file", blob, blob.type === "image/png" ? "image.png" : "image.jpg");
    const resp = await this._hass.fetchWithAuth(UPLOAD_URL, { method: "POST", body: form });
    const body = await resp.json().catch(() => ({}));
    if (resp.ok) return;
    if (resp.status === 401) throw new Error("You aren't allowed to control this frame");
    throw new Error(body.message ?? `HTTP ${resp.status}`);
  }

  async _send() {
    if (this._busy || !this._image) return;
    this._busy = true;
    this._sync();
    this._startCountdown();
    try {
      await this._upload(await this._encode(this._draw()));
      this._busy = false;
      this._switchView(() => {
        this._clear();
        this._status("Done", "ok");
      });
    } catch (err) {
      this._status(`Failed: ${err?.message ?? err?.code ?? err}`, "error");
    } finally {
      this._busy = false;
      this._sync();
    }
  }
}

// HA's app installs a replacement custom element registry when it starts
// (@webcomponents/scoped-custom-element-registry). This module can run before
// that (e.g. when served from cache), and anything defined in the original
// registry is then invisible to HA. So wait for HA's root element, which is
// defined in the new registry, before defining the card.
const defineCard = () => {
  if (!window.customElements.get(CARD_TAG)) {
    window.customElements.define(CARD_TAG, SwitchBotArtFrameCard);
  }
};

const whenAppReady = async () => {
  const deadline = Date.now() + 60_000;
  while (!window.customElements.get("home-assistant") && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
};

whenAppReady().then(defineCard);

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD_TAG)) {
  window.customCards.push({
    type: CARD_TAG,
    name: "SwitchBot Art Frame",
    description: "Choose an image and show it on the Art Frame.",
    preview: true,
    // Offers the card when the sensor is chosen in the card picker.
    getEntitySuggestion: (hass, entityId) =>
      isArtFrame(hass, entityId)
        ? { config: { type: `custom:${CARD_TAG}`, ...newConfig(entityId) } }
        : null,
  });
}
