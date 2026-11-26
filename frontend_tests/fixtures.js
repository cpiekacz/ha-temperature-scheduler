// Shared fake Home Assistant data for the frontend tests and screenshots.
// Thursday 2026-11-26 14:15 in Warsaw; Friday has a one-time wake-up at 05:00.

export const NOW_ISO = "2026-11-26T13:15:00Z";

const weekday = [
  { start: "00:00", temperature: 38 },
  { start: "05:00", temperature: 46 },
  { start: "08:30", temperature: 42 },
  { start: "18:30", temperature: 46 },
  { start: "23:30", temperature: 38 },
];
const weekend = [
  { start: "00:00", temperature: 38 },
  { start: "07:00", temperature: 46 },
  { start: "10:30", temperature: 42 },
  { start: "18:30", temperature: 46 },
  { start: "23:30", temperature: 38 },
];
const fridayShifted = [
  { start: "00:00", temperature: 38 },
  { start: "03:30", temperature: 46 },
  { start: "07:00", temperature: 42 },
  { start: "18:30", temperature: 46 },
  { start: "23:30", temperature: 38 },
];

export function snapshot(overrides = {}) {
  return {
    available: true,
    entity_id: "switch.harmonogram_cwu",
    name: "Harmonogram CWU",
    enabled: true,
    follow_wake_up: true,
    target: {
      entity_id: "number.rakentaa_dhw_target_water_temp",
      available: true,
      value: 42,
      min: 28,
      max: 55,
      step: 1,
      unit: "°C",
    },
    program: { mon: weekday, tue: weekday, wed: weekday, thu: weekday, fri: weekday, sat: weekend, sun: weekend },
    upcoming: [
      { date: "2026-11-26", weekday: "thu", blocks: weekday, wake_up: null },
      {
        date: "2026-11-27",
        weekday: "fri",
        blocks: fridayShifted,
        wake_up: { date: "2026-11-27", time: "05:00", typical: "06:30", override: true, shift: -90 },
      },
      { date: "2026-11-28", weekday: "sat", blocks: weekend, wake_up: null },
      { date: "2026-11-29", weekday: "sun", blocks: weekend, wake_up: null },
      { date: "2026-11-30", weekday: "mon", blocks: weekday, wake_up: null },
      { date: "2026-12-01", weekday: "tue", blocks: weekday, wake_up: null },
      { date: "2026-12-02", weekday: "wed", blocks: weekday, wake_up: null },
    ],
    current: { temperature: 42, since: "2026-11-26T08:30:00+01:00" },
    next: { temperature: 46, at: "2026-11-26T18:30:00+01:00" },
    last_error: null,
    wake_up: {
      typical: { mon: "06:30", tue: "06:30", wed: "06:30", thu: "06:30", fri: "06:30", sat: "08:30", sun: "08:30" },
      morning_end: "12:00",
      overrides: { "2026-11-27": "05:00" },
      next: { date: "2026-11-27", time: "05:00", typical: "06:30", override: true, shift: -90 },
      days_ahead: 14,
    },
    ...overrides,
  };
}

/** English names for the README images (lang=en in the harness). */
export const ENGLISH = {
  name: "Hot water",
  target: "number.heat_pump_hot_water_target",
  preview: { "switch.harmonogram_podlogowki": "Floor heating", "switch.harmonogram_rekuperacji": "Ventilation", "switch.harmonogram_cwu": "Hot water" },
};

export const PREVIEW = {
  date: "2026-11-27",
  time: "05:00",
  typical: "06:30",
  shift: -90,
  schedules: [
    { entity_id: "switch.harmonogram_podlogowki", name: "Podłogówka", follow_wake_up: true, moves: [{ temperature: 21.5, from: "06:00", to: "04:30" }], blocks: [] },
    { entity_id: "switch.harmonogram_rekuperacji", name: "Rekuperacja", follow_wake_up: true, moves: [{ temperature: 22, from: "06:00", to: "04:30" }], blocks: [] },
    {
      entity_id: "switch.harmonogram_cwu",
      name: "CWU",
      follow_wake_up: true,
      moves: [
        { temperature: 46, from: "05:00", to: "03:30" },
        { temperature: 42, from: "08:30", to: "07:00" },
      ],
      blocks: [],
    },
  ],
};

/** A fake hass object that records WebSocket and action calls. */
export function fakeHass({ language = "pl", data = snapshot(), friendlyName = "Harmonogram CWU", preview = PREVIEW } = {}) {
  const calls = { ws: [], services: [], subscriptions: [] };
  const hass = {
    calls,
    language,
    locale: { language, time_format: "24", number_format: "language" },
    config: { time_zone: "Europe/Warsaw" },
    states: {
      "switch.harmonogram_cwu": {
        entity_id: "switch.harmonogram_cwu",
        state: data.enabled ? "on" : "off",
        attributes: { friendly_name: friendlyName, icon: "mdi:water-thermometer" },
      },
    },
    entities: { "switch.harmonogram_cwu": { entity_id: "switch.harmonogram_cwu", platform: "temperature_scheduler" } },
    formatEntityName: (stateObj, name) => (typeof name === "string" && name ? name : stateObj.attributes.friendly_name),
    connection: {
      subscribeMessage: async (callback, message) => {
        calls.subscriptions.push(message);
        hass._push = callback;
        callback(data);
        return () => {};
      },
    },
    callWS: async (message) => {
      calls.ws.push(message);
      if (message.type.endsWith("/wake_up/preview")) return { ...preview, time: message.time };
      return data;
    },
    callService: async (domain, service, serviceData, target) => {
      calls.services.push({ domain, service, serviceData, target });
    },
  };
  return hass;
}

/** Freeze Date (before the card module is loaded) for deterministic output. */
export function freezeTime(iso = NOW_ISO) {
  const RealDate = Date;
  const fixed = new RealDate(iso).getTime();
  class FrozenDate extends RealDate {
    constructor(...args) {
      super(...(args.length ? args : [fixed]));
    }
    static now() {
      return fixed;
    }
  }
  globalThis.Date = FrozenDate;
}

/** Minimal stand-ins for Home Assistant elements used by the card. */
export function defineStubs() {
  if (!customElements.get("ha-card")) {
    customElements.define(
      "ha-card",
      class extends HTMLElement {
        connectedCallback() {
          this.style.display = "block";
          this.style.background = "var(--card-background-color)";
          this.style.border = "1px solid var(--divider-color)";
          this.style.borderRadius = "12px";
        }
      },
    );
  }
}
