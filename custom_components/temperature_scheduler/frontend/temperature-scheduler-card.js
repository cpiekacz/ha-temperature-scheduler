// Temperature Scheduler card: weekly preview, block editor and morning shift dialog.
// Plain Web Components and native platform features (dialog, input type=range,
// Pointer Events); no framework and no build step.
import { ICONS } from "./icons.js";
import { languageOf, translator } from "./i18n.js";
import {
  MINUTES_PER_DAY,
  WEEKDAYS,
  addDays,
  blockEnd,
  colorScale,
  cssColor,
  dayLabel,
  deleteBlock,
  formatDuration,
  formatShift,
  formatTemperature,
  formatTime,
  fromEditable,
  longDayLabel,
  moveBoundary,
  normalizeTemperature,
  parseTime,
  sameDay,
  setTemperature,
  splitBlock,
  stepDecimals,
  textColor,
  toEditable,
  validateProgram,
  zonedNow,
} from "./model.js";

const DOMAIN = "temperature_scheduler";
const CARD_TYPE = "temperature-scheduler-card";
const EDITOR_TAG = "temperature-scheduler-editor-dialog";
const SHIFT_TAG = "temperature-scheduler-morning-shift-dialog";
const TIME_TAG = "temperature-scheduler-time";
const DOCS_URL = "https://github.com/cpiekacz/ha-temperature-scheduler";
const LABEL_MIN_WIDTH = 44;
// Theme colors of the ui_color selector (frontend src/common/color/compute-color.ts).
const THEME_COLORS = new Set([
  "primary", "accent", "red", "pink", "purple", "deep-purple", "indigo", "blue", "light-blue", "cyan", "teal",
  "green", "light-green", "lime", "yellow", "amber", "orange", "deep-orange", "brown", "light-grey", "grey",
  "dark-grey", "blue-grey", "black", "white",
]);

const escapeHtml = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);

const icon = (name, size = 24) =>
  `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" focusable="false"><path d="${ICONS[name]}"/></svg>`;

/** Clock formatter honouring the user's 12/24 h setting in Home Assistant. */
function clockFormatter(hass) {
  const language = languageOf(hass);
  const setting = hass?.locale?.time_format;
  const options = { hour: "2-digit", minute: "2-digit", timeZone: "UTC" };
  if (setting === "12") options.hour12 = true;
  if (setting === "24") options.hourCycle = "h23";
  const format = new Intl.DateTimeFormat(language, options);
  const twelve = format.resolvedOptions().hour12;
  return (minutes) =>
    minutes >= MINUTES_PER_DAY && !twelve ? "24:00" : format.format(Date.UTC(2000, 0, 1, 0, minutes % MINUTES_PER_DAY));
}

function timeZoneOf(hass) {
  return hass?.config?.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
}

function dayRange(data) {
  const target = data?.target ?? {};
  if (target.min != null && target.max != null) {
    return { min: target.min, max: target.max, step: target.step || 0.5, unit: target.unit || "°C" };
  }
  const values = Object.values(data?.program ?? {}).flatMap((day) => day.map((block) => Number(block.temperature)));
  const low = Math.floor(Math.min(...values, 15) - 5);
  const high = Math.ceil(Math.max(...values, 25) + 5);
  return { min: low, max: high, step: 0.5, unit: target.unit || "°C" };
}

const SHARED_STYLE = `
  :host {
    --ts-primary: var(--primary-color, #03a9f4);
    --ts-text: var(--primary-text-color, #212121);
    --ts-text-2: var(--secondary-text-color, #616161);
    --ts-bar: var(--secondary-background-color, #ececec);
    --ts-divider: var(--divider-color, #e0e0e0);
    --ts-now: var(--error-color, #db4437);
    --ts-accent: var(--orange-color, #e65100);
    --ts-surface: var(--card-background-color, var(--ha-card-background, #fff));
    --ts-selected: color-mix(in srgb, var(--ts-primary) 12%, transparent);
  }
  button { font: inherit; color: inherit; }
  .icon-button {
    border: 0; background: transparent; width: 36px; height: 36px; border-radius: 50%;
    display: inline-grid; place-items: center; padding: 0; cursor: pointer; color: var(--ts-text);
    fill: currentColor;
  }
  .icon-button:hover:not(:disabled) { background: color-mix(in srgb, currentColor 10%, transparent); }
  .icon-button:disabled { opacity: .35; cursor: default; }
  .seg {
    position: absolute; top: 0; bottom: 0; border-radius: 6px; display: flex; align-items: center;
    justify-content: center; font-size: 12px; font-weight: 500; white-space: nowrap; overflow: hidden;
  }
  svg { fill: currentColor; flex: none; }
`;

/* ------------------------------------------------------------------ card -- */

