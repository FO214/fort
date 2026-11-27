// FortIRL blaster: two magnetic switches in, Bluetooth Low Energy out.
//
// The board is a Bluetooth peripheral, powered from the phone's USB-C port.
// It tells the app when the trigger is pulled and when the magazine is
// slapped up, and the app can pulse an LED and a rumble motor in return.
// There is no Wi-Fi and no server in this. The wire contract is
// docs/protocols.md, section 1.
//
// Everything that can be decided without hardware (debounce, packets,
// commands, what the LED should be doing) is in include/gun_core.h and is
// tested on a PC. This file only joins that core to the pins and the radio.
#include <Arduino.h>
#include <NimBLEDevice.h>
#include <esp_mac.h>

#include <atomic>

#if __has_include("config.h")
#include "config.h"  // optional overrides, see config.example.h
#endif
#include "gun_core.h"

// The firmware version, written in this one place. The app reads it from the
// Device Information service.
#define FIRMWARE_VERSION "2.0.0"
#define MODEL_NUMBER "FortIRL blaster"

#ifndef PIN_TRIGGER
#define PIN_TRIGGER 4  // output of the Hall switch at the trigger
#endif
#ifndef PIN_RELOAD
#define PIN_RELOAD 5  // output of the Hall switch above the magazine
#endif
#ifndef PIN_LED
#define PIN_LED 6  // optional LED, lit when the pin is high. -1: not fitted
#endif
#ifndef PIN_RUMBLE
#define PIN_RUMBLE 7  // optional motor driver, on when the pin is high. -1: not fitted
#endif
#ifndef DEBOUNCE_MS
#define DEBOUNCE_MS 25
#endif
#ifndef NAME_PREFIX
#define NAME_PREFIX "FortIRL-"
#endif
static_assert(sizeof(NAME_PREFIX) - 1 + 4 <= gun::kNameMaxLength,
              "NAME_PREFIX is too long: with its four hex digits the name must fit in 29 characters");
#ifndef LED_STATUS_BRIGHTNESS
#define LED_STATUS_BRIGHTNESS 40  // out of 255: how bright the LED is as a status light
#endif

// A notification waits for the next connection event, so the connection
// interval is the largest delay left between the trigger and the shot. The
// phone decides it; the gun can only ask. Units of 1.25 ms.
static const uint16_t kIntervalMin = 6;    // 7.5 ms
static const uint16_t kIntervalMax = 12;   // 15 ms
static const uint16_t kLinkTimeout = 300;  // units of 10 ms: after 3 s of silence the link counts as lost

static const uint32_t kStatusEveryMs = 5000;

static gun::GunCore blaster(DEBOUNCE_MS);  // every decision is made in here, see gun_core.h
static char gunName[gun::kNameSize];
static NimBLEServer* bleServer = nullptr;
static NimBLECharacteristic* eventsCharacteristic = nullptr;

// ---- Notes from the Bluetooth task ------------------------------------------
//
// The Bluetooth library calls back on its own task. The core is not safe to
// use from two tasks, so the callbacks do not touch it. They leave a note
// here, and loop() acts on it within a millisecond.

struct CommandNote {
  uint8_t bytes[gun::kCommandSize];
  uint8_t length;
};
static QueueHandle_t commandNotes = nullptr;
static std::atomic<bool> phoneSubscribed{false};

class ServerEvents : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer* server, NimBLEConnInfo& phone) override {
    server->updateConnParams(phone.getConnHandle(), kIntervalMin, kIntervalMax, 0, kLinkTimeout);
    Serial.printf("ble: connected to %s\n", phone.getAddress().toString().c_str());
  }

  void onDisconnect(NimBLEServer*, NimBLEConnInfo&, int reason) override {
    NimBLEDevice::startAdvertising();  // or the phone could never find the gun again
    Serial.printf("ble: disconnected (reason %d), advertising again\n", reason);
  }
};

class EventsCallbacks : public NimBLECharacteristicCallbacks {
  void onSubscribe(NimBLECharacteristic*, NimBLEConnInfo&, uint16_t subscription) override {
    if (subscription & 1) phoneSubscribed = true;  // bit 0: notifications were switched on
  }
};

class CommandCallbacks : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* characteristic, NimBLEConnInfo&) override {
    NimBLEAttValue written = characteristic->getValue();
    CommandNote note = {};
    size_t length = written.size();
    if (length > sizeof note.bytes) length = sizeof note.bytes;  // the core reads two bytes at most
    memcpy(note.bytes, written.data(), length);
    note.length = uint8_t(length);
    xQueueSend(commandNotes, &note, 0);  // never wait here: if loop() is eight commands behind, drop this one
  }
};

