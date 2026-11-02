import type { DeviceStatus } from "@/lib/api";

/**
 * Einheitliche Ableitung des Anzeigezustands eines Geräts (WP-295).
 *
 * **Warum das hier steht und nicht mehr in `app/devices/page.tsx` allein.** Die
 * Geräteseite und der Regel-Editor ("Regeln") zeigten beide einen grünen/
 * grauen Punkt für ein Gerät — aber mit zwei verschiedenen Bedeutungen: die
 * Geräteseite meinte den echten Zustand, der Regel-Editor meinte "würde die Regel
 * gerade auslösen". Ein deaktivierter oder gerade nicht greifender Trigger zeigte
 * dort grau, selbst wenn das Gerät (von Hand oder einer anderen Regel) tatsächlich
 * lief — der Benutzer hatte gemeldet, dass Ablüfter-Anzeige und Regel-Anzeige
 * auseinanderliefen. Eine einzige Ableitungsfunktion für beide Stellen verhindert,
 * dass sie wieder auseinanderdriften.
 */
export function deviceStatusWord(device: DeviceStatus): string {
  if (!device.usable)
    return device.driver_error ?? device.health.detail ?? device.health.status;
  return device.state.power ? "An" : "Aus";
}

/** CSS-Klasse für `.dot` (`globals.css`): grün nur bei wirklich laufendem Gerät,
 * grau nur bei wirklich ausgeschaltetem — ein nicht erreichbares/defektes Gerät
 * bekommt seinen eigenen Gesundheitsstatus (rot/gelb), nie Grau. */
export function deviceStatusDotClass(device: DeviceStatus): string {
  if (!device.usable) return device.health.status;
  return device.state.power ? "ok" : "off";
}

/**
 * Zusammenfassung für mehrere Geräte derselben Rolle (eine Regel kann auf eine
 * ganze Rolle statt auf ein einzelnes Gerät wirken, Spec/WP-267).
 *
 * Ein Problem (nicht erreichbar/defekt) hat Vorrang vor "an"/"aus" — sonst
 * versteckte ein laufendes zweites Gerät derselben Rolle, dass das erste gerade
 * gar nicht antwortet.
 */
export function aggregateDeviceStatus(devices: DeviceStatus[]): {
  word: string;
  dotClass: string;
} {
  if (devices.length === 0) return { word: "Kein Gerät zugeordnet", dotClass: "off" };
  const problem = devices.find((device) => !device.usable);
  if (problem)
    return { word: deviceStatusWord(problem), dotClass: deviceStatusDotClass(problem) };
  const only = devices.length === 1 ? devices[0] : undefined;
  if (only) return { word: deviceStatusWord(only), dotClass: deviceStatusDotClass(only) };
  const on = devices.filter((device) => device.state.power).length;
  return {
    word: on === 0 ? "Aus" : `${on}/${devices.length} an`,
    dotClass: on > 0 ? "ok" : "off",
  };
}
