import type { Units } from "@/types/architecture";

/**
 * All geometry is stored in metres (the IAR's canonical unit). The project's
 * `units` setting only controls how lengths are displayed and entered.
 */
const FACTOR: Record<Units, number> = {
  meters: 1,
  centimeters: 100,
  feet: 3.280839895,
};

const SUFFIX: Record<Units, string> = {
  meters: "m",
  centimeters: "cm",
  feet: "ft",
};

const STEP: Record<Units, number> = {
  meters: 0.01,
  centimeters: 1,
  feet: 0.05,
};

export function unitSuffix(units: Units): string {
  return SUFFIX[units];
}

export function areaSuffix(units: Units): string {
  return units === "feet" ? "ft²" : "m²";
}

export function inputStep(units: Units): number {
  return STEP[units];
}

/** Metres -> display value (rounded for inputs). */
export function toDisplay(meters: number, units: Units): number {
  const v = meters * FACTOR[units];
  const digits = units === "centimeters" ? 1 : units === "feet" ? 2 : 3;
  return Number(v.toFixed(digits));
}

/** Display value -> metres. */
export function fromDisplay(value: number, units: Units): number {
  return value / FACTOR[units];
}

export function formatLength(meters: number, units: Units): string {
  if (units === "centimeters") return `${Math.round(meters * 100)} cm`;
  if (units === "feet") {
    const totalInches = Math.round(meters * 39.3700787);
    const ft = Math.floor(totalInches / 12);
    const inch = totalInches % 12;
    return `${ft}′ ${inch}″`;
  }
  return `${meters.toFixed(2)} m`;
}

export function formatArea(sqm: number, units: Units): string {
  if (units === "feet") return `${(sqm * 10.7639104).toFixed(1)} ft²`;
  return `${sqm.toFixed(2)} m²`;
}