class TemperatureSchedulerCard extends HTMLElement {
  static getConfigForm() {
    const t = translator(document.documentElement.lang || navigator.language);
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { filter: { integration: DOMAIN, domain: "switch" } } },
        },
        // Same layout as the editor of the core Tile card: an expandable "Content" section
        // with the name on its own row, then icon + color and two toggles in a grid.
        {
          name: "content",
          type: "expandable",
          flatten: true,
          expanded: true,
          iconPath: ICONS.textShort,
          schema: [
            { name: "name", selector: { entity_name: {} }, context: { entity: "entity" } },
            {
              name: "",
              type: "grid",
              schema: [
                { name: "icon", selector: { icon: {} }, context: { icon_entity: "entity" } },
                { name: "color", selector: { ui_color: { default_color: "state", include_state: true } } },
                // "Hide" toggles default to off, so the form shows the real state of a card
                // whose YAML does not mention them (ha-form has no defaults for booleans).
                { name: "hide_legend", selector: { boolean: {} } },
                { name: "hide_state", selector: { boolean: {} } },
              ],
            },
          ],
        },
        {
          name: "blocks",
          type: "expandable",
          flatten: true,
          iconPath: ICONS.paletteSwatch,
          schema: [
            {
              name: "colors",
              selector: {
                object: {
                  multiple: true,
                  label_field: "temperature",
                  fields: {
                    temperature: {
                      label: t("form_color_temperature"),
                      required: true,
                      selector: { number: { mode: "box", step: 0.5 } },
                    },
                    color: { label: t("form_color"), required: true, selector: { color_rgb: {} } },
                  },
                },
              },
            },
            {
              name: "snap_minutes",
              selector: {
                select: {
                  mode: "dropdown",
                  options: [5, 10, 15, 30, 60].map((value) => ({ value: String(value), label: `${value} min` })),
                },
              },
            },
          ],
        },
      ],
      computeLabel: (schema) =>
        ({
          entity: t("form_entity"),
          content: t("form_content"),
          blocks: t("form_blocks"),
          name: t("form_name"),
          icon: t("form_icon"),
          color: t("form_icon_color"),
          hide_legend: t("form_hide_legend"),
          hide_state: t("form_hide_state"),
          colors: t("form_colors"),
          snap_minutes: t("form_snap"),
        })[schema.name],
      computeHelper: (schema) =>
        ({
          color: t("form_icon_color_helper"),
          blocks: t("form_colors_helper"),
          snap_minutes: t("form_snap_helper"),
        })[schema.name],
    };
  }

  static getStubConfig(hass) {
    const entity = Object.values(hass?.entities ?? {}).find(
      (entry) => entry.platform === DOMAIN && entry.entity_id.startsWith("switch."),
    );
    return { entity: entity?.entity_id ?? "" };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = undefined;
    this._error = undefined;
    this._barWidth = 0;
    this._shadowReady = false;
  }

  setConfig(config) {
    if (!config || typeof config !== "object") throw new Error("Invalid configuration");
    if (config.entity != null && typeof config.entity !== "string") throw new Error("entity must be a string");
    if (config.colors != null && !Array.isArray(config.colors)) throw new Error("colors must be a list");
    const changed = config.entity !== this._config?.entity;
    this._config = { snap_minutes: 15, ...config };
    if (changed) {
      this._unsubscribe();
      this._data = undefined;
      this._error = undefined;
      if (this.isConnected) this._subscribe();
    }
    this._render();
  }

  set hass(hass) {
    const previous = this._hass;
    this._hass = hass;
    if (!previous && this.isConnected) this._subscribe();
    const entity = this._config?.entity;
    if (!previous || previous.states[entity] !== hass.states[entity] || previous.locale !== hass.locale) {
      this._render();
    }
    this._editor?.setHass(hass);
    this._shift?.setHass(hass);
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    this._subscribe();
    this._timer = setInterval(() => this._render(), 30000);
    this._resizeObserver ??= new ResizeObserver((entries) => {
      const width = Math.round(entries[0]?.contentRect.width ?? 0);
      if (Math.abs(width - this._barWidth) > 4) {
        this._barWidth = width;
        this._render();
      }
    });
  }

  disconnectedCallback() {
    this._unsubscribe();
    clearInterval(this._timer);
    this._resizeObserver?.disconnect();
  }

  getCardSize() {
    return 6;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  async _subscribe() {
    const entity = this._config?.entity;
    if (!this._hass || !entity || this._unsub || this._subscribing) return;
    this._subscribing = true;
    try {
      this._unsub = await this._hass.connection.subscribeMessage(
        (data) => {
          this._data = data;
          this._error = undefined;
          this._render();
          this._editor?.setData(data);
          this._shift?.setData(data);
        },
        { type: `${DOMAIN}/subscribe`, entity_id: entity },
      );
    } catch (err) {
      this._error = err?.code === "not_found" ? "not_a_schedule" : err?.message || String(err);
      this._render();
    } finally {
      this._subscribing = false;
    }
  }

  _unsubscribe() {
    const unsub = this._unsub;
    this._unsub = undefined;
    if (typeof unsub === "function") {
      Promise.resolve(unsub()).catch(() => {});
    }
  }

  _setupShadow() {
    if (this._shadowReady) return;
    this._shadowReady = true;
    this.shadowRoot.innerHTML = `
      <style>${SHARED_STYLE}${CARD_STYLE}</style>
      <ha-card><div class="root"></div></ha-card>`;
    this._root = this.shadowRoot.querySelector(".root");
    this.shadowRoot.addEventListener("click", (event) => this._onClick(event));
    this.shadowRoot.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && event.target.classList?.contains("card")) {
        event.preventDefault();
        this._openEditor();
      }
    });
  }

  _onClick(event) {
    const action = event.target.closest("[data-action]")?.dataset.action;
    if (action === "shift") {
      event.stopPropagation();
      this._openShift();
      return;
    }
    if (event.target.closest(".card")) this._openEditor();
  }

  _render() {
    if (!this._config) return;
    this._setupShadow();
    const t = translator(languageOf(this._hass));
    if (!this._config.entity) {
      this._root.innerHTML = `<div class="message">${escapeHtml(t("entity_required"))}</div>`;
      return;
    }
    if (this._error) {
      const text = this._error === "not_a_schedule" ? t("not_a_schedule", { entity: this._config.entity }) : this._error;
      this._root.innerHTML = `<div class="message warning">${icon("alert", 20)}${escapeHtml(text)}</div>`;
      return;
    }
    if (!this._data || !this._hass) {
      this._root.innerHTML = `<div class="message">${escapeHtml(t("loading"))}</div>`;
      return;
    }
    if (!this._data.available) {
      this._root.innerHTML = `<div class="message warning">${icon("alert", 20)}${escapeHtml(t("integration_unavailable"))}</div>`;
      return;
    }
    this._root.innerHTML = this._cardHtml(t);
    this._attachIcon();
    const bar = this._root.querySelector(".bar");
    if (bar && this._resizeObserver) {
      this._resizeObserver.disconnect();
      this._resizeObserver.observe(bar);
    }
  }

  _cardHtml(t) {
    const data = this._data;
    const hass = this._hass;
    const language = languageOf(hass);
    const timeZone = timeZoneOf(hass);
    const clock = clockFormatter(hass);
    const range = dayRange(data);
    const decimals = stepDecimals(range.step);
    const unit = range.unit;
    const fmt = (value) => formatTemperature(value, unit, language, decimals);
    const now = zonedNow(new Date(), timeZone);
    const upcoming = data.upcoming ?? [];
    const temperatures = upcoming.flatMap((day) => day.blocks.map((block) => block.temperature));
    const scale = colorScale(this._config.colors, temperatures);
    const stateObj = hass.states[this._config.entity];
    const name = stateObj && hass.formatEntityName ? hass.formatEntityName(stateObj, this._config.name) : this._config.name || data.name;

    const rows = WEEKDAYS.map((weekday) => {
      const day = upcoming.find((entry) => entry.weekday === weekday);
      if (!day) return "";
      const isToday = day.date === now.date;
      const label = dayLabel(day.date, language);
      const shift = day.shift ? formatShift(day.shift, t("units")) : "";
      const mark = shift
        ? `<span class="shift-mark" title="${escapeHtml(`${t("legend_shift")}: ${shift}`)}">${escapeHtml(shift)}</span>`
        : "";
      const nowLine = isToday
        ? `<div class="now" style="left: calc(${(now.minutes / MINUTES_PER_DAY) * 100}% - 1px)"></div>`
        : "";
      return `
        <div class="day"><span class="label${isToday ? " today" : ""}">${escapeHtml(label)}</span>${mark}</div>
        <div class="bar">${this._segments(day.blocks, scale, fmt)}${nowLine}</div>`;
    }).join("");

    const axis = [0, 360, 720, 1080, MINUTES_PER_DAY]
      .map((minute, index) => `<span style="left:${index * 25}%">${escapeHtml(clock(minute))}</span>`)
      .join("");

    const legendTemperatures = [...new Set(temperatures)].sort((first, second) => first - second);
    // show_legend: false is the older spelling of hide_legend: true.
    const legend = !this._config.hide_legend && this._config.show_legend !== false
      ? `<div class="legend">
          ${legendTemperatures
            .map((value) => `<span class="item"><i style="background:${cssColor(scale(value))}"></i>${escapeHtml(fmt(value))}</span>`)
            .join("")}
          <span class="item"><b class="now-swatch"></b>${escapeHtml(t("legend_now", { time: clock(now.minutes) }))}</span>
          ${upcoming.some((day) => day.shift) ? `<span class="item shift">${icon("weatherSunsetUp", 14)}${escapeHtml(t("legend_shift"))}</span>` : ""}
        </div>`
      : "";

    // The nearest morning shift (of any schedule) opens the morning shift dialog.
    const [shiftDate, shiftMinutes] =
      Object.entries(data.morning_shift?.shifts ?? {})
        .filter(([date, minutes]) => date >= now.date && minutes)
        .sort(([first], [second]) => first.localeCompare(second))[0] ?? [];
    const shiftTitle = escapeHtml(t("morning_shift"));
    const shiftChip = shiftDate
      ? `<button class="chip shift active" data-action="shift" title="${shiftTitle}">${icon("weatherSunsetUp", 16)}${escapeHtml(
          `${dayLabel(shiftDate, language, shiftDate >= addDays(now.date, 7))} ${formatShift(shiftMinutes, t("units"))}`,
        )}</button>`
      : `<button class="chip shift" data-action="shift" title="${shiftTitle}" aria-label="${shiftTitle}">${icon("weatherSunsetUp", 16)}</button>`;

    const current = data.current;
    const tempChip = this._config.hide_state
      ? ""
      : !data.enabled
      ? `<span class="chip off">${escapeHtml(t("off"))}</span>`
      : current
        ? (() => {
            const color = scale(current.temperature);
            return `<span class="chip" style="background:${cssColor(color)};color:${textColor(color)}">${escapeHtml(fmt(current.temperature))}</span>`;
          })()
        : "";
    const iconColor = this._iconColor(scale);

    return `
      <div class="card" role="button" tabindex="0" aria-label="${escapeHtml(t("edit"))}">
        <div class="head">
          <div class="icon"${iconColor ? ` style="--ts-icon-color:${iconColor}"` : ""}></div>
          <div class="titles">
            <div class="title">${escapeHtml(name)}</div>
            <div class="sub">${this._status(t, fmt, clock, timeZone, language, now)
              .map((part) => `<span class="part">${escapeHtml(part)}</span>`)
              .join(" · ")}</div>
          </div>
          <div class="chips">${shiftChip}${tempChip}</div>
        </div>
        <div class="grid">
          <div></div><div class="axis">${axis}</div>
          ${rows}
        </div>
        ${legend}
      </div>`;
  }

  _segments(blocks, scale, fmt) {
    const width = this._barWidth || 400;
    return blocks
      .map((block, index) => {
        const start = parseTime(block.start);
        const end = index + 1 < blocks.length ? parseTime(blocks[index + 1].start) : MINUTES_PER_DAY;
        const color = scale(block.temperature);
        const label = fmt(block.temperature);
        const show = ((end - start) / MINUTES_PER_DAY) * width >= LABEL_MIN_WIDTH;
        return `<div class="seg" title="${escapeHtml(`${block.start}–${index + 1 < blocks.length ? blocks[index + 1].start : "24:00"} · ${label}`)}"
          style="left: calc(${(start / MINUTES_PER_DAY) * 100}% + 1px); width: calc(${((end - start) / MINUTES_PER_DAY) * 100}% - 2px);
          background:${cssColor(color)}; color:${textColor(color)}">${show ? escapeHtml(label) : ""}</div>`;
      })
      .join("");
  }

  _status(t, fmt, clock, timeZone, language, now) {
    const data = this._data;
    const parts = [];
    if (!data.target?.available) {
      parts.push(`⚠ ${t("target_unavailable")}`);
    }
    if (!data.enabled) {
      parts.push(t("disabled"));
      if (data.current) parts.push(t("program_value", { value: fmt(data.current.temperature) }));
    } else if (data.current) {
      parts.push(`${t("now")} ${fmt(data.current.temperature)}`);
      if (data.next) {
        const at = zonedNow(new Date(data.next.at), timeZone);
        const when = at.date === now.date ? clock(at.minutes) : `${dayLabel(at.date, language, false)} ${clock(at.minutes)}`;
        parts.push(`${fmt(data.next.temperature)} ${t("from")} ${when}`);
        parts.push(`${t("in")} ${formatDuration(new Date(data.next.at) - Date.now(), t("units"))}`);
      }
    }
    if (data.last_error) parts.push(`⚠ ${t("write_failed")}`);
    return parts;
  }

  /**
   * CSS color of the icon. "state" (the default) uses the color of the current block and
   * leaves the icon uncolored while the schedule is off, like inactive tiles; a theme color
   * name maps to its variable (as the core cards do) and anything else is used as given.
   */
  _iconColor(scale) {
    const data = this._data;
    const color = this._config.color ?? "state";
    if (color === "none") return "";
    if (color === "state") return data.enabled && data.current ? cssColor(scale(data.current.temperature)) : "";
    return THEME_COLORS.has(color) ? `var(--${color}-color)` : String(color).replace(/[;{}<>"]/g, "");
  }

  _attachIcon() {
    const holder = this._root.querySelector(".icon");
    if (!holder) return;
    const stateObj = this._hass.states[this._config.entity];
    if (customElements.get("ha-state-icon") && stateObj) {
      const element = document.createElement("ha-state-icon");
      element.hass = this._hass;
      element.stateObj = stateObj;
      if (this._config.icon) element.icon = this._config.icon;
      holder.append(element);
    } else if (this._config.icon && customElements.get("ha-icon")) {
      const element = document.createElement("ha-icon");
      element.icon = this._config.icon;
      holder.append(element);
    } else {
      holder.innerHTML = icon("calendarClock");
    }
  }

  _openEditor() {
    if (!this._data?.available || !this._hass) return;
    this._editor ??= document.createElement(EDITOR_TAG);
    if (!this._editor.isConnected) this.shadowRoot.append(this._editor);
    this._editor.open({ hass: this._hass, data: this._data, config: this._config, entityId: this._config.entity });
  }

  _openShift() {
    if (!this._data?.available || !this._hass) return;
    this._shift ??= document.createElement(SHIFT_TAG);
    if (!this._shift.isConnected) this.shadowRoot.append(this._shift);
    this._shift.open({ hass: this._hass, data: this._data });
  }
}

const CARD_STYLE = `
  ha-card { display: block; overflow: hidden; }
  .root { padding: 16px; color: var(--ts-text); container-type: inline-size; }
  .card { outline: none; cursor: pointer; border-radius: 8px; }
  .card:focus-visible { box-shadow: 0 0 0 2px var(--ts-primary); }
  .message { display: flex; gap: 8px; align-items: center; color: var(--ts-text-2); font-size: 14px; }
  .message.warning { color: var(--warning-color, #ffa600); }
  .head { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; }
  .icon {
    width: 40px; height: 40px; border-radius: 50%; display: grid; place-items: center; flex: none;
    background: color-mix(in srgb, var(--ts-icon-color, var(--ts-text)) var(--ts-icon-tint, 6%), transparent);
    color: var(--ts-icon-color, var(--ts-text)); --mdc-icon-size: 24px;
  }
  .icon[style] { --ts-icon-tint: 20%; }
  .titles { flex: 1; min-width: 0; }
  .title { font-size: 16px; font-weight: 500; line-height: 22px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sub { font-size: 14px; color: var(--ts-text-2); line-height: 20px; }
  /* Each part of the status wraps as a whole ("za 4 h 15 min" never splits). */
  .sub .part { white-space: nowrap; }
  .chip {
    display: inline-flex; align-items: center; gap: 4px; height: 28px; padding: 0 10px; flex: none;
    border-radius: 14px; font-size: 13px; font-weight: 500; border: 1px solid transparent; white-space: nowrap;
  }
  .chip.off { background: var(--ts-bar); color: var(--ts-text-2); }
  .chip.shift { background: transparent; border-color: var(--ts-divider); color: var(--ts-text-2); cursor: pointer; padding: 0 7px; }
  .chip.shift.active { border-color: color-mix(in srgb, var(--ts-accent) 45%, transparent); color: var(--ts-accent); padding: 0 10px; }
  .grid { display: grid; grid-template-columns: max-content 1fr; column-gap: 8px; row-gap: 6px; align-items: center; }
  .axis { position: relative; height: 16px; font-size: 12px; color: var(--ts-text-2); }
  .axis span { position: absolute; top: 0; transform: translateX(-50%); white-space: nowrap; }
  .axis span:first-child { transform: none; }
  .axis span:last-child { transform: translateX(-100%); }
  .day { display: flex; align-items: center; gap: 2px; font-size: 14px; color: var(--ts-text); min-height: 28px; }
  .label { padding: 2px 8px; border-radius: 12px; white-space: nowrap; }
  .label.today { color: var(--ts-primary); font-weight: 500; background: var(--ts-selected); }
  .shift-mark {
    font-size: 11px; font-weight: 500; padding: 1px 6px; border-radius: 8px; margin-left: 4px; white-space: nowrap;
    background: color-mix(in srgb, var(--ts-accent) 14%, transparent); color: var(--ts-accent);
  }
  .bar { position: relative; height: 26px; border-radius: 6px; }
  .now { position: absolute; top: -3px; bottom: -3px; width: 2px; border-radius: 1px; background: var(--ts-now); }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 14px; margin-top: 12px; font-size: 13px; color: var(--ts-text-2); align-items: center; }
  .legend .item { display: inline-flex; align-items: center; gap: 6px; }
  .legend i { width: 12px; height: 12px; border-radius: 3px; display: inline-block; }
  .legend .now-swatch { width: 2px; height: 14px; background: var(--ts-now); display: inline-block; }
  .legend .shift { color: var(--ts-accent); }
  .chips { display: flex; gap: 8px; align-items: center; flex: none; }
  /* The chips stay on the right; the status line wraps instead. Only very narrow cards
     (for example a single grid column on a phone) move them under the title. */
  @container (max-width: 340px) {
    .head { flex-wrap: wrap; }
    .titles { flex: 1 1 calc(100% - 52px); }
    .chips { width: 100%; padding-left: 52px; }
  }
`;

/* ------------------------------------------------------------ time field -- */

/**
 * 24-hour "HH : MM" field. A native time input follows the browser locale and can show
 * AM/PM even when Home Assistant itself is set to Polish.
 */
class TimeField extends HTMLElement {
  constructor() {
    super();
    const part = '<input inputmode="numeric" maxlength="2" autocomplete="off" spellcheck="false">';
    this.attachShadow({ mode: "open", delegatesFocus: true }).innerHTML =
      `<style>${TIME_STYLE}</style>${part}<span aria-hidden="true">:</span>${part}`;
    this._minute = 0;
    this._inputs = [...this.shadowRoot.querySelectorAll("input")];
    this._inputs.forEach((input, index) => {
      input.addEventListener("focus", () => input.select());
      input.addEventListener("change", () => this._commit());
      input.addEventListener("keydown", (event) => this._onKey(event, index));
      input.addEventListener("input", () => {
        if (index === 0 && input.value.length === 2) this._inputs[1].focus();
      });
    });
    this._render();
  }

  get value() {
    return formatTime(this._minute);
  }

  set value(value) {
    const minute = parseTime(value);
    if (!Number.isNaN(minute)) this._minute = minute % MINUTES_PER_DAY;
    this._render();
  }

  get disabled() {
    return this.hasAttribute("disabled");
  }

  set disabled(value) {
    this.toggleAttribute("disabled", Boolean(value));
    for (const input of this._inputs) input.disabled = Boolean(value);
  }

  /** Accessible names of the hour and minute parts. */
  setLabels(hours, minutes) {
    this._inputs[0].setAttribute("aria-label", hours);
    this._inputs[1].setAttribute("aria-label", minutes);
  }

  _typed() {
    const [hours, minutes] = this._inputs.map((input) => input.value.trim());
    if (!/^\d{1,2}$/.test(hours) || !/^\d{1,2}$/.test(minutes)) return NaN;
    if (Number(hours) > 23 || Number(minutes) > 59) return NaN;
    return Number(hours) * 60 + Number(minutes);
  }

  _render() {
    this._inputs[0].value = String(Math.floor(this._minute / 60)).padStart(2, "0");
    this._inputs[1].value = String(this._minute % 60).padStart(2, "0");
  }

  _set(minute) {
    const changed = minute !== this._minute;
    this._minute = minute;
    this._render();
    if (changed) this.dispatchEvent(new Event("change", { bubbles: true }));
  }

  _commit() {
    const minute = this._typed();
    if (Number.isNaN(minute)) this._render();
    else this._set(minute);
  }

  _onKey(event, index) {
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      const step = index === 0 ? 60 : Math.max(1, Number(this.getAttribute("step")) || 1);
      const typed = this._typed();
      const next = (Number.isNaN(typed) ? this._minute : typed) + (event.key === "ArrowUp" ? step : -step);
      this._set(((next % MINUTES_PER_DAY) + MINUTES_PER_DAY) % MINUTES_PER_DAY);
      this._inputs[index].select();
    } else if (event.key === "Enter") {
      this._commit();
    } else if (event.key === ":" && index === 0) {
      event.preventDefault();
      this._inputs[1].focus();
    }
  }
}

