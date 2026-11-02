"use client";

import { useState } from "react";
import { DeleteButton } from "@/components/Delete";
import {
  DeviceFields,
  EMPTY_DEVICE_FORM,
  deviceBody,
  valuesFromDevice,
  type DeviceFormValues,
} from "@/components/DeviceForm";
import { Anlegen, EditAktionen, FormStatus, useSubmit } from "@/components/Form";
import { api, type Device, type Driver, type Node, type Zone } from "@/lib/api";
import { T } from "@/lib/i18n";

/**
 * Reiter „Verwalten": dieselbe Ansicht wie die Übersicht (Rollen-Kacheln, Suche, aufklappbare
 * Geräte-Zeilen, `CardView` in `app/devices/page.tsx`), nur mit dem vollständigen
 * Bearbeiten-Formular in der Zeile statt der Bedienelemente. Hier stehen die zwei Bausteine
 * dafür: das Anlegen und das Bearbeiten eines Geräts.
 *
 * Bearbeitet wird mit denselben Feldern wie beim Anlegen (`DeviceFields`) — bis 2026-09-19
 * kannte die Karte in der Übersicht nur Name, Zone und Ausgangsgrenzen. Wer Art, Treiber,
 * Steuerungsart oder Treiber-Einstellungen ändern wollte, löschte das Gerät und legte es
 * neu an, und mit ihm ging seine Energiehistorie verloren.
 */
export function CreateDevice({
  growId,
  zones,
  nodes,
  drivers,
  onDone,
}: {
  growId: string;
  zones: Zone[];
  nodes: Node[];
  drivers: Driver[];
  onDone: () => void;
}) {
  const [values, setValues] = useState<DeviceFormValues>(EMPTY_DEVICE_FORM);
  const driver = drivers.find((item) => item.driver_type === values.driverType);

  const create = useSubmit(
    () =>
      api.createDevice({
        id: values.id,
        grow_id: growId,
        ...deviceBody(values, driver),
      }),
    () => {
      setValues(EMPTY_DEVICE_FORM);
      onDone();
    },
  );

  return (
    <section className="card">
      <h2>
        <T>Gerät anlegen</T>
      </h2>
      <Anlegen titel="Gerät hinzufügen">
        <FormStatus error={create.error} done={create.done} />
        <DeviceFields
          values={values}
          onChange={setValues}
          zones={zones}
          nodes={nodes}
          drivers={drivers}
          idEditable
        />
        <div className="actions">
          <button
            className="primary"
            disabled={create.busy || values.id.trim().length === 0}
            onClick={() => void create.submit()}
          >
            <T>Gerät anlegen</T>
          </button>
        </div>
      </Anlegen>
    </section>
  );
}

export function EditDeviceForm({
  device,
  zones,
  nodes,
  drivers,
  onDone,
}: {
  device: Device;
  zones: Zone[];
  nodes: Node[];
  drivers: Driver[];
  onDone: () => void;
}) {
  const [values, setValues] = useState<DeviceFormValues>(() => valuesFromDevice(device));
  const driver = drivers.find((item) => item.driver_type === values.driverType);

  const save = useSubmit(
    () => api.updateDevice(device.id, deviceBody(values, driver, device.driver_config)),
    onDone,
  );
  const toggle = useSubmit(
    () => api.updateDevice(device.id, { enabled: !device.enabled }),
    onDone,
  );

  return (
    <div className="device-card-manage">
      <FormStatus error={save.error} done={save.done} />
      <DeviceFields
        values={values}
        onChange={setValues}
        zones={zones}
        nodes={nodes}
        drivers={drivers}
        idEditable={false}
      />
      <EditAktionen
        save={save}
        abbrechen={() => setValues(valuesFromDevice(device))}
        weitere={
          <>
            <button
              type="button"
              className="ghost"
              disabled={toggle.busy}
              onClick={() => void toggle.submit()}
            >
              <T>{device.enabled ? "Stilllegen" : "Wieder aktivieren"}</T>
            </button>
            <DeleteButton
              label="Löschen"
              remove={(force) => api.deleteDevice(device.id, force)}
              onDone={onDone}
            />
          </>
        }
      />
    </div>
  );
}
