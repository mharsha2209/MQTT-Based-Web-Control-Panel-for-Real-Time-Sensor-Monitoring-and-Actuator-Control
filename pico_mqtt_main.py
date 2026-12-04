"""
B1 -- Web Control Panel: Pico W-side firmware (MicroPython, MQTT edition)
------------------------------------------------------------------------
Runs on the Raspberry Pi Pico W. Reads the onboard DHT11 sensor and the
three buttons, drives the relay, buzzer, servo, and RGB LEDs, mirrors
current status on the onboard 1.8" TFT, and talks to the Nano 33 IoT
over MQTT (via a shared broker) instead of UART.

>>> ONE-TIME SETUP: install the umqtt.simple library <<<
This is NOT built into MicroPython by default. Easiest way, with the
Pico W connected to WiFi:
    1. In Thonny: Tools > Manage packages > search "micropython-umqtt.simple"
       > Install.
  OR, run this once from the Thonny Shell (REPL) after WiFi connects:
    >>> import mip
    >>> mip.install("umqtt.simple")
Either way, this creates /lib/umqtt/simple.py on the Pico.

>>> TFT LIBRARY (same as before, optional) <<<
Needs Joy-IT's ST7735.py + lcd_gfx.py + font5x7.fnt, see:
  https://joy-it.net/files/files/Produkte/RB-P-XPLR/RB-P-XPLR_Examples-and-libraries.zip
Firmware runs fine without it -- just skips the display.

>>> WiFi + MQTT CONFIG <<<
Fill in WIFI_SSID / WIFI_PASSWORD below. Broker defaults to the public
test.mosquitto.org (no account needed, good for coursework demos).
TOPIC_BASE should be made unique (e.g. include your name/team) since
this broker is shared by everyone.

MQTT topics
-----------
<TOPIC_BASE>/cmd     Nano -> Pico, plain text command per message:
                     RELAY_ON / RELAY_OFF / BUZZER_ON / BUZZER_OFF /
                     SERVO_ON / SERVO_OFF / LED_ON / LED_OFF
<TOPIC_BASE>/state   Pico -> Nano, retained JSON, once per second:
                     {"temp":23.4,"humidity":41.0,"btn1":0,"btn2":1,
                      "btn3":0,"relay":0,"buzzer":0,"servo":0,"led":0}
<TOPIC_BASE>/status  Pico's own online/offline beacon (retained, with
                     LWT so the broker marks it "offline" automatically
                     if the Pico drops off the network ungracefully).
------------------------------------------------------------------------
"""
import machine
import network
import utime
import ujson as json
import dht
from umqtt.simple import MQTTClient

# ---------------- WiFi / MQTT CONFIG ----------------
WIFI_SSID     = "WLAN2"
WIFI_PASSWORD = "32516285996526585712"

MQTT_BROKER = "test.mosquitto.org"
MQTT_PORT   = 1883

# Make this unique! e.g. "iem/xplorer/yourname_b1" -- test.mosquitto.org
# is a shared public broker, so a generic prefix will collide with
# other teams' traffic.
TOPIC_BASE = "iem/xplorer/CHANGE_ME_b1"

CMD_TOPIC    = TOPIC_BASE + "/cmd"
STATE_TOPIC  = TOPIC_BASE + "/state"
STATUS_TOPIC = TOPIC_BASE + "/status"
# ------------------------------------------------------

# ---------------- PIN CONFIG (per RB-P-XPLR manual, confirmed 2026-07) ----
DHT_PIN     = 0
BUTTON_PINS = {"btn1": 10, "btn2": 11, "btn3": 14}
RELAY_PIN   = 28
BUZZER_PIN  = 27

RELAY_ACTIVE_LOW = False  # flip if the relay never clicks despite "received" logs

# 1.8" TFT (ST7735), per RB-P-XPLR manual sec. 4.4
TFT_CS_PIN   = 17
TFT_DC_PIN   = 3
TFT_RES_PIN  = 6
TFT_BL_PIN   = 2
TFT_SCK_PIN  = 18
TFT_MOSI_PIN = 19
TFT_MISO_PIN = 16

# Servo header 1 and the 4x onboard RGB LEDs (WS2812/NeoPixel), per manual
SERVO_PIN = 7
LED_PIN   = 1
LED_COUNT = 4
# ---------------------------------------------------------------------------

# ---------------- Peripherals (unchanged from the UART version) ----------
sensor = dht.DHT11(machine.Pin(DHT_PIN))

