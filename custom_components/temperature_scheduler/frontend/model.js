// Pure helpers shared by the card, its dialogs and the tests. No DOM access here.

export const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
export const MINUTES_PER_DAY = 1440;

const DEFAULT_PALETTE = [
  [0, [142, 197, 238]],
  [0.5, [246, 207, 122]],
  [1, [242, 154, 142]],
];

/** "HH:MM" (or "HH:MM:SS") -> minutes since midnight; NaN when invalid. */
export function parseTime(value) {
  const match = /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(String(value ?? "").trim());
  if (!match) return NaN;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (minutes > 59 || hours > 24 || (hours === 24 && minutes !== 0)) return NaN;
  return hours * 60 + minutes;
}

/** Minutes since midnight -> "HH:MM" (1440 -> "24:00"). */
export function formatTime(minutes) {
  const hours = Math.floor(minutes / 60);
  return `${String(hours).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

/** Program from the backend ({mon: [{start, temperature}]}) -> blocks in minutes. */
export function toEditable(program) {
  const result = {};
  for (const day of WEEKDAYS) {
    result[day] = (program?.[day] ?? [{ start: "00:00", temperature: 20 }]).map((block) => ({
      start: parseTime(block.start),
      temperature: Number(block.temperature),
    }));
  }
  return result;
}

/** Blocks in minutes -> program for the backend. */
export function fromEditable(program) {
  const result = {};
  for (const day of WEEKDAYS) {
    result[day] = program[day].map((block) => ({
      start: formatTime(block.start),
      temperature: block.temperature,
    }));
  }
  return result;
}

export function blockEnd(blocks, index) {
  return index + 1 < blocks.length ? blocks[index + 1].start : MINUTES_PER_DAY;
}

const copyBlocks = (blocks) => blocks.map((block) => ({ ...block }));

/** Split a block in the middle (snapped). Returns new blocks or null when too short. */
export function splitBlock(blocks, index, snap) {
  const start = blocks[index].start;
  const end = blockEnd(blocks, index);
  if (end - start < 2 * snap) return null;
  let middle = Math.round((start + (end - start) / 2) / snap) * snap;
  middle = Math.min(Math.max(middle, start + snap), end - snap);
  const result = copyBlocks(blocks);
  result.splice(index + 1, 0, { start: middle, temperature: blocks[index].temperature });
  return result;
}

/** Delete a block; the previous block (or the next one for the first) takes its time. */
export function deleteBlock(blocks, index) {
  if (blocks.length <= 1) return null;
  const result = copyBlocks(blocks);
  if (index === 0) {
    result[1].start = 0;
  }
  result.splice(index, 1);
  return result;
}

/** Move the start of block `index` (>= 1), keeping `minGap` minutes to its neighbours. */
export function moveBoundary(blocks, index, minute, minGap = 1) {
  if (index <= 0 || index >= blocks.length) return copyBlocks(blocks);
  const low = blocks[index - 1].start + minGap;
  const high = blockEnd(blocks, index) - minGap;
  const result = copyBlocks(blocks);
  result[index].start = Math.min(Math.max(Math.round(minute), low), high);
  return result;
}

export function stepDecimals(step) {
  const text = String(step);
  return text.includes(".") ? text.split(".")[1].length : 0;
}

/** Clamp to [min, max] and round to the step grid (relative to min). */
export function normalizeTemperature(value, range) {
  if (!range || range.min == null || range.max == null) return value;
  const step = range.step || 0;
  let result = Math.min(Math.max(value, range.min), range.max);
  if (step > 0) {
    result = Math.min(range.min + Math.round((result - range.min) / step) * step, range.max);
  }
  return Number(result.toFixed(stepDecimals(step)));
}

export function setTemperature(blocks, index, value, range) {
  const result = copyBlocks(blocks);
  result[index].temperature = normalizeTemperature(value, range);
  return result;
}

/** Return {day, index, reason} for the first problem of a program, or null. */
export function validateProgram(program, range) {
  for (const day of WEEKDAYS) {
    const blocks = program[day];
    if (!blocks?.length) return { day, index: 0, reason: "empty_day" };
    for (let index = 0; index < blocks.length; index += 1) {
      const { start, temperature } = blocks[index];
      if (index === 0 && start !== 0) return { day, index, reason: "first_block_not_midnight" };
      if (index > 0 && !(start > blocks[index - 1].start)) return { day, index, reason: "not_increasing" };
      if (!(start < MINUTES_PER_DAY)) return { day, index, reason: "invalid_time" };
      if (!Number.isFinite(temperature)) return { day, index, reason: "invalid_temperature" };
      if (range?.min != null && (temperature < range.min - 1e-9 || temperature > range.max + 1e-9)) {
        return { day, index, reason: "out_of_range" };
      }
    }
  }
  return null;
}

export function sameDay(first, second) {
  return JSON.stringify(first) === JSON.stringify(second);
}

/** Accept [r, g, b], "#rgb", "#rrggbb" or "rgb(r, g, b)". */
export function parseColor(value) {
  if (Array.isArray(value) && value.length >= 3 && value.every((part) => Number.isFinite(Number(part)))) {
    return value.slice(0, 3).map((part) => Math.min(255, Math.max(0, Math.round(Number(part)))));
  }
  if (typeof value !== "string") return null;
  const text = value.trim();
  let match = /^#([0-9a-f]{3})$/i.exec(text);
  if (match) return [...match[1]].map((digit) => parseInt(digit + digit, 16));
  match = /^#([0-9a-f]{6})$/i.exec(text);
  if (match) return [0, 2, 4].map((offset) => parseInt(match[1].slice(offset, offset + 2), 16));
  match = /^rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$/i.exec(text);
  if (match) return match.slice(1, 4).map((part) => Math.min(255, Number(part)));
  return null;
}

const mix = (first, second, fraction) =>
  first.map((part, index) => Math.round(part + (second[index] - part) * fraction));

function interpolate(stops, position) {
  if (position <= stops[0][0]) return stops[0][1];
  for (let index = 1; index < stops.length; index += 1) {
    const [end, endColor] = stops[index];
    const [start, startColor] = stops[index - 1];
    if (position <= end) {
      return end === start ? endColor : mix(startColor, endColor, (position - start) / (end - start));
    }
  }
  return stops[stops.length - 1][1];
}

/**
 * Return a function temperature -> [r, g, b].
 * With configured stops ({temperature, color}) colors are interpolated between them;
 * otherwise a blue -> amber -> red gradient spans the temperatures in use.
 */
export function colorScale(configured, temperatures) {
  const stops = (configured ?? [])
    .map((stop) => [Number(stop?.temperature), parseColor(stop?.color)])
    .filter(([temperature, color]) => Number.isFinite(temperature) && color)
    .sort((first, second) => first[0] - second[0]);
  if (stops.length) return (temperature) => interpolate(stops, temperature);
  const values = [...temperatures].filter(Number.isFinite);
  const low = Math.min(...values);
  const high = Math.max(...values);
  return (temperature) =>
    interpolate(DEFAULT_PALETTE, !values.length || high === low ? 0.5 : (temperature - low) / (high - low));
}

export const cssColor = (rgb) => `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`;

/** Dark or light text, whichever reads better on a background color. */
export function textColor(rgb) {
  const [red, green, blue] = rgb.map((part) => {
    const channel = part / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  const luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue;
  return luminance > 0.36 ? "#1f1f1f" : "#ffffff";
}

/** Date and minutes of the day in a time zone, e.g. {date: "2026-11-26", minutes: 855}. */
export function zonedNow(date, timeZone) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(date)
      .map((part) => [part.type, part.value]),
  );
  return { date: `${parts.year}-${parts.month}-${parts.day}`, minutes: Number(parts.hour) * 60 + Number(parts.minute) };
}

/** "HH:MM" of an ISO datetime in a time zone. */
export function zonedTime(iso, timeZone) {
  return zonedNow(new Date(iso), timeZone);
}

/** "Czw 26" / "Thu 26": short weekday (without a trailing dot) and day of month. */
export function dayLabel(isoDate, language, withDate = true) {
  const date = new Date(`${isoDate}T12:00:00Z`);
  let weekday = new Intl.DateTimeFormat(language, { weekday: "short", timeZone: "UTC" }).format(date);
  weekday = weekday.replace(/\.$/, "");
  weekday = weekday.charAt(0).toLocaleUpperCase(language) + weekday.slice(1);
  return withDate ? `${weekday} ${date.getUTCDate()}` : weekday;
}

/** Format a temperature with the decimals of the step: "21,5 °C". */
export function formatTemperature(value, unit, language, decimals = 1) {
  if (value == null || !Number.isFinite(Number(value))) return "–";
  const number = new Intl.NumberFormat(language, {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  }).format(Number(value));
  return unit ? `${number} ${unit}` : number;
}

/** "4 h 15 min", "2 d 3 h" or "15 min" (units come from the translations). */
export function formatDuration(milliseconds, units) {
  const total = Math.max(0, Math.round(milliseconds / 60000));
  const days = Math.floor(total / 1440);
  const hours = Math.floor((total % 1440) / 60);
  const minutes = total % 60;
  if (days) return hours ? `${days} ${units.d} ${hours} ${units.h}` : `${days} ${units.d}`;
  if (hours) return minutes ? `${hours} ${units.h} ${minutes} ${units.min}` : `${hours} ${units.h}`;
  return `${minutes} ${units.min}`;
}

/** Add days to an ISO date. */
/** Signed length of a morning shift: "−2 h", "+1 h 30 min", "+45 min"; 0 gives `none`. */
export function formatShift(minutes, units, none = "0") {
  if (!minutes) return none;
  return `${minutes < 0 ? "−" : "+"}${formatDuration(Math.abs(minutes) * 60000, units)}`;
}

/** "Friday, 27 November" style label of an ISO date, capitalized. */
export function longDayLabel(isoDate, language) {
  const text = new Intl.DateTimeFormat(language, { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(
    new Date(`${isoDate}T12:00:00Z`),
  );
  return text.charAt(0).toLocaleUpperCase(language) + text.slice(1);
}

export function addDays(isoDate, days) {
  const date = new Date(`${isoDate}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

export function weekdayOf(isoDate) {
  return WEEKDAYS[(new Date(`${isoDate}T12:00:00Z`).getUTCDay() + 6) % 7];
}
