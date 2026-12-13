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
 * The image is fitted to the frame in the browser and uploaded as a file to
 * the integration's show_image endpoint, which does what the show_image action
 * does. Nothing is stored on HA, and the image doesn't go through the event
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
// JPEG qualities to try, best first, when the PNG is too large to send.
const JPEG_QUALITIES = [0.92, 0.85, 0.75, 0.65, 0.5, 0.4, 0.3];
// SwitchBot's upload endpoint rejects large bodies (413). Its limit isn't
// documented; the error comes from Fastify, whose default is 1 MiB. The image
// is sent to it as base64, a third larger, so keep the file under this
// (the integration's MAX_FILE_BYTES).
const MAX_FILE_BYTES = 674_000;
const UPLOAD_URL = "/api/switchbot_art_frame/show_image";
const HINT =
  '<span class="hint">Choose an image <small>(PNG or JPEG)</small></span>';

// The visual editor's fields, as [label, help text].
const FIELDS = {
  entity: ["Art Frame", "The frame's Local images sensor"],
  title: ["Title", "The card's heading. Art Frame if not set"],
  fit: ["Image fit", "Can also be switched on the card. Fill if not set"],
};

// The integration's only entities are the Local images sensors. Going by the
// integration finds them even if they've been renamed.
const isArtFrame = (hass, entityId) => hass.entities[entityId]?.platform === INTEGRATION;