buttons = {name: machine.Pin(pin, machine.Pin.IN, machine.Pin.PULL_UP)
           for name, pin in BUTTON_PINS.items()}

relay = machine.Pin(RELAY_PIN, machine.Pin.OUT)

BUZZER_FREQ_HZ = 1000
buzzer = machine.PWM(machine.Pin(BUZZER_PIN))
buzzer.freq(BUZZER_FREQ_HZ)
buzzer.duty_u16(0)


def relay_write(on):
    if RELAY_ACTIVE_LOW:
        relay.value(0 if on else 1)
    else:
        relay.value(1 if on else 0)


def buzzer_write(on):
    buzzer.duty_u16(1000 if on else 0)


servo = machine.PWM(machine.Pin(SERVO_PIN))
servo.freq(50)
SERVO_DEG0_NS   = 500000
SERVO_DEG180_NS = 2500000


def servo_write(open_):
    servo.duty_ns(SERVO_DEG180_NS if open_ else SERVO_DEG0_NS)


try:
    import neopixel
    leds = neopixel.NeoPixel(machine.Pin(LED_PIN, machine.Pin.OUT), LED_COUNT)
    HAS_LEDS = True
except ImportError:
    leds = None
    HAS_LEDS = False
    print("neopixel module not found -- LED commands will be ignored.")


def led_write(on):
    if not HAS_LEDS:
        return
    color = (255, 255, 255) if on else (0, 0, 0)
    for i in range(LED_COUNT):
        leds[i] = color
    leds.write()


relay_write(False)
buzzer_write(False)
servo_write(False)
led_write(False)

relay_state = False
buzzer_state = False
servo_state = False
led_state = False

# --- TFT setup (optional) ---
lcd = None
try:
    import ST7735
    tft_spi = machine.SPI(
        0, baudrate=8000000, polarity=0, phase=0,
        sck=machine.Pin(TFT_SCK_PIN),
        mosi=machine.Pin(TFT_MOSI_PIN),
        miso=machine.Pin(TFT_MISO_PIN),
    )
    lcd = ST7735.ST7735(tft_spi, rst=TFT_RES_PIN, ce=TFT_CS_PIN, dc=TFT_DC_PIN)
    tft_backlight = machine.Pin(TFT_BL_PIN, machine.Pin.OUT)
    tft_backlight.high()
    lcd.reset()
    lcd.begin()
    COLOR_BG   = lcd.rgb_to_565(0, 0, 0)
    COLOR_TEXT = lcd.rgb_to_565(255, 255, 255)
    COLOR_ON   = lcd.rgb_to_565(0, 200, 0)
    COLOR_OFF  = lcd.rgb_to_565(200, 0, 0)
    print("TFT ready.")
except ImportError:
    print("TFT library not found -- skipping display.")
except Exception as e:
    print("TFT init failed:", e)


def draw_status(temp, humidity, btns, relay_on, buzzer_on, servo_on, led_on, mqtt_ok):
    if lcd is None:
        return
    lcd.fill_screen(COLOR_BG)
    lcd.p_string(4, 4, "CONTROL PANEL")
    temp_str = "--" if temp is None else "{}C".format(temp)
    hum_str  = "--" if humidity is None else "{}%".format(humidity)
    lcd.p_string(4, 20, "Temp: {}".format(temp_str))
    lcd.p_string(4, 32, "Hum:  {}".format(hum_str))
    lcd.p_string(4, 48, "B1:{} B2:{} B3:{}".format(btns["btn1"], btns["btn2"], btns["btn3"]))
    lcd.p_string(4, 64, "Relay:")
    lcd.draw_block(60, 64, 40, 12, COLOR_ON if relay_on else COLOR_OFF)
    lcd.p_string(4, 80, "Buzzer:")
    lcd.draw_block(60, 80, 40, 12, COLOR_ON if buzzer_on else COLOR_OFF)
    lcd.p_string(4, 96, "Servo:")
    lcd.draw_block(60, 96, 40, 12, COLOR_ON if servo_on else COLOR_OFF)
    lcd.p_string(4, 112, "LED:")
    lcd.draw_block(60, 112, 40, 12, COLOR_ON if led_on else COLOR_OFF)
    lcd.p_string(4, 128, "MQTT:")
    lcd.draw_block(60, 128, 40, 12, COLOR_ON if mqtt_ok else COLOR_OFF)