// ---- Pins ----------------------------------------------------------------------

// The Hall switches pull their output low while the magnet is near.
static bool magnetAt(int pin) {
  return digitalRead(pin) == LOW;
}

static void showOutputs() {
  static int ledDuty = -1;  // what each pin was last set to. -1: not set yet
  static int rumbleLevel = -1;

  int duty = 0;
  if (blaster.led() == gun::Led::Full) duty = 255;
  if (blaster.led() == gun::Led::Dim) duty = LED_STATUS_BRIGHTNESS;
  if (PIN_LED >= 0 && duty != ledDuty) {
    analogWrite(PIN_LED, duty);  // only on a change: no need to set the PWM up a thousand times a second
    ledDuty = duty;
  }

  int level = blaster.rumble() ? HIGH : LOW;
  if (PIN_RUMBLE >= 0 && level != rumbleLevel) {
    digitalWrite(PIN_RUMBLE, level);
    rumbleLevel = level;
  }
}

// ---- Bluetooth -------------------------------------------------------------------

static void sendPacket(const gun::EventPacket& packet) {
  eventsCharacteristic->setValue(packet.bytes, sizeof packet.bytes);  // kept, so a read returns the latest packet
  eventsCharacteristic->notify();  // reaches the phone only if it has subscribed
}

// A read-only text value. The length is passed so that no closing zero is sent.
static void addText(NimBLEService* service, const char* uuid, const char* text) {
  service->createCharacteristic(uuid, NIMBLE_PROPERTY::READ)->setValue((const uint8_t*)text, strlen(text));
}

static void startBluetooth() {
  // The name ends in the last two bytes of the board's Bluetooth address,
  // which are fixed at the factory, so each gun keeps its name for life.
  uint8_t address[6];
  esp_read_mac(address, ESP_MAC_BT);
  gun::formatName(gunName, sizeof gunName, NAME_PREFIX, address[4], address[5]);

  NimBLEDevice::init(gunName);
  bleServer = NimBLEDevice::createServer();
  bleServer->setCallbacks(new ServerEvents());

  NimBLEService* gunService = bleServer->createService(gun::kServiceUuid);
  eventsCharacteristic =
      gunService->createCharacteristic(gun::kEventsUuid, NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::NOTIFY);
  eventsCharacteristic->setCallbacks(new EventsCallbacks());
  eventsCharacteristic->setValue(blaster.latestPacket().bytes, gun::kEventSize);
  NimBLECharacteristic* commandCharacteristic =
      gunService->createCharacteristic(gun::kCommandUuid, NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR);
  commandCharacteristic->setCallbacks(new CommandCallbacks());
  gunService->start();

  NimBLEService* deviceInformation = bleServer->createService("180A");
  addText(deviceInformation, "2A24", MODEL_NUMBER);      // model number
  addText(deviceInformation, "2A26", FIRMWARE_VERSION);  // firmware revision
  deviceInformation->start();

  // The service UUID goes in the advertisement itself, so the app can filter
  // on it while scanning. A 128-bit UUID leaves no room there for the name
  // (31 bytes in all), so the name travels in the scan response. The scan
  // response is switched on first so the library has somewhere to put the
  // name, and the UUID is added before the name so that it is the UUID that
  // gets the room in the advertisement.
  NimBLEAdvertising* advertising = NimBLEDevice::getAdvertising();
  advertising->enableScanResponse(true);
  advertising->addServiceUUID(gunService->getUUID());
  advertising->setName(gunName);
  advertising->start();
}