// The config a new card starts with. The default fit is spelled out so that the
// editor shows it as selected.
const newConfig = (entity) => ({ entity, fit: "fill" });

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
                { value: "fit", label: "Fit: whole image, with white borders" },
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
    this._config = { fit: "fill", ...config };
    this._fit = this._config.fit;
    this._busy = false;
    this._image = null;
    if (this._root) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._root) this._render();
    this._updateCount();
    this._updateShape();
  }

  getCardSize() {
    return this._image ? 9 : 2;
  }

  /** The frame's resolution as it's mounted, as [width, height]. */
  get _size() {
    const frame = this._hass?.states[this._config.entity]?.attributes ?? {};
    const size = String(this._config.size ?? frame.frame_size);
    const [long, short] = SIZES[Object.hasOwn(SIZES, size) ? size : DEFAULT_SIZE];
    const orientation = this._config.orientation ?? frame.orientation;
    return orientation === "landscape" ? [long, short] : [short, long];
  }

  _render() {
    if (!this._root) this._root = this.attachShadow({ mode: "open" });
    this._root.innerHTML = `
      <style>
        ha-card { padding: 16px; }
        .header { display: flex; flex-direction: column; gap: 2px; }
        .title { font-size: 1.2em; font-weight: 500; }
        .count { color: var(--secondary-text-color); font-size: 0.9em; }
        .count.full { color: var(--warning-color, #e6a700); }
        .pick {
          margin-top: 12px; width: 100%; min-height: 56px;
          border: 2px dashed var(--divider-color); border-radius: 12px;
          display: flex; align-items: center; justify-content: center;
          background: var(--secondary-background-color); cursor: pointer;
          overflow: hidden; position: relative; box-sizing: border-box;
          color: var(--secondary-text-color); text-align: center; padding: 12px;
          font: inherit;
        }
        .pick.has-image {
          aspect-ratio: var(--frame-shape); max-height: 60vh; border-style: solid; padding: 0;
        }
        .pick canvas { width: 100%; height: 100%; display: block; }
        .pick[disabled] { cursor: progress; }
        .controls { display: none; gap: 8px; margin-top: 12px; align-items: center; }
        .controls.shown { display: flex; }
        .cancel {
          margin-left: auto; border: 0; background: none; padding: 10px 12px;
          color: var(--primary-color); font: inherit; cursor: pointer;
        }
        .fit { display: flex; border: 1px solid var(--divider-color); border-radius: 8px; overflow: hidden; }
        .fit button { border: 0; padding: 8px 12px; background: none; color: var(--primary-text-color); font: inherit; cursor: pointer; }
        .fit button.on { background: var(--primary-color); color: var(--text-primary-color); }
        .send {
          border: 0; border-radius: 8px; padding: 10px 18px;
          background: var(--primary-color); color: var(--text-primary-color);
          font: inherit; font-weight: 500; cursor: pointer;
        }
        .send[disabled], .fit button[disabled], .cancel[disabled] { opacity: 0.5; cursor: default; }
        .status { margin-top: 10px; min-height: 1.4em; font-size: 0.9em; color: var(--secondary-text-color); }
        .status.error { color: var(--error-color); }
        .status.ok { color: var(--success-color, var(--primary-color)); }
        input { display: none; }
      </style>
      <ha-card>
        <div class="header">
          <div class="title"></div>
          <div class="count"></div>
        </div>
        <button class="pick" type="button" aria-label="Choose an image">${HINT}</button>
        <input type="file" accept="image/png,image/jpeg">
        <div class="controls">
          <div class="fit" role="group" aria-label="How to fit the image">
            <button type="button" data-fit="fill" title="Crop to fill the frame">Fill</button>
            <button type="button" data-fit="fit" title="Show the whole image, with white borders">Fit</button>
          </div>
          <button class="cancel" type="button">Cancel</button>
          <button class="send" type="button" disabled>Show on frame</button>
        </div>
        <div class="status" role="status"></div>
      </ha-card>`;

    const $ = (s) => this._root.querySelector(s);
    // Config values are set as text so that values containing markup are not parsed as HTML.
    $(".title").textContent = this._config.title ?? "Art Frame";
    this._els = {
      count: $(".count"),
      pick: $(".pick"),
      input: $("input"),
      controls: $(".controls"),
      cancel: $(".cancel"),
      send: $(".send"),
      status: $(".status"),
      fitButtons: [...this._root.querySelectorAll(".fit button")],
    };
    this._els.pick.addEventListener("click", () => this._els.input.click());
    this._els.input.addEventListener("change", () => this._load(this._els.input.files[0]));
    this._els.send.addEventListener("click", () => this._send());
    this._els.cancel.addEventListener("click", () => {
      this._clear();
      this._status("");
    });
    for (const b of this._els.fitButtons) {
      b.addEventListener("click", () => {
        this._fit = b.dataset.fit;
        this._draw();
        this._sync();
      });
    }
    this._shape = null;
    this._sync();
    this._updateCount();
    this._updateShape();
  }

  /** Follow the frame's size and orientation, redrawing any picked image. */
  _updateShape() {
    const shape = this._size.join(" / ");
    // Leave an image that's being sent alone; the next update catches up.
    if (this._busy || shape === this._shape) return;
    this._shape = shape;
    this._els.pick.style.setProperty("--frame-shape", shape);
    this._draw();
  }

  _updateCount() {
    if (!this._els || !this._hass) return;
    const st = this._hass.states[this._config.entity];
    const el = this._els.count;
    const n = st ? Number.parseInt(st.state, 10) : Number.NaN;
    if (Number.isNaN(n)) {
      el.textContent = st ? "Image count unknown" : "Entity not found";
      el.classList.remove("full");
      return;
    }
    // free_slots follows the frame's own count, which on some frames is one
    // more than the images it holds; show_image goes by that too.
    const full = n >= MAX_IMAGES || st.attributes.free_slots === 0;
    el.textContent = full
      ? `${n} of ${MAX_IMAGES} images \u00b7 sending replaces the oldest`
      : `${n} of ${MAX_IMAGES} images`;
    el.classList.toggle("full", full);
  }

  _sync() {
    const { pick, controls, cancel, send, fitButtons } = this._els;
    for (const b of fitButtons) {
      b.classList.toggle("on", b.dataset.fit === this._fit);
      b.disabled = this._busy;
    }
    pick.disabled = this._busy;
    // Idle, the card is just a "Choose an image" bar; the preview and its
    // controls appear once an image is picked.
    pick.classList.toggle("has-image", !!this._image);
    controls.classList.toggle("shown", !!this._image);
    cancel.disabled = this._busy;
    send.disabled = this._busy || !this._image;
    send.textContent = this._busy ? "Sending\u2026" : "Show on frame";
  }

  /** Drop the picked image and collapse back to the "Choose an image" bar. */
  _clear() {
    this._image = null;
    this._els.pick.innerHTML = HINT;
    this._sync();
  }

  _status(text, kind = "") {
    this._els.status.textContent = text;
    this._els.status.className = `status ${kind}`;
  }

  async _load(file) {
    if (!file) return;
    if (!["image/png", "image/jpeg"].includes(file.type)) {
      this._status("Choose a PNG or JPEG image", "error");
      return;
    }
    try {
      this._image = await createImageBitmap(file, { imageOrientation: "from-image" });
    } catch (err) {
      this._status(`Couldn't read that image: ${err.message ?? err}`, "error");
      return;
    } finally {
      this._els.input.value = "";
    }
    this._status("");
    this._draw();
    this._sync();
  }

  /** Draw the image fitted to the frame's size; return the canvas. */
  _draw() {
    if (!this._image) return null;
    const [w, h] = this._size;
    let canvas = this._els.pick.querySelector("canvas");
    if (!canvas) {
      this._els.pick.replaceChildren();
      canvas = document.createElement("canvas");
      this._els.pick.append(canvas);
    }
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
    const img = this._image;
    const scale =
      this._fit === "fill"
        ? Math.max(w / img.width, h / img.height)
        : Math.min(w / img.width, h / img.height);
    const dw = img.width * scale;
    const dh = img.height * scale;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(img, (w - dw) / 2, (h - dh) / 2, dw, dh);
    return canvas;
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

  /** Upload the image to the integration's endpoint; return show_image's response. */
  async _upload(blob) {
    const form = new FormData();
    form.append("entity_id", this._config.entity);
    form.append("file", blob, blob.type === "image/png" ? "image.png" : "image.jpg");
    const resp = await this._hass.fetchWithAuth(UPLOAD_URL, { method: "POST", body: form });
    const body = await resp.json().catch(() => ({}));
    if (resp.ok) return body;
    if (resp.status === 401) throw new Error("You aren't allowed to control this frame");
    throw new Error(body.message ?? `HTTP ${resp.status}`);
  }

  async _send() {
    if (this._busy || !this._image) return;
    this._busy = true;
    this._sync();
    this._status("Uploading and sending to the frame. This takes about a minute\u2026");
    try {
      const r = await this._upload(await this._encode(this._draw()));
      const replaced = r.deleted_image_id != null ? " (replaced the oldest image)" : "";
      this._status(`Done: it's on the frame${replaced}.`, "ok");
      this._busy = false;
      this._clear();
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
