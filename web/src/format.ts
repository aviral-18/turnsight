// Number and time formatting. Durations as mm:ss, clock times as HH:MM, minutes with one decimal.
export const mmss = (min: number): string => {
  const s = Math.round(min * 60);
  const sign = s < 0 ? "−" : "";
  const a = Math.abs(s);
  return `${sign}${String(Math.floor(a / 60)).padStart(2, "0")}:${String(a % 60).padStart(2, "0")}`;
};
/** Bank clock: minutes after 06:00 by default. */
export const hhmm = (min: number, base = 6 * 60): string => {
  const t = Math.round(base + min);
  return `${String(Math.floor(t / 60) % 24).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};
export const f1 = (x: number) => x.toFixed(1);
export const f2 = (x: number) => x.toFixed(2);
export const pct = (x: number, d = 0) => `${(100 * x).toFixed(d)}%`;
export const signed = (x: number, d = 1) => `${x > 0 ? "−" : x < 0 ? "+" : "±"}${Math.abs(x).toFixed(d)}`; // saved minutes: positive = faster
export const thousands = (n: number) => n.toLocaleString("en-US");

export const TASK_SHORT: Record<string, string> = {
  CHOCKS_GPU: "CHOCKS/GPU", PAX_DOOR_1L: "DOOR 1L", PAX_DOOR_4L: "DOOR 4L", DEBOARD_1L: "DEBOARD 1L", DEBOARD_4L: "DEBOARD 4L",
  BAGS_READY: "BAGS READY", CLEAN: "CLEANING", CAT_1R: "CATERING 1R", CAT_4R: "CATERING 4R", FUEL: "REFUEL",
  WATER: "POTABLE WATER", LAV: "TOILET SVC", UNLOAD_FWD: "UNLOAD FWD", UNLOAD_AFT: "UNLOAD AFT", LOAD_FWD: "LOAD FWD",
  LOAD_AFT: "LOAD AFT", BOARD: "BOARDING", LPS_HEADCOUNT: "LPS/HEADCOUNT", LOADSHEET: "LOADSHEET",
  DOORS_CLOSED: "DOORS CLOSED", ON_BLOCKS: "ON-BLOCKS", OFF_BLOCKS: "OFF-BLOCKS", DEBOARD_DONE: "CABIN EMPTY",
};
export const short = (t: string) => TASK_SHORT[t] ?? t;

export const STRATEGY_LABEL: Record<string, string> = {
  random: "Random", back_to_front: "Back-to-front (zones)", outside_in: "Outside-in (WilMA)",
  reverse_pyramid: "Reverse pyramid", steffen: "Steffen",
};
export const RES_LABEL: Record<string, string> = {
  belt_loader: "BELT LOADER", catering_truck: "CATERING TRUCK", fuel_bowser: "FUEL BOWSER", cleaning_crew: "CLEANING CREW",
  water_truck: "WATER TRUCK", lav_truck: "LAV TRUCK",
};