// Runs on every pass of loop(). Every five seconds it prints one line and
// looks after the link.
static void watchLink(bool connected, uint32_t now) {
  static bool wasConnected = false;
  static uint32_t lastLookAt = 0;
  static uint8_t asksLeft = 0;

  if (connected != wasConnected) {
    // Start the five seconds again. The first look at a new connection then
    // comes after the request made in onConnect has had time to be answered.
    wasConnected = connected;
    lastLookAt = now;
    asksLeft = 2;
    return;
  }
  if (now - lastLookAt < kStatusEveryMs) return;
  lastLookAt = now;

  if (!connected) {
    // Advertising is started again in onDisconnect. This is the safety net
    // in case that start failed: a gun that stops advertising is a dead gun.
    NimBLEAdvertising* advertising = NimBLEDevice::getAdvertising();
    if (!advertising->isAdvertising()) advertising->start();
    Serial.printf("status: waiting for a phone as %s\n", gunName);
    return;
  }

  NimBLEConnInfo phone = bleServer->getPeerInfo(0);
  unsigned hundredths = phone.getConnInterval() * 125u;  // 1.25 ms units, as hundredths of a millisecond
  Serial.printf("status: connected, interval %u.%02u ms\n", hundredths / 100, hundredths % 100);

  if (phone.getConnInterval() > kIntervalMax && asksLeft > 0) {
    // The phone is not using the short interval. An iPhone may turn down a
    // request whose minimum is under 15 ms, and an Android phone may go back
    // to its own slower setting once it has read the services. Exactly
    // 15 ms is inside what both allow, so ask for that, twice at most.
    asksLeft--;
    bleServer->updateConnParams(phone.getConnHandle(), kIntervalMax, kIntervalMax, 0, kLinkTimeout);
    Serial.println("ble: asking again for a 15 ms interval");
  }
}

static void logCommand(gun::Command what, uint8_t argument) {
  switch (what) {
    case gun::Command::Pulse:
      Serial.printf("command: pulse %u ms\n", unsigned(argument * gun::kPulseUnitMs));
      break;
    case gun::Command::SetDebounce:
      Serial.printf("command: debounce %u ms\n", unsigned(blaster.debounceMs()));
      break;
    case gun::Command::Identify:
      Serial.println("command: identify");
      break;
    case gun::Command::Ignored:
      Serial.println("command: ignored");
      break;
  }
}

// ---- Arduino ---------------------------------------------------------------------

void setup() {
  // The motor first, so it stays off through the rest of start-up.
  if (PIN_RUMBLE >= 0) {
    pinMode(PIN_RUMBLE, OUTPUT);
    digitalWrite(PIN_RUMBLE, LOW);
  }
  pinMode(PIN_TRIGGER, INPUT_PULLUP);
  pinMode(PIN_RELOAD, INPUT_PULLUP);

  // 80 MHz is the slowest clock the radio works with and plenty for two
  // switches. It keeps the board cool and the draw on the phone's battery low.
  setCpuFrequencyMhz(80);

  Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  // The log must never hold up the trigger. The USB host here is a phone,
  // which does not read the serial port, and without this a full log buffer
  // would block each print.
  Serial.setTxTimeoutMs(0);
#endif

  commandNotes = xQueueCreate(8, sizeof(CommandNote));
  blaster.begin(magnetAt(PIN_TRIGGER), magnetAt(PIN_RELOAD), millis());
  showOutputs();
  startBluetooth();
  Serial.printf("FortIRL blaster %s, advertising as %s\n", FIRMWARE_VERSION, gunName);
}

void loop() {
  uint32_t now = millis();

  // The trigger path comes first and is kept short: read, decide, send.
  // Nothing sits between the switch and the radio, not even the log line.
  const gun::EventPacket* packet = blaster.update(magnetAt(PIN_TRIGGER), magnetAt(PIN_RELOAD), now);
  if (packet != nullptr) {
    sendPacket(*packet);
    Serial.printf("event %u: trigger %s, magazine %s\n", unsigned(packet->sequence()),
                  (packet->state() & gun::kTriggerBit) ? "pulled" : "released",
                  (packet->state() & gun::kReloadBit) ? "up" : "down");
  }

  // A phone has just subscribed: tell it where things stand. The report goes
  // out one pass after the note is seen, not in the same pass. On a two-core
  // chip loop() can see the note while the Bluetooth task is still inside
  // its subscribe handler, and a notification sent that early may find no
  // subscriber.
  static bool reportThisPass = false;
  if (reportThisPass) {
    sendPacket(blaster.stateReport(now));
    Serial.println("ble: phone subscribed, state report sent");
  }
  reportThisPass = phoneSubscribed.exchange(false);

  CommandNote note;
  while (xQueueReceive(commandNotes, &note, 0) == pdTRUE) {
    logCommand(blaster.handleCommand(note.bytes, note.length, now), note.bytes[1]);
  }

  bool connected = bleServer->getConnectedCount() > 0;
  blaster.setConnected(connected);  // only the status light cares; it follows on the next pass
  showOutputs();
  watchLink(connected, now);

  delay(1);  // lets the processor idle; the switches are still read a thousand times a second
}