last_dht_read = {"temp": None, "humidity": None}


def read_dht():
    global last_dht_read
    try:
        sensor.measure()
        last_dht_read["temp"] = sensor.temperature()
        last_dht_read["humidity"] = sensor.humidity()
    except OSError:
        pass
    return last_dht_read["temp"], last_dht_read["humidity"]


def read_buttons():
    return {name: 0 if pin.value() else 1 for name, pin in buttons.items()}


# ---------------- WiFi ----------------
def wifi_connect():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("Connecting to WiFi...")
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        t0 = utime.ticks_ms()
        while not wlan.isconnected():
            if utime.ticks_diff(utime.ticks_ms(), t0) > 20000:
                raise RuntimeError("WiFi connect timed out")
            utime.sleep_ms(200)
    print("WiFi connected:", wlan.ifconfig()[0])
    return wlan


# ---------------- MQTT ----------------
def mqtt_callback(topic, msg):
    global relay_state, buzzer_state, servo_state, led_state
    cmd = msg.decode("utf-8").strip()
    print("Received command:", cmd)
    if cmd == "RELAY_ON":
        relay_write(True); relay_state = True
    elif cmd == "RELAY_OFF":
        relay_write(False); relay_state = False
    elif cmd == "BUZZER_ON":
        buzzer_write(True); buzzer_state = True
    elif cmd == "BUZZER_OFF":
        buzzer_write(False); buzzer_state = False
    elif cmd == "SERVO_ON":
        servo_write(True); servo_state = True
    elif cmd == "SERVO_OFF":
        servo_write(False); servo_state = False
    elif cmd == "LED_ON":
        led_write(True); led_state = True
    elif cmd == "LED_OFF":
        led_write(False); led_state = False
    else:
        print("Unknown command, ignored:", cmd)


def mqtt_connect():
    client_id = "picow-" + machine.unique_id().hex()
    client = MQTTClient(client_id, MQTT_BROKER, port=MQTT_PORT, keepalive=30)
    client.set_last_will(STATUS_TOPIC, b"offline", retain=True, qos=0)
    client.set_callback(mqtt_callback)
    client.connect()
    client.publish(STATUS_TOPIC, b"online", retain=True)
    client.subscribe(CMD_TOPIC)
    print("MQTT connected to {}, subscribed to {}".format(MQTT_BROKER, CMD_TOPIC))
    return client


wifi_connect()
mqtt = mqtt_connect()
mqtt_ok = True

last_state_publish = utime.ticks_ms()
last_ping = utime.ticks_ms()
STATE_INTERVAL_MS = 1000
PING_INTERVAL_MS = 20000

print("Pico W control-panel firmware running (MQTT mode).")

while True:
    now = utime.ticks_ms()

    # --- process any incoming MQTT commands (non-blocking) ---
    try:
        mqtt.check_msg()
        mqtt_ok = True
    except OSError as e:
        print("MQTT error, reconnecting:", e)
        mqtt_ok = False
        try:
            mqtt.disconnect()
        except Exception:
            pass
        utime.sleep_ms(1000)
        try:
            mqtt = mqtt_connect()
            mqtt_ok = True
        except Exception as e2:
            print("Reconnect failed:", e2)
            utime.sleep_ms(2000)

    # --- keepalive ping ---
    if mqtt_ok and utime.ticks_diff(now, last_ping) >= PING_INTERVAL_MS:
        last_ping = now
        try:
            mqtt.ping()
        except OSError:
            mqtt_ok = False

    # --- periodic state publish + TFT update ---
    if utime.ticks_diff(now, last_state_publish) >= STATE_INTERVAL_MS:
        last_state_publish = now
        temp, humidity = read_dht()
        btns = read_buttons()
        payload = {
            "temp": temp,
            "humidity": humidity,
            "btn1": btns["btn1"],
            "btn2": btns["btn2"],
            "btn3": btns["btn3"],
            "relay": 1 if relay_state else 0,
            "buzzer": 1 if buzzer_state else 0,
            "servo": 1 if servo_state else 0,
            "led": 1 if led_state else 0,
        }
        if mqtt_ok:
            try:
                mqtt.publish(STATE_TOPIC, json.dumps(payload), retain=True)
            except OSError:
                mqtt_ok = False
        draw_status(temp, humidity, btns, relay_state, buzzer_state,
                    servo_state, led_state, mqtt_ok)

    utime.sleep_ms(50)
