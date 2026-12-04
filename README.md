●	The Pico W samples the DHT11 sensor and the three buttons once per second, and publishes a single retained JSON telemetry message to <topic>/state.
●	The Pico W publishes a retained online/offline presence beacon to <topic>/status, backed by an MQTT Last Will and Testament so the broker automatically marks the device offline if it disconnects ungracefully.
●	The browser periodically polls the Nano 33 IoT's built-in HTTP server (GET /api/state), which returns the most recently received MQTT telemetry payload as JSON, augmented with the Pico's presence status.
●	User actions in the browser (button clicks) trigger GET /api/cmd?c=<COMMAND> requests to the Nano, which republishes the command as an MQTT message on <topic>/cmd.
●	The Pico W's MQTT callback receives the command, updates the relevant actuator and internal state, and immediately redraws the onboard TFT so the physical device reflects the change without waiting for the next telemetry tick.

# B5 — Fail-Safe Remote Control over a Flaky Network

Core deliverable: with the chaos proxy set to high loss, ALL_OFF/ALARM still
provably executes (via retries) or the device fails itself safe — and
delivery rate + latency are quantified with hardening on vs. off.

## Architecture

```
controller.py                 chaos_proxy.py                  Nano 33 IoT              Pico W
(your PC/laptop)               (broker-side host)              (device)                (actuators)

  publish -----> xplorer/cmd_raw --> [drop/jitter/dup/reorder] --> xplorer/cmd
                                                                        |
                                                                    subscribes,
                                                                dedups by seq,
                                                              forwards over UART -----> ALL_OFF / ALARM
                                                                        |                    |
  <----------------------------- xplorer/ack <---------------- publishes ack <----- UART ACK back
                                                                        |
                                                              xplorer/hb (1 Hz) + LWT on xplorer/status
```

Your existing HTTP web panel keeps working exactly as before, unchanged —
it's a separate, direct/manual path that bypasses MQTT and the chaos proxy
entirely. The MQTT path is the new fail-safe remote-control story.

## Protocol

- `xplorer/cmd_raw` — controller publishes `{token, seq, cmd, ts}` here.
  `cmd` is one of `ALL_OFF`, `ALARM`, `RESUME`. Retried (same token+seq)
  until a matching ack comes back.
- `xplorer/cmd` — what the device actually subscribes to. This is the
  chaos proxy's degraded republish of `cmd_raw`.
- `xplorer/ack` — device publishes `{token, seq}` once it executes (or
  recognises as an already-handled duplicate/stale message).
- `xplorer/hb` — device publishes `{seq, ts}` once a second.
- `xplorer/status` — retained `"online"`/`"offline"`; `"offline"` is set
  automatically by the broker via Last-Will-and-Testament if the device
  drops off the network without a clean disconnect.

## Setup

1. **Broker**: follow `broker_setup.md` (Mosquitto). Note its LAN IP.
2. **Python deps** (on whichever machine runs the proxy/controller):
   ```bash
   pip install paho-mqtt --break-system-packages
   ```
3. **Arduino libraries** (Library Manager): `WiFiNINA` (already installed),
   `ArduinoMqttClient`, `Arduino_JSON`.
4. In `nano33iot_mqtt_bridge.ino`, set `MQTT_HOST` to the broker's LAN IP,
   then flash it to the Nano 33 IoT. `main.py` on the Pico needs **no
   changes** — it already implements `ALL_OFF` and `ALARM` and already
   ACKs over UART, which the Arduino sketch reuses as-is.

## Running the demo

Three terminals (all pointed at the broker's IP):

**Terminal 1 — chaos proxy, dialed up to "terrible":**
```bash
python3 chaos_proxy.py --host 192.168.1.50 --loss 50 --jitter-ms 500 --dup 10 --reorder-window-ms 300
```

**Terminal 2 — watch everything on the broker (optional but useful):**
```bash
mosquitto_sub -h 192.168.1.50 -t 'xplorer/#' -v
```

**Terminal 3 — send the command and log results:**
```bash
# hardening ON (default): ack-with-retry
python3 controller.py --host 192.168.1.50 --cmd ALL_OFF --repeat 20 --csv hardened.csv

# hardening OFF: single-shot, no retry -- the baseline to compare against
python3 controller.py --host 192.168.1.50 --cmd ALL_OFF --repeat 20 --no-retry --csv baseline.csv
```

Each run prints a per-attempt log plus a summary:
```
Delivery rate: 20/20 (100%)  hardening=ON
Avg latency on successful attempts: 612ms (min 210ms, max 1840ms)
```
vs. something like:
```
Delivery rate: 9/20 (45%)  hardening=OFF
```
at 50% loss — retry-with-ack should get delivery back up near 100% (each
missed attempt just costs latency, not a lost command), while the no-retry
baseline directly reflects the raw loss rate.

**Watchdog fail-safe:** set `--loss 100` for a stretch (or just stop the
proxy) and don't send anything for `SAFE_TIMEOUT_MS` (8s by default) — the
Nano's serial console will print `WATCHDOG: self-safing, reason=no valid
cmd for SAFE_TIMEOUT_MS` and it'll push `ALL_OFF` to the Pico on its own,
even with zero commands getting through.

## Tuning knobs

- `SAFE_TIMEOUT_MS` in the `.ino` — how long with no valid command before
  the device self-safes.
- `--loss / --jitter-ms / --dup / --reorder-window-ms` on `chaos_proxy.py`
  — dial the link from perfect (all zero) to terrible.
- `max_retries` / `base_timeout` / `timeout_growth` in `controller.py` —
  retry budget and backoff curve.

## Stretch ideas (not built yet)

- QoS 0 vs 1 vs 2 comparison: rerun the same loss/jitter sweep with
  `qos=1`/`qos=2` in both `chaos_proxy.py`'s publish calls and
  `controller.py`'s, and compare delivery rate/latency against the
  QoS-0 + application-level ACK approach used here.
- Automated report: loop `controller.py` across a matrix of `--loss`
  values, collect the CSVs, and plot delivery-rate-vs-loss and
  latency-vs-loss with matplotlib.