const TIME_STYLE = `
  :host {
    display: inline-flex; align-items: center; justify-content: center; gap: 2px; padding: 8px 12px; font-size: 16px;
    border-radius: 4px 4px 0 0; background: var(--ts-bar, #ececec); color: var(--ts-text, #212121);
    box-shadow: inset 0 -1px var(--ts-text-2, #616161); font-variant-numeric: tabular-nums;
  }
  :host(:focus-within) { box-shadow: inset 0 -2px var(--ts-primary, #03a9f4); }
  :host([disabled]) { opacity: .5; }
  input { width: 2ch; padding: 0; border: 0; background: transparent; color: inherit; font: inherit; text-align: center; outline: none; }
`;

/* ---------------------------------------------------------- editor dialog -- */

class EditorDialog extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._drag = null;
  }

  setHass(hass) {
    this._hass = hass;
  }

  setData(data) {
    this._data = data;
    if (this._dialog?.open) this._renderHeader();
  }

  open({ hass, data, config, entityId }) {
    this._hass = hass;
    this._data = data;
    this._config = config;
    this._entityId = entityId;
    this._t = translator(languageOf(hass));
    this._program = toEditable(data.program);
    this._original = toEditable(data.program);
    this._day = data.upcoming?.[0]?.weekday ?? "mon";
    this._index = 0;
    this._clipboard = null;
    this._confirm = false;
    this._error = "";
    this._saving = false;
    this._snap = Number(config.snap_minutes) || 15;
    this._build();
    for (const field of this.shadowRoot.querySelectorAll(TIME_TAG)) field.setAttribute("step", String(this._snap));
    this._renderAll();
    this._dialog.showModal();
  }

  get _range() {
    return dayRange(this._data);
  }

  get _blocks() {
    return this._program[this._day];
  }

  _dayName(weekday) {
    const date = this._data.upcoming?.find((day) => day.weekday === weekday)?.date;
    return date ? dayLabel(date, languageOf(this._hass), false) : weekday;
  }

  _build() {
    if (this._dialog) return;
    const t = this._t;
    this.shadowRoot.innerHTML = `
      <style>${SHARED_STYLE}${EDITOR_STYLE}</style>
      <dialog aria-labelledby="title">
        <div class="dialog" tabindex="-1" autofocus>
          <header>
            <div class="titles"><h2 id="title"></h2><div class="sub"></div></div>
            <label class="toggle"><span>${escapeHtml(t("active"))}</span><input type="checkbox" role="switch" class="enabled"></label>
            <button class="icon-button" data-action="close" aria-label="${escapeHtml(t("close"))}">${icon("close")}</button>
          </header>
          <div class="section">${escapeHtml(t("weekly_program"))} <span class="copied"></span></div>
          <div class="days"></div>
          <div class="toolbar">
            <div class="where"></div>
            <button class="icon-button" data-action="prev" title="${escapeHtml(t("previous_block"))}">${icon("left")}</button>
            <button class="icon-button" data-action="next" title="${escapeHtml(t("next_block"))}">${icon("right")}</button>
            <button class="icon-button" data-action="split" title="${escapeHtml(t("add_block"))}">${icon("split")}</button>
            <button class="icon-button" data-action="delete" title="${escapeHtml(t("delete_block"))}">${icon("delete")}</button>
          </div>
          <div class="big"></div>
          <div class="axis"></div>
          <div class="times">
            <div class="field"><span id="start-label">${escapeHtml(t("start_time"))}</span>${icon("clock", 20)}<${TIME_TAG} class="start" role="group" aria-labelledby="start-label"></${TIME_TAG}></div>
            <div class="field"><span id="end-label">${escapeHtml(t("end_time"))}</span>${icon("clock", 20)}<${TIME_TAG} class="end" role="group" aria-labelledby="end-label"></${TIME_TAG}></div>
          </div>
          <div class="temperature">
            <span>${escapeHtml(t("temperature"))}</span>
            <button class="icon-button" data-action="decrease" title="${escapeHtml(t("decrease"))}">${icon("minus")}</button>
            <input type="range" class="range">
            <button class="icon-button" data-action="increase" title="${escapeHtml(t("increase"))}">${icon("plus")}</button>
            <output class="value"></output>
          </div>
          <div class="error" role="alert"></div>
          <footer>
            <div class="status"></div>
            <div class="confirm" hidden>
              <span>${escapeHtml(t("discard_question"))}</span>
              <button class="text" data-action="keep">${escapeHtml(t("keep_editing"))}</button>
              <button class="text danger" data-action="discard">${escapeHtml(t("discard"))}</button>
            </div>
            <div class="buttons">
              <button class="text" data-action="cancel">${escapeHtml(t("cancel"))}</button>
              <button class="filled" data-action="save">${escapeHtml(t("save"))}</button>
            </div>
          </footer>
        </div>
      </dialog>`;
    const root = this.shadowRoot;
    customElements.upgrade(root);
    for (const field of root.querySelectorAll(TIME_TAG)) field.setLabels(t("hours"), t("minutes"));
    this._dialog = root.querySelector("dialog");
    this._bigBar = root.querySelector(".big");
    this._dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      this._requestClose();
    });
    root.addEventListener("click", (event) => this._onClick(event));
    root.querySelector(".enabled").addEventListener("change", (event) => this._toggle(event.target.checked));
    root.querySelector(".start").addEventListener("change", (event) => this._setStart(event.target.value));
    root.querySelector(".end").addEventListener("change", (event) => this._setEnd(event.target.value));
    root.querySelector(".range").addEventListener("input", (event) => this._setTemperature(Number(event.target.value), false));
    this._bigBar.addEventListener("pointerdown", (event) => this._dragStart(event));
    this._bigBar.addEventListener("pointermove", (event) => this._dragMove(event));
    this._bigBar.addEventListener("pointerup", (event) => this._dragEnd(event));
    this._bigBar.addEventListener("pointercancel", (event) => this._dragEnd(event));
    this._bigBar.addEventListener("keydown", (event) => this._handleKey(event));
  }

  _onClick(event) {
    const target = event.target.closest("[data-action],[data-day],[data-copy],[data-paste],[data-index]");
    if (!target) return;
    const { action, day, copy, paste, index } = target.dataset;
    if (copy) {
      this._clipboard = { day: copy, blocks: this._program[copy].map((block) => ({ ...block })) };
      this._renderDays();
      return;
    }
    if (paste) {
      if (!this._clipboard) return;
      this._program[paste] = this._clipboard.blocks.map((block) => ({ ...block }));
      if (paste === this._day) this._index = 0;
      this._renderAll();
      return;
    }
    if (day) {
      this._day = day;
      this._index = 0;
      this._renderAll();
      return;
    }
    if (index != null && !target.classList.contains("handle")) {
      this._index = Number(index);
      this._renderDetail();
      return;
    }
    switch (action) {
      case "close":
      case "cancel":
        this._requestClose();
        break;
      case "keep":
        this._confirm = false;
        this._renderFooter();
        break;
      case "discard":
        this._close();
        break;
      case "save":
        this._save();
        break;
      case "prev":
        this._index = Math.max(0, this._index - 1);
        this._renderDetail();
        break;
      case "next":
        this._index = Math.min(this._blocks.length - 1, this._index + 1);
        this._renderDetail();
        break;
      case "split": {
        const blocks = splitBlock(this._blocks, this._index, this._snap);
        if (blocks) {
          this._program[this._day] = blocks;
          this._index += 1;
          this._renderAll();
        }
        break;
      }
      case "delete": {
        const blocks = deleteBlock(this._blocks, this._index);
        if (blocks) {
          this._program[this._day] = blocks;
          this._index = Math.max(0, this._index - 1);
          this._renderAll();
        }
        break;
      }
      case "decrease":
        this._setTemperature(this._blocks[this._index].temperature - this._range.step, true);
        break;
      case "increase":
        this._setTemperature(this._blocks[this._index].temperature + this._range.step, true);
        break;
      default:
    }
  }

  _dirtyDays() {
    return WEEKDAYS.filter((day) => !sameDay(this._program[day], this._original[day])).length;
  }

  _requestClose() {
    if (this._dirtyDays() && !this._confirm) {
      this._confirm = true;
      this._renderFooter();
      return;
    }
    this._close();
  }

  _close() {
    this._confirm = false;
    this._dialog.close();
  }

  async _toggle(enabled) {
    try {
      await this._hass.callService("switch", enabled ? "turn_on" : "turn_off", {}, { entity_id: this._entityId });
    } catch (err) {
      this._error = err?.message || String(err);
      this._renderFooter();
    }
  }

  async _save() {
    const problem = validateProgram(this._program, this._range);
    if (problem) {
      this._error = this._t(`error_${problem.reason}`, { day: this._dayName(problem.day) });
      this._day = problem.day;
      this._index = problem.index;
      this._renderAll();
      return;
    }
    this._saving = true;
    this._error = "";
    this._renderFooter();
    try {
      await this._hass.callWS({ type: `${DOMAIN}/update`, entity_id: this._entityId, program: fromEditable(this._program) });
      this._saving = false;
      this._original = toEditable(fromEditable(this._program));
      this._close();
    } catch (err) {
      this._saving = false;
      this._error = this._t("save_failed", { message: err?.message || String(err) });
      this._renderFooter();
    }
  }

  _setStart(value) {
    const minute = parseTime(value);
    if (Number.isNaN(minute) || this._index === 0) return this._renderDetail();
    this._program[this._day] = moveBoundary(this._blocks, this._index, minute, 1);
    this._renderAll();
  }

  _setEnd(value) {
    let minute = parseTime(value);
    if (minute === 0) minute = MINUTES_PER_DAY;
    if (Number.isNaN(minute) || this._index >= this._blocks.length - 1) return this._renderDetail();
    this._program[this._day] = moveBoundary(this._blocks, this._index + 1, minute, 1);
    this._renderAll();
  }

  _setTemperature(value, updateRange) {
    this._program[this._day] = setTemperature(this._blocks, this._index, value, this._range);
    this._renderDays();
    this._renderBar();
    this._renderValue(updateRange);
    this._renderFooter();
  }

  _minuteAt(clientX) {
    const rect = this._bigBar.getBoundingClientRect();
    const fraction = Math.min(Math.max((clientX - rect.left) / rect.width, 0), 1);
    return Math.round((fraction * MINUTES_PER_DAY) / this._snap) * this._snap;
  }

  _dragStart(event) {
    const handle = event.target.closest(".handle");
    if (!handle) return;
    event.preventDefault();
    this._drag = { boundary: Number(handle.dataset.index), pointer: event.pointerId };
    this._bigBar.setPointerCapture(event.pointerId);
  }

  _dragMove(event) {
    if (!this._drag || event.pointerId !== this._drag.pointer) return;
    this._program[this._day] = moveBoundary(this._blocks, this._drag.boundary, this._minuteAt(event.clientX), this._snap);
    this._renderBar();
    this._renderTimes();
  }

  _dragEnd(event) {
    if (!this._drag || event.pointerId !== this._drag.pointer) return;
    this._bigBar.releasePointerCapture?.(event.pointerId);
    this._drag = null;
    this._renderAll();
  }

  _handleKey(event) {
    const handle = event.target.closest(".handle");
    if (!handle) return;
    const boundary = Number(handle.dataset.index);
    const current = this._blocks[boundary].start;
    const big = event.shiftKey || event.key === "PageUp" || event.key === "PageDown" ? 60 : this._snap;
    const moves = { ArrowLeft: -big, ArrowDown: -big, PageDown: -big, ArrowRight: big, ArrowUp: big, PageUp: big };
    let minute;
    if (event.key in moves) minute = current + moves[event.key];
    else if (event.key === "Home") minute = 0;
    else if (event.key === "End") minute = MINUTES_PER_DAY;
    else return;
    event.preventDefault();
    this._program[this._day] = moveBoundary(this._blocks, boundary, minute, this._snap);
    this._renderBar();
    this._renderTimes();
    this._renderDays();
    this._renderFooter();
    this._bigBar.querySelector(`.handle[data-index="${boundary}"]`)?.focus();
  }

  _scale() {
    const temperatures = WEEKDAYS.flatMap((day) => this._program[day].map((block) => block.temperature));
    return colorScale(this._config.colors, temperatures);
  }

  _fmt(value) {
    const range = this._range;
    return formatTemperature(value, range.unit, languageOf(this._hass), stepDecimals(range.step));
  }

  _renderAll() {
    this._renderHeader();
    this._renderDays();
    this._renderDetail();
    this._renderFooter();
  }

  _renderHeader() {
    const t = this._t;
    const range = this._range;
    const target = this._data.target ?? {};
    const root = this.shadowRoot;
    root.querySelector("#title").textContent = this._data.name ?? "";
    root.querySelector(".sub").textContent = [
      target.entity_id,
      target.min != null ? t("range", { min: this._fmt(range.min).replace(` ${range.unit}`, ""), max: this._fmt(range.max).replace(` ${range.unit}`, ""), unit: range.unit, step: range.step }) : "",
    ]
      .filter(Boolean)
      .join(" · ");
    root.querySelector(".enabled").checked = Boolean(this._data.enabled);
  }

  _renderDays() {
    const t = this._t;
    const scale = this._scale();
    this.shadowRoot.querySelector(".copied").textContent = this._clipboard
      ? `· ${t("copied", { day: this._dayName(this._clipboard.day) })}`
      : "";
    this.shadowRoot.querySelector(".days").innerHTML = WEEKDAYS.map((day) => {
      const name = this._dayName(day);
      const blocks = this._program[day];
      const segments = blocks
        .map((block, index) => {
          const end = blockEnd(blocks, index);
          const color = scale(block.temperature);
          const show = end - block.start >= 150;
          return `<div class="seg" style="left: calc(${(block.start / MINUTES_PER_DAY) * 100}% + 1px); width: calc(${((end - block.start) / MINUTES_PER_DAY) * 100}% - 2px); background:${cssColor(color)}; color:${textColor(color)}">${show ? escapeHtml(this._fmt(block.temperature)) : ""}</div>`;
        })
        .join("");
      const changed = !sameDay(blocks, this._original[day]);
      return `
        <div class="day-row${day === this._day ? " selected" : ""}">
          <button class="day-name" data-day="${day}">${escapeHtml(name)}${changed ? " •" : ""}</button>
          <div class="mini" data-day="${day}">${segments}</div>
          <button class="icon-button${this._clipboard?.day === day ? " active" : ""}" data-copy="${day}" title="${escapeHtml(t("copy_day", { day: name }))}" aria-label="${escapeHtml(t("copy_day", { day: name }))}">${icon("copy", 20)}</button>
          <button class="icon-button" data-paste="${day}" ${this._clipboard ? "" : "disabled"} title="${escapeHtml(t("paste_day", { day: name }))}" aria-label="${escapeHtml(t("paste_day", { day: name }))}">${icon("paste", 20)}</button>
        </div>`;
    }).join("");
  }

  _renderDetail() {
    const t = this._t;
    const blocks = this._blocks;
    this._index = Math.min(this._index, blocks.length - 1);
    const date = this._data.upcoming?.find((day) => day.weekday === this._day)?.date;
    const longName = date
      ? new Intl.DateTimeFormat(languageOf(this._hass), { weekday: "long", timeZone: "UTC" }).format(new Date(`${date}T12:00:00Z`))
      : this._day;
    const where = this.shadowRoot.querySelector(".where");
    where.innerHTML = `${escapeHtml(t("time_label"))} <b>${escapeHtml(longName.charAt(0).toLocaleUpperCase() + longName.slice(1))}</b>, ${escapeHtml(t("block_of", { index: this._index + 1, count: blocks.length }))}`;
    const root = this.shadowRoot;
    root.querySelector('[data-action="prev"]').disabled = this._index === 0;
    root.querySelector('[data-action="next"]').disabled = this._index >= blocks.length - 1;
    root.querySelector('[data-action="split"]').disabled = blockEnd(blocks, this._index) - blocks[this._index].start < 2 * this._snap;
    root.querySelector('[data-action="delete"]').disabled = blocks.length <= 1;
    const clock = clockFormatter(this._hass);
    root.querySelector(".axis").innerHTML = [0, 360, 720, 1080, MINUTES_PER_DAY]
      .map((minute, index) => `<span style="left:${index * 25}%">${escapeHtml(clock(minute % MINUTES_PER_DAY))}</span>`)
      .join("");
    this._renderBar();
    this._renderTimes();
    this._renderValue(true);
  }

  _renderBar() {
    const blocks = this._blocks;
    const scale = this._scale();
    const clock = clockFormatter(this._hass);
    const width = this._bigBar.clientWidth || 600;
    const segments = blocks
      .map((block, index) => {
        const end = blockEnd(blocks, index);
        const color = scale(block.temperature);
        const show = ((end - block.start) / MINUTES_PER_DAY) * width >= 48;
        return `<div class="seg${index === this._index ? " selected" : ""}" data-index="${index}"
          style="left: calc(${(block.start / MINUTES_PER_DAY) * 100}% + 1px); width: calc(${((end - block.start) / MINUTES_PER_DAY) * 100}% - 2px); background:${cssColor(color)}; color:${textColor(color)}">${show ? escapeHtml(this._fmt(block.temperature)) : ""}</div>`;
      })
      .join("");
    const handles = [this._index, this._index + 1]
      .filter((boundary) => boundary > 0 && boundary < blocks.length)
      .map(
        (boundary) => `<div class="handle" data-index="${boundary}" role="slider" tabindex="0"
          aria-label="${escapeHtml(this._t("boundary", { time: clock(blocks[boundary].start) }))}"
          aria-valuemin="0" aria-valuemax="${MINUTES_PER_DAY}" aria-valuenow="${blocks[boundary].start}" aria-valuetext="${escapeHtml(clock(blocks[boundary].start))}"
          style="left:${(blocks[boundary].start / MINUTES_PER_DAY) * 100}%">${icon("left", 14)}${icon("right", 14)}</div>`,
      )
      .join("");
    this._bigBar.innerHTML = segments + handles;
  }

  _renderTimes() {
    const blocks = this._blocks;
    const start = this.shadowRoot.querySelector(".start");
    const end = this.shadowRoot.querySelector(".end");
    const toValue = (minute) => `${String(Math.floor(minute / 60) % 24).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
    start.value = toValue(blocks[this._index].start);
    start.disabled = this._index === 0;
    end.value = toValue(blockEnd(blocks, this._index));
    end.disabled = this._index >= blocks.length - 1;
  }

  _renderValue(updateRange) {
    const range = this._range;
    const input = this.shadowRoot.querySelector(".range");
    const block = this._blocks[this._index];
    if (updateRange) {
      input.min = range.min;
      input.max = range.max;
      input.step = range.step;
      input.value = block.temperature;
    }
    this.shadowRoot.querySelector(".value").textContent = this._fmt(block.temperature);
    this.shadowRoot.querySelector('[data-action="decrease"]').disabled = block.temperature <= range.min;
    this.shadowRoot.querySelector('[data-action="increase"]').disabled = block.temperature >= range.max;
  }

  _renderFooter() {
    const t = this._t;
    const dirty = this._dirtyDays();
    const root = this.shadowRoot;
    root.querySelector(".status").textContent = dirty ? (dirty === 1 ? t("unsaved_one") : t("unsaved", { count: dirty })) : "";
    root.querySelector(".confirm").hidden = !this._confirm;
    root.querySelector(".buttons").hidden = this._confirm;
    root.querySelector(".status").hidden = this._confirm;
    root.querySelector('[data-action="save"]').disabled = this._saving || !dirty;
    const error = root.querySelector(".error");
    error.textContent = this._error;
    error.hidden = !this._error;
  }
}

const EDITOR_STYLE = `
  dialog {
    border: 0; padding: 0; border-radius: 24px; background: var(--ts-surface); color: var(--ts-text);
    width: min(760px, calc(100vw - 32px)); max-height: calc(100dvh - 32px); box-shadow: 0 12px 40px rgba(0, 0, 0, .3);
  }
  dialog::backdrop { background: rgba(0, 0, 0, .32); }
  .dialog { --pad-x: 24px; --pad-y: 20px; padding: var(--pad-y) var(--pad-x); display: flex; flex-direction: column; outline: none; }
  header { display: flex; align-items: center; gap: 12px; }
  header .titles { flex: 1; min-width: 0; }
  h2 { margin: 0; font-size: 20px; font-weight: 500; }
  header .sub { font-size: 13px; color: var(--ts-text-2); overflow-wrap: anywhere; }
  .toggle { display: inline-flex; align-items: center; gap: 8px; font-size: 14px; cursor: pointer; }
  .toggle input {
    appearance: none; width: 36px; height: 20px; border-radius: 10px; background: var(--ts-divider); position: relative;
    cursor: pointer; transition: background .15s; margin: 0;
  }
  .toggle input::after {
    content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: #fff;
    transition: transform .15s; box-shadow: 0 1px 2px rgba(0, 0, 0, .3);
  }
  .toggle input:checked { background: var(--ts-primary); }
  .toggle input:checked::after { transform: translateX(16px); }
  .section { font-size: 13px; font-weight: 500; color: var(--ts-text-2); text-transform: uppercase; letter-spacing: .04em; margin: 16px 0 6px; }
  .section .copied { color: var(--ts-primary); text-transform: none; letter-spacing: 0; }
  .day-row { display: grid; grid-template-columns: minmax(48px, max-content) 1fr 36px 36px; align-items: center; gap: 6px; padding: 2px 6px; border-radius: 8px; }
  .day-row.selected { background: var(--ts-selected); }
  .day-name { border: 0; background: transparent; text-align: left; font-size: 14px; padding: 6px 2px; cursor: pointer; white-space: nowrap; }
  .day-row.selected .day-name { color: var(--ts-primary); font-weight: 500; }
  .mini { position: relative; height: 18px; cursor: pointer; }
  .mini .seg { border-radius: 4px; font-size: 10px; pointer-events: none; }
  .icon-button.active { color: var(--ts-primary); }
  .toolbar { display: flex; align-items: center; gap: 2px; margin-top: 16px; }
  .where { flex: 1; font-size: 15px; }
  .big { position: relative; height: 64px; margin-top: 8px; touch-action: none; }
  .big .seg { border-radius: 12px; font-size: 15px; cursor: pointer; }
  .big .seg.selected { box-shadow: inset 0 0 0 3px color-mix(in srgb, var(--ts-primary) 80%, black); }
  .handle {
    position: absolute; top: 50%; transform: translate(-50%, -50%); width: 32px; height: 32px; border-radius: 50%;
    background: var(--ts-surface); color: var(--ts-text); box-shadow: 0 1px 4px rgba(0, 0, 0, .35);
    display: flex; align-items: center; justify-content: center; cursor: ew-resize; touch-action: none; z-index: 1;
  }
  .handle svg { margin: 0 -3px; }
  .handle:focus-visible, .toggle input:focus-visible { outline: 2px solid var(--ts-primary); outline-offset: 2px; }
  .axis { position: relative; height: 18px; margin-top: 6px; font-size: 13px; color: var(--ts-text-2); }
  .axis span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
  .axis span:first-child { transform: none; }
  .axis span:last-child { transform: translateX(-100%); }
  .times { display: flex; flex-wrap: wrap; gap: 12px 28px; margin-top: 18px; }
  .times .field { display: inline-flex; align-items: center; gap: 8px; font-size: 14px; }
  .times .field:has([disabled]) svg { opacity: .35; }
  .temperature { display: flex; align-items: center; gap: 8px; margin-top: 14px; font-size: 14px; }
  .temperature input[type="range"] { flex: 1; accent-color: var(--ts-primary); height: 28px; }
  .temperature output { min-width: 72px; text-align: right; font-size: 18px; font-weight: 500; }
  .error { color: var(--error-color, #db4437); font-size: 13px; margin-top: 10px; }
  .error[hidden] { display: none; }
  /* Sticky, so Save and Cancel stay visible when the dialog scrolls on short screens. */
  footer {
    display: flex; align-items: center; gap: 8px; min-height: 40px; position: sticky; bottom: 0; z-index: 2;
    margin: 8px calc(-1 * var(--pad-x)) calc(-1 * var(--pad-y)); padding: 10px var(--pad-x) var(--pad-y);
    background: var(--ts-surface);
  }
  footer .status { flex: 1; font-size: 13px; color: var(--ts-accent); }
  footer .confirm { flex: 1; display: flex; align-items: center; gap: 8px; justify-content: flex-end; font-size: 14px; }
  footer .confirm span { flex: 1; }
  footer .buttons { display: flex; gap: 8px; }
  [hidden] { display: none !important; }
  .text, .filled { border: 0; border-radius: 18px; height: 36px; padding: 0 18px; font-weight: 500; cursor: pointer; }
  .text { background: transparent; color: var(--ts-primary); }
  .text.danger { color: var(--error-color, #db4437); }
  .filled { background: var(--ts-primary); color: var(--text-primary-color, #fff); }
  .filled:disabled { opacity: .45; cursor: default; }
  @media (max-width: 600px) {
    dialog { width: 100vw; max-width: 100vw; height: 100dvh; max-height: 100dvh; border-radius: 0; }
    .dialog { --pad-x: 16px; --pad-y: 16px; }
  }
`;

/* ----------------------------------------------------- morning shift dialog -- */

const SHIFT_PRESETS = [-120, -60, 0, 60, 120];

/** Sets, changes or removes the one-time morning shift of a day (for all schedules). */
class MorningShiftDialog extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  setHass(hass) {
    this._hass = hass;
  }

  setData(data) {
    this._data = data;
    if (this._dialog?.open) this._render();
  }

  get _settings() {
    return this._data?.morning_shift ?? {};
  }

  _saved(date) {
    return this._settings.shifts?.[date] ?? 0;
  }

  open({ hass, data }) {
    this._hass = hass;
    this._data = data;
    this._t = translator(languageOf(hass));
    this._today = data.upcoming?.[0]?.date ?? zonedNow(new Date(), timeZoneOf(hass)).date;
    // The nearest morning: today until the end of the morning, then tomorrow.
    const nearest = this._settings.nearest;
    this._date = nearest && nearest >= this._today ? nearest : this._today;
    this._minutes = this._saved(this._date);
    this._otherDay = this._date !== this._today && this._date !== addDays(this._today, 1);
    this._error = "";
    this._build();
    this._render();
    this._preview();
    this._dialog.showModal();
  }

  _build() {
    if (this._dialog) return;
    const t = this._t;
    this.shadowRoot.innerHTML = `
      <style>${SHARED_STYLE}${SHIFT_STYLE}</style>
      <dialog aria-labelledby="title">
        <div class="dialog" tabindex="-1" autofocus>
          <h2 id="title">${icon("weatherSunsetUp", 26)}${escapeHtml(t("morning_shift"))}</h2>
          <div class="sub"></div>
          <div class="label">${escapeHtml(t("day"))}</div>
          <div class="chips dates"></div>
          <input type="date" class="other" hidden>
          <div class="label" id="shift-label">${escapeHtml(t("shift_label"))}</div>
          <div class="stepper" role="group" aria-labelledby="shift-label">
            <button class="icon-button" data-step="-1" aria-label="${escapeHtml(t("earlier"))}">${icon("minus")}</button>
            <output class="value" aria-live="polite"></output>
            <button class="icon-button" data-step="1" aria-label="${escapeHtml(t("later"))}">${icon("plus")}</button>
          </div>
          <div class="chips presets"></div>
          <div class="preview" aria-live="polite"></div>
          <div class="error" role="alert" hidden></div>
          <footer>
            <button class="text" data-action="remove">${escapeHtml(t("remove_shift"))}</button>
            <button class="text" data-action="cancel">${escapeHtml(t("cancel"))}</button>
            <button class="filled" data-action="save">${escapeHtml(t("save"))}</button>
          </footer>
        </div>
      </dialog>`;
    const root = this.shadowRoot;
    this._dialog = root.querySelector("dialog");
    root.addEventListener("click", (event) => this._onClick(event));
    root.querySelector(".other").addEventListener("change", (event) => {
      if (event.target.value) this._selectDate(event.target.value);
    });
  }

  _onClick(event) {
    const target = event.target.closest("[data-action],[data-date],[data-preset],[data-step]");
    if (!target || target.disabled) return;
    const { action, date, preset, step } = target.dataset;
    if (date === "other") {
      this._otherDay = true;
      this._render();
    } else if (date) {
      this._otherDay = false;
      this._selectDate(date);
    } else if (preset != null) {
      this._setMinutes(Number(preset));
    } else if (step) {
      this._setMinutes(this._minutes + Number(step) * (this._settings.step ?? 15));
    } else if (action === "cancel") {
      this._dialog.close();
    } else if (action === "save") {
      this._call("set_morning_shift", { date: this._date, minutes: this._minutes });
    } else if (action === "remove") {
      this._call("clear_morning_shift", { date: this._date });
    }
  }

  /** Show the saved shift of the chosen day (or none). */
  _selectDate(date) {
    this._date = date;
    this._minutes = this._saved(date);
    this._error = "";
    this._render();
    this._preview();
  }

  _setMinutes(minutes) {
    const limit = this._settings.max ?? 360;
    this._minutes = Math.min(Math.max(minutes, -limit), limit);
    this._error = "";
    this._render();
    this._preview();
  }

  async _call(service, serviceData) {
    try {
      await this._hass.callService(DOMAIN, service, serviceData);
      this._dialog.close();
    } catch (err) {
      this._error = err?.message || String(err);
      this._render();
    }
  }

  async _preview() {
    const token = (this._previewToken = Symbol("preview"));
    try {
      const result = await this._hass.callWS({
        type: `${DOMAIN}/morning_shift/preview`,
        date: this._date,
        minutes: this._minutes,
      });
      if (token === this._previewToken) {
        this._previewData = result;
        this._renderPreview();
      }
    } catch (err) {
      if (token === this._previewToken) {
        this._previewData = null;
        this._renderPreview();
      }
    }
  }

  _render() {
    const t = this._t;
    const language = languageOf(this._hass);
    const clock = clockFormatter(this._hass);
    const settings = this._settings;
    const root = this.shadowRoot;
    const label = (minutes) => formatShift(minutes, t("units"), t("shift_none"));
    root.querySelector(".sub").textContent = t("shift_subtitle", { time: clock(parseTime(settings.morning_end ?? "12:00")) });
    const tomorrow = addDays(this._today, 1);
    const dateChip = (value, text) =>
      `<button class="chip${!this._otherDay && this._date === value ? " on" : ""}" data-date="${value}">${escapeHtml(text)}</button>`;
    root.querySelector(".dates").innerHTML = [
      dateChip(this._today, t("today", { day: dayLabel(this._today, language).toLocaleLowerCase(language) })),
      dateChip(tomorrow, t("tomorrow", { day: dayLabel(tomorrow, language).toLocaleLowerCase(language) })),
      `<button class="chip${this._otherDay ? " on" : ""}" data-date="other">${escapeHtml(t("other_day"))}</button>`,
    ].join("");
    const other = root.querySelector(".other");
    other.hidden = !this._otherDay;
    other.min = this._today;
    other.max = addDays(this._today, settings.days_ahead ?? 14);
    if (this._otherDay) other.value = this._date;
    const limit = settings.max ?? 360;
    root.querySelector(".value").textContent = label(this._minutes);
    root.querySelector('[data-step="-1"]').disabled = this._minutes <= -limit;
    root.querySelector('[data-step="1"]').disabled = this._minutes >= limit;
    root.querySelector(".presets").innerHTML = SHIFT_PRESETS.map(
      (minutes) =>
        `<button class="chip${minutes === this._minutes ? " on" : ""}" data-preset="${minutes}">${escapeHtml(label(minutes))}</button>`,
    ).join("");
    // Only a saved shift can be removed; saving "None" removes it as well.
    root.querySelector('[data-action="remove"]').hidden = !this._saved(this._date);
    const error = root.querySelector(".error");
    error.textContent = this._error;
    error.hidden = !this._error;
  }

  _renderPreview() {
    const t = this._t;
    const preview = this._previewData;
    const box = this.shadowRoot.querySelector(".preview");
    if (!preview) {
      box.innerHTML = "";
      return;
    }
    const language = languageOf(this._hass);
    const clock = clockFormatter(this._hass);
    const date = longDayLabel(preview.date, language);
    if (!preview.minutes) {
      box.innerHTML = `<div class="head">${escapeHtml(t("preview_none", { date }))}</div>`;
      return;
    }
    const shift = formatDuration(Math.abs(preview.minutes) * 60000, t("units"));
    const head = t(preview.minutes < 0 ? "preview_earlier" : "preview_later", { date, shift });
    const marker = "\u0000";
    const lines = preview.schedules.map((schedule) => {
      const name = escapeHtml(schedule.name);
      if (!schedule.follow_morning_shift) return `<li class="off">${name}: ${escapeHtml(t("not_following"))}</li>`;
      if (!schedule.moves.length) return `<li>${name}: ${escapeHtml(t("unchanged"))}</li>`;
      const moves = schedule.moves
        .map((move) =>
          escapeHtml(
            t("move_item", {
              temperature: formatTemperature(move.temperature, schedule.unit || "°C", language, 2),
              to: marker,
              from: clock(parseTime(move.from)),
            }),
          ).replace(marker, `<b>${escapeHtml(clock(parseTime(move.to)))}</b>`),
        )
        .join(", ");
      return `<li>${name}: ${moves}</li>`;
    });
    box.innerHTML = `<div class="head">${escapeHtml(head)}</div><ul>${lines.join("")}</ul>`;
  }
}

const SHIFT_STYLE = `
  dialog {
    border: 0; padding: 0; border-radius: 24px; background: var(--ts-surface); color: var(--ts-text);
    width: min(540px, calc(100vw - 32px)); box-shadow: 0 12px 40px rgba(0, 0, 0, .3);
  }
  dialog::backdrop { background: rgba(0, 0, 0, .32); }
  .dialog { padding: 22px 24px; outline: none; }
  .chip:focus-visible, .icon-button:focus-visible { outline: 2px solid var(--ts-primary); outline-offset: 2px; }
  h2 { margin: 0; font-size: 20px; font-weight: 500; display: flex; align-items: center; gap: 10px; }
  h2 svg { color: var(--ts-accent); }
  .sub { font-size: 13px; color: var(--ts-text-2); margin: 4px 0 12px; }
  .label { font-size: 13px; color: var(--ts-text-2); margin-top: 10px; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }
  .chip { border: 1px solid var(--ts-divider); background: transparent; border-radius: 8px; padding: 7px 12px; font-size: 14px; cursor: pointer; }
  .chip.on { background: var(--ts-selected); border-color: var(--ts-primary); color: var(--ts-primary); font-weight: 500; }
  input[type="date"] {
    font: inherit; width: 100%; box-sizing: border-box; border: 0; border-radius: 12px; background: var(--ts-bar);
    color: var(--ts-text); padding: 10px 12px; margin: 8px 0;
  }
  .stepper { display: flex; align-items: center; gap: 8px; background: var(--ts-bar); border-radius: 12px; padding: 6px 10px; margin: 8px 0; }
  .stepper .value { flex: 1; text-align: center; font-size: 34px; line-height: 52px; }
  .preview { background: color-mix(in srgb, var(--ts-accent) 10%, transparent); border-radius: 12px; padding: 12px 14px; font-size: 13px; line-height: 1.55; margin-top: 8px; }
  .preview:empty { display: none; }
  .preview .head { font-weight: 500; }
  .preview ul { margin: 4px 0 0; padding-left: 18px; }
  .preview b { color: var(--ts-accent); }
  .preview .off { color: var(--ts-text-2); }
  .error { color: var(--error-color, #db4437); font-size: 13px; margin-top: 8px; }
  [hidden] { display: none !important; }
  footer { display: flex; justify-content: flex-end; gap: 8px; margin-top: 18px; flex-wrap: wrap; }
  .text, .filled { border: 0; border-radius: 18px; height: 36px; padding: 0 16px; font-weight: 500; cursor: pointer; }
  .text { background: transparent; color: var(--ts-primary); }
  .filled { background: var(--ts-primary); color: var(--text-primary-color, #fff); }
`;

/* ----------------------------------------------------------- registration -- */

if (!customElements.get(TIME_TAG)) customElements.define(TIME_TAG, TimeField);
if (!customElements.get(CARD_TYPE)) customElements.define(CARD_TYPE, TemperatureSchedulerCard);
if (!customElements.get(EDITOR_TAG)) customElements.define(EDITOR_TAG, EditorDialog);
if (!customElements.get(SHIFT_TAG)) customElements.define(SHIFT_TAG, MorningShiftDialog);

{
  const t = translator(document.documentElement.lang || navigator.language);
  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === CARD_TYPE)) {
    window.customCards.push({
      type: CARD_TYPE,
      name: t("card_name"),
      description: t("card_description"),
      preview: false,
      documentationURL: DOCS_URL,
      getEntitySuggestion: (hass, entityId) =>
        entityId.startsWith("switch.") && hass.entities?.[entityId]?.platform === DOMAIN
          ? { config: { type: `custom:${CARD_TYPE}`, entity: entityId } }
          : null,
    });
  }
}

export { TemperatureSchedulerCard, EditorDialog, MorningShiftDialog, TimeField, normalizeTemperature };
