export interface SunStudy {
  enabled: boolean;
  /** Degrees, north positive. */
  latitude: number;
  /** 1-12; the 21st of the month is used, so solstices and equinoxes are exact choices. */
  month: number;
  /** Solar time, hours. The sun is due south (or north) at 12. */
  hour: number;
  /** Compass bearing of the top edge of the plan, degrees clockwise from north. */
  planTopBearing: number;
}

export interface SunPosition {
  /** Unit vector towards the sun in scene axes (x right on plan, y up, z down on plan). */
  direction: [number, number, number];
  elevationDeg: number;
  /** Degrees clockwise from north. */
  azimuthDeg: number;
}

const RAD = Math.PI / 180;

/** Standard solar geometry (Cooper's declination formula, about 0.5° accurate). */
export function sunPosition({ latitude, month, hour, planTopBearing }: SunStudy): SunPosition {
  const dayOfYear = Math.floor((Date.UTC(2025, month - 1, 21) - Date.UTC(2024, 11, 31)) / 86400000);
  const decl = 23.45 * RAD * Math.sin((2 * Math.PI * (284 + dayOfYear)) / 365);
  const lat = latitude * RAD;
  const ha = (hour - 12) * 15 * RAD;

  // Components towards the sun: east, north, up
  const east = -Math.cos(decl) * Math.sin(ha);
  const north = Math.sin(decl) * Math.cos(lat) - Math.cos(decl) * Math.sin(lat) * Math.cos(ha);
  const up = Math.sin(decl) * Math.sin(lat) + Math.cos(decl) * Math.cos(lat) * Math.cos(ha);

  const azimuth = Math.atan2(east, north);
  const flat = Math.hypot(east, north);
  const onPlan = azimuth - planTopBearing * RAD; // clockwise from the top of the plan
  return {
    direction: [flat * Math.sin(onPlan), up, -flat * Math.cos(onPlan)],
    elevationDeg: Math.asin(Math.max(-1, Math.min(1, up))) / RAD,
    azimuthDeg: ((azimuth / RAD) % 360 + 360) % 360,
  };
}
