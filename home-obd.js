const LIVE_URL_PORT = 42104;
const REFRESH_MS = 150;

const card = document.querySelector("[data-home-obd]");
if (!card) {
  // This module is loaded only by the home page.
} else {
  const state = card.querySelector("[data-home-obd-state]");
  const message = card.querySelector("[data-home-obd-message]");
  const timestamp = card.querySelector("[data-home-obd-updated]");
  const fields = Object.fromEntries(
    [...card.querySelectorAll("[data-obd-value]")].map((element) => [
      element.dataset.obdValue,
      element,
    ]),
  );
  const meters = Object.fromEntries(
    [...card.querySelectorAll("[data-obd-meter]")].map((element) => [
      element.dataset.obdMeter,
      element,
    ]),
  );
  const fuelGauge = card.querySelector("[data-fuel-gauge]");
  const fuelFill = card.querySelector("[data-obd-fuel-fill]");
  const fuelProgress = card.querySelector("[role='progressbar'][aria-label='Fuel level']");
  const batteryGauge = card.querySelector("[data-battery-gauge]");
  const batteryFill = card.querySelector("[data-obd-battery-fill]");
  const batteryProgress = card.querySelector(
    "[role='progressbar'][aria-label='Battery voltage']",
  );

  function endpoint() {
    if (window.location.protocol === "file:") {
      return `http://127.0.0.1:${LIVE_URL_PORT}/api/obd`;
    }
    const hostname = window.location.hostname || "127.0.0.1";
    return `${window.location.protocol === "https:" ? "http" : "http"}://${hostname}:${LIVE_URL_PORT}/api/obd`;
  }

  function format(value, decimals = 0) {
    return typeof value === "number"
      ? value.toLocaleString(undefined, {
          maximumFractionDigits: decimals,
          minimumFractionDigits: decimals,
        })
      : "—";
  }

  function setField(name, value) {
    if (fields[name]) {
      fields[name].textContent = value;
    }
  }

  function runtime(value) {
    if (typeof value !== "number") return "—";
    const hours = Math.floor(value / 3600);
    const minutes = Math.floor((value % 3600) / 60);
    return `${hours}h ${String(minutes).padStart(2, "0")}m`;
  }

  function fuelSystem(value) {
    const states = {
      1: "Open: cold",
      2: "Closed loop",
      4: "Open: load",
      8: "Open: failure",
      16: "Closed: fault",
    };
    return states[value] || format(value);
  }

  function fuelType(value) {
    return ({
      0: "Not available",
      1: "Gasoline",
      2: "Methanol",
      3: "Ethanol",
      4: "Diesel",
      17: "Hybrid EV",
    })[value] || format(value);
  }

  function oxygenSensors(value) {
    if (typeof value !== "number") return "—";
    const locations = [
      [0x01, "B1S1"],
      [0x02, "B1S2"],
      [0x04, "B1S3"],
      [0x08, "B1S4"],
      [0x10, "B2S1"],
      [0x20, "B2S2"],
      [0x40, "B2S3"],
      [0x80, "B2S4"],
    ];
    return locations
      .filter(([mask]) => value & mask)
      .map(([, label]) => label)
      .join(", ") || "None reported";
  }

  function obdStandard(value) {
    return ({
      1: "OBD-II (CARB)",
      6: "EOBD",
      8: "EOBD/OBD-II",
      17: "Heavy-duty OBD",
    })[value] || format(value);
  }

  function monitorStatus(value) {
    if (typeof value !== "number") return "—";
    return `Raw ${value.toString(16).toUpperCase().padStart(8, "0")}`;
  }

  function render(snapshot) {
    const connected = snapshot.online && snapshot.truck_connected;
    card.dataset.state = connected ? "online" : "offline";
    state.textContent = connected ? "Live" : "Waiting";
    message.textContent = connected
      ? "Connected to truck CAN"
      : snapshot.message || "OBD-II bridge unavailable";
    const values = snapshot.values || {};
    fields.rpm.textContent = format(values.rpm);
    fields.speed.textContent = format(values.speed_mph);
    fields.coolant.textContent = typeof values.coolant_f === "number"
      ? format(values.coolant_f)
      : connected
        ? "N/A"
        : "—";
    fields.throttle.textContent = format(values.throttle_percent, 0);
    fields.fuel.textContent = format(values.fuel_percent, 0);
    if (
      typeof values.fuel_percent === "number"
      && Number.isFinite(values.fuel_percent)
    ) {
      const fuelPercent = Math.min(100, Math.max(0, values.fuel_percent));
      fuelFill?.style.setProperty("--fuel-level", `${fuelPercent}%`);
      fuelProgress?.setAttribute("aria-valuenow", String(Math.round(fuelPercent)));
      fuelProgress?.setAttribute(
        "aria-valuetext",
        `${Math.round(fuelPercent)} percent full`,
      );
      if (fuelGauge) {
        fuelGauge.dataset.level =
          fuelPercent <= 15 ? "low" : fuelPercent <= 30 ? "reserve" : "normal";
      }
    }
    fields.voltage.textContent = format(values.battery_v, 2);
    if (
      typeof values.battery_v === "number"
      && Number.isFinite(values.battery_v)
    ) {
      const voltage = Math.min(16, Math.max(10, values.battery_v));
      const voltagePercent = ((voltage - 10) / 6) * 100;
      batteryFill?.style.setProperty(
        "--battery-level",
        `${voltagePercent}%`,
      );
      batteryProgress?.setAttribute("aria-valuenow", String(values.battery_v));
      batteryProgress?.setAttribute(
        "aria-valuetext",
        `${values.battery_v.toFixed(2)} volts`,
      );
      if (batteryGauge) {
        batteryGauge.dataset.level =
          voltage < 12.0 ? "low" : voltage < 13.0 ? "normal" : "charging";
      }
    }
    fields.mil.textContent = snapshot.warnings?.mil
      ? `${snapshot.warnings.stored_dtc_count || 0} stored`
      : "Off";
    fields.vin.textContent = snapshot.vehicle?.vin || "Reading…";
    setField("engine-load", format(values.engine_load, 1));
    setField("timing", format(values.timing_advance_deg, 1));
    setField("fuel-trim-1", format(values.fuel_trim_1_short, 1));
    setField("fuel-trim-2", format(values.fuel_trim_2_short, 1));
    setField("fuel-trim-1-long", format(values.fuel_trim_1_long, 1));
    setField("fuel-trim-2-long", format(values.fuel_trim_2_long, 1));
    setField("fuel-air", format(values.commanded_equivalence_ratio, 3));
    setField("absolute-load", format(values.absolute_load_percent, 1));
    setField("accelerator-d-summary", format(values.accelerator_d_percent, 1));
    setField("accelerator-e", format(values.accelerator_e_percent, 1));
    setField("accelerator", format(values.accelerator_d_percent, 1));
    setField("throttle-b", format(values.throttle_b_percent, 1));
    setField("map", format(values.intake_kpa));
    setField("barometric", format(values.barometric_kpa));
    setField("egr", format(values.commanded_egr_percent, 1));
    setField("egr-error", format(values.egr_error_percent, 1));
    setField("evap", format(values.evap_purge_percent, 1));
    setField("catalyst-b1", format(values.catalyst_b1_s1_f, 0));
    setField("catalyst-b2", format(values.catalyst_b2_s1_f, 0));
    setField("runtime", runtime(values.runtime_seconds));
    setField(
      "distance-since-codes",
      format(values.distance_since_codes_mi, 0),
    );
    setField("fuel-system", fuelSystem(values.fuel_system));
    setField("fuel-type", fuelType(values.fuel_type));
    setField("warmups", format(values.warmups_since_codes, 0));
    setField(
      "distance-since-mil",
      format(values.distance_since_mil_mi, 0),
    );
    setField("oxygen-sensors", oxygenSensors(values.oxygen_sensors_present));
    setField(
      "oxygen-sensors-mode",
      typeof values.oxygen_sensors_present_mode === "number"
        ? values.oxygen_sensors_present_mode.toString(16).toUpperCase()
            .padStart(4, "0")
        : "—",
    );
    setField("oxygen-b1s2-voltage", format(
      values.oxygen_sensor_b1s2?.voltage,
      3,
    ));
    setField("oxygen-b1s2-trim", format(
      values.oxygen_sensor_b1s2?.trim,
      1,
    ));
    setField("air-fuel-b1", format(
      values.air_fuel_sensor_b1s1?.ratio,
      3,
    ));
    setField("air-fuel-b2", format(
      values.air_fuel_sensor_b2s1?.ratio,
      3,
    ));
    setField("air-fuel-b1-voltage", format(
      values.air_fuel_sensor_b1s1?.voltage,
      3,
    ));
    setField("air-fuel-b2-voltage", format(
      values.air_fuel_sensor_b2s1?.voltage,
      3,
    ));
    setField("fuel-trim-1-secondary", format(
      values.secondary_fuel_trim_1_short,
      1,
    ));
    setField("fuel-trim-2-secondary", format(
      values.secondary_fuel_trim_2_short,
      1,
    ));
    setField("fuel-trim-1-secondary-long", format(
      values.secondary_fuel_trim_1_long,
      1,
    ));
    setField("fuel-trim-2-secondary-long", format(
      values.secondary_fuel_trim_2_long,
      1,
    ));
    setField("obd-standard", obdStandard(values.obd_standard));
    setField("monitor-status", monitorStatus(values.monitor_status_raw));
    setField("monitor-extended", values.extended_monitor_status_raw || "—");
    setField("fuel-rail", format(values.fuel_rail_pressure_kpa, 0));
    setField("evap-pressure", format(values.evap_vapor_pressure_pa, 2));
    setField("calibration", snapshot.vehicle?.calibration_id || "Reading…");
    setField("cvn", snapshot.vehicle?.calibration_verification || "Reading…");
    for (const [name, value] of Object.entries({
      rpm: values.rpm,
      speed: values.speed_mph,
      coolant: values.coolant_f,
      throttle: values.throttle_percent,
      fuel: values.fuel_percent,
      voltage: values.battery_v,
    })) {
      if (meters[name] && typeof value === "number") {
        meters[name].value = value;
      }
    }
    timestamp.textContent = snapshot.updated_at
      ? `Updated ${new Date(snapshot.updated_at * 1000).toLocaleTimeString([], {
          hour: "numeric",
          minute: "2-digit",
          second: "2-digit",
        })}`
      : "No sample yet";
  }

  async function refresh() {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 1500);
    try {
      const response = await fetch(endpoint(), {
        cache: "no-store",
        headers: { Accept: "application/json" },
        signal: controller.signal,
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      render(await response.json());
    } catch {
      render({
        online: false,
        truck_connected: false,
        message: "Start the local OBD-II telemetry service",
      });
    } finally {
      window.clearTimeout(timeout);
      window.setTimeout(refresh, REFRESH_MS);
    }
  }

  refresh();
}
