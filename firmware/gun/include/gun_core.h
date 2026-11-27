// The part of the blaster that needs no hardware.
//
// main.cpp reads two pins and a clock and passes them in. This file decides
// what to tell the phone and what the LED and the rumble motor should be
// doing. It includes nothing from Arduino or Bluetooth, so it builds and is
// tested on a PC: see test/run_host_tests.sh.
//
// The wire format is fixed by docs/protocols.md, section 1. If this file and
// that document differ, one of them is wrong.
//
// Nothing in here is safe to call from two tasks at once. main.cpp calls it
// from loop() only.
//
// The tests build this as C++17. It also keeps to what C++11 allows, because
// that is what the Arduino core for the ESP32 (version 2) compiles with.
//
// Constants here are written kLikeThis, not IN_CAPITALS. On the board this
// file is read after the Arduino and C library headers, which define
// hundreds of capital-letter macros (NAME_MAX is one), and a macro with the
// same name as a constant would quietly rewrite it.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace gun {

// ---- The contract with the app ---------------------------------------------

constexpr char kServiceUuid[] = "7e1a0001-5c0f-4b6e-9a3d-f0271b1c0de0";
constexpr char kEventsUuid[] = "7e1a0002-5c0f-4b6e-9a3d-f0271b1c0de0";   // notify, read
constexpr char kCommandUuid[] = "7e1a0003-5c0f-4b6e-9a3d-f0271b1c0de0";  // write, write without response

constexpr uint8_t kProtocolVersion = 1;

// Bits of the "state now" and "what changed" bytes.
constexpr uint8_t kTriggerBit = 0x01;  // trigger pulled
constexpr uint8_t kReloadBit = 0x02;   // magazine up

constexpr size_t kEventSize = 8;
constexpr size_t kCommandSize = 2;

constexpr uint8_t kCmdPulse = 0x01;        // byte 1: length in units of 10 ms
constexpr uint8_t kCmdSetDebounce = 0x02;  // byte 1: milliseconds, 5 to 100
constexpr uint8_t kCmdIdentify = 0x03;     // byte 1: ignored

constexpr uint32_t kDebounceDefaultMs = 25;
constexpr uint32_t kDebounceMinMs = 5;
constexpr uint32_t kDebounceMaxMs = 100;
constexpr uint32_t kPulseUnitMs = 10;
constexpr uint32_t kIdentifyMs = 2000;

// ---- Choices that are ours, not the protocol's -------------------------------

// Identify: 100 ms on, 100 ms off, so ten flashes in the two seconds.
constexpr uint32_t kIdentifyFlashMs = 100;

// Waiting for a phone: lit for about half a second in every two. Both numbers
// are powers of two so the pattern runs straight through the moment the
// 32-bit millisecond clock wraps. Mostly dark on purpose: the sensor test
// (LED on while a magnet is near) has to stand out against it.
constexpr uint32_t kWaitingPeriodMs = 2048;
constexpr uint32_t kWaitingLitMs = 512;

// An advertising packet holds 31 bytes and a name costs two on top of its
// letters, so 29 characters is the longest name that can be advertised whole.
constexpr size_t kNameMaxLength = 29;
constexpr size_t kNameSize = kNameMaxLength + 1;  // a buffer for it, with the closing zero

// ---- Small helpers -----------------------------------------------------------

inline uint32_t clampDebounce(uint32_t ms) {
  if (ms < kDebounceMinMs) return kDebounceMinMs;
  if (ms > kDebounceMaxMs) return kDebounceMaxMs;
  return ms;
}

// Builds the advertised name: the prefix, then the last two bytes of the
// board's Bluetooth address in upper-case hex, for example "FortIRL-3FA2".
// Returns false, and writes an empty string, if it does not fit.
inline bool formatName(char* out, size_t outSize, const char* prefix, uint8_t secondLastByte, uint8_t lastByte) {
  static const char digits[] = "0123456789ABCDEF";
  if (out == nullptr || outSize == 0) return false;
  size_t n = 0;
  while (prefix != nullptr && prefix[n] != '\0') n++;
  if (n + 4 + 1 > outSize) {
    out[0] = '\0';
    return false;
  }
  for (size_t i = 0; i < n; i++) out[i] = prefix[i];
  out[n + 0] = digits[secondLastByte >> 4];
  out[n + 1] = digits[secondLastByte & 0x0F];
  out[n + 2] = digits[lastByte >> 4];
  out[n + 3] = digits[lastByte & 0x0F];
  out[n + 4] = '\0';
  return true;
}

// A stretch of time that starts now and ends by itself.
//
// The millisecond clock is 32 bits and wraps to zero after 49.7 days. Two
// things keep that from mattering. Elapsed time is an unsigned subtraction,
// which gives the right answer across one wrap. And once the stretch is seen
// to be over, that is remembered as a flag: the start time is never compared
// again, so it cannot seem to be "just now" a second time, 49.7 days later.
class Countdown {
 public:
  void start(uint32_t nowMs, uint32_t lengthMs) {
    startedAt_ = nowMs;
    lengthMs_ = lengthMs;
    running_ = lengthMs > 0;
  }
  void stop() { running_ = false; }

  // Brings the countdown up to date and says whether it is still running.
  bool running(uint32_t nowMs) {
    if (running_ && elapsed(nowMs) >= lengthMs_) running_ = false;
    return running_;
  }
  uint32_t elapsed(uint32_t nowMs) const { return nowMs - startedAt_; }

 private:
  uint32_t startedAt_ = 0;
  uint32_t lengthMs_ = 0;
  bool running_ = false;
};

// ---- The event packet ----------------------------------------------------------

struct EventPacket {
  uint8_t bytes[kEventSize];

  uint8_t version() const { return bytes[0]; }
  uint8_t state() const { return bytes[1]; }
  uint8_t changed() const { return bytes[2]; }
  uint8_t sequence() const { return bytes[3]; }
  uint32_t timeMs() const {
    return uint32_t(bytes[4]) | uint32_t(bytes[5]) << 8 | uint32_t(bytes[6]) << 16 | uint32_t(bytes[7]) << 24;
  }
};
static_assert(sizeof(EventPacket) == kEventSize, "an event packet is exactly the 8 bytes that go on the air");

// Written out byte by byte, so the layout does not depend on the processor
// or on how the compiler packs a struct.
inline EventPacket encodeEvent(uint8_t state, uint8_t changed, uint8_t sequence, uint32_t timeMs) {
  EventPacket p;
  p.bytes[0] = kProtocolVersion;
  p.bytes[1] = state;
  p.bytes[2] = changed;
  p.bytes[3] = sequence;
  p.bytes[4] = uint8_t(timeMs);        // least significant byte first
  p.bytes[5] = uint8_t(timeMs >> 8);
  p.bytes[6] = uint8_t(timeMs >> 16);
  p.bytes[7] = uint8_t(timeMs >> 24);
  return p;
}

// ---- One switch ----------------------------------------------------------------

// A change is reported the moment the input first moves. Waiting to see that
// it stays put would place that wait between the trigger and the shot.
// The input is then not looked at for the debounce time, which is what
// swallows the bounce. When that time is up, the input is compared with what
// was reported, and any difference is reported at once. That one comparison
// covers both cases: the next real change, and the correction when the first
// change did not stick (a glitch, or a trigger let go inside the window).
class Input {
 public:
  void reset(bool active) {
    reported_ = active;
    quiet_.stop();
  }
  bool reported() const { return reported_; }

  // True if this call changed the reported state.
  bool update(bool raw, uint32_t nowMs, uint32_t debounceMs) {
    if (quiet_.running(nowMs)) return false;
    if (raw == reported_) return false;
    reported_ = raw;
    quiet_.start(nowMs, debounceMs);
    return true;
  }

 private:
  bool reported_ = false;
  Countdown quiet_;
};

// ---- The whole gun ---------------------------------------------------------------

// What a command packet turned out to be. Only used for logging.
enum class Command : uint8_t { Ignored, Pulse, SetDebounce, Identify };

// The LED has three levels because it does two jobs. As a status light it is
// dim; as feedback (a pulse, identify, the sensor test) it is at full
// brightness. If "connected" were simply "on", a pulse from the app could
// never be seen, because commands only arrive while connected.
enum class Led : uint8_t { Off, Dim, Full };

class GunCore {
 public:
  explicit GunCore(uint32_t debounceMs = kDebounceDefaultMs)
      : debounceMs_(clampDebounce(debounceMs)), latest_(encodeEvent(0, 0, 0, 0)) {}

  // Call once at power-on with the inputs as they are. The state starts from
  // the truth without an event: nobody is listening yet, and a trigger that
  // is already held at power-on is not a shot.
  void begin(bool trigger, bool reload, uint32_t nowMs) {
    trigger_.reset(trigger);
    reload_.reset(reload);
    sequence_ = 0;
    makePacket(0, nowMs);  // so that a read before any event has something true to return
    refreshOutputs(nowMs);
  }

  // Call often (every millisecond or so) with the inputs as they are: true
  // means the magnet is at the sensor. Returns the packet to send now, or
  // nullptr when there is nothing to say. If both inputs change in the same
  // call, one packet carries both bits.
  //
  // The pointer is to the core's own copy of the latest packet, which the
  // next packet overwrites. Send it or copy it before calling again.
  const EventPacket* update(bool rawTrigger, bool rawReload, uint32_t nowMs) {
    uint8_t changed = 0;
    if (trigger_.update(rawTrigger, nowMs, debounceMs_)) changed |= kTriggerBit;
    if (reload_.update(rawReload, nowMs, debounceMs_)) changed |= kReloadBit;
    refreshOutputs(nowMs);
    return changed ? &makePacket(changed, nowMs) : nullptr;
  }

  // A packet that says where things stand without claiming anything changed.
  // Sent when a phone subscribes. It takes the next sequence number like any
  // other packet, and its time is the moment it was made.
  const EventPacket& stateReport(uint32_t nowMs) { return makePacket(0, nowMs); }

  // The last packet made. This is what a read of the characteristic returns.
  const EventPacket& latestPacket() const { return latest_; }

  // A write to the command characteristic. Anything shorter than two bytes
  // and any unknown command is ignored. Bytes after the second are ignored
  // too, which leaves room to extend a command later.
  Command handleCommand(const uint8_t* data, size_t length, uint32_t nowMs) {
    if (data == nullptr || length < kCommandSize) return Command::Ignored;
    Command what = Command::Ignored;
    switch (data[0]) {
      case kCmdPulse:
        // A new pulse replaces the one that is running. A length of zero
        // therefore ends it, which gives the app a way to cut a pulse short.
        pulse_.start(nowMs, data[1] * kPulseUnitMs);
        what = Command::Pulse;
        break;
      case kCmdSetDebounce:
        // Out-of-range values are pulled into range, not dropped, so the app
        // always ends up with a debounce time close to what it asked for.
        // A window that is already running keeps the length it started with.
        debounceMs_ = clampDebounce(data[1]);
        what = Command::SetDebounce;
        break;
      case kCmdIdentify:
        identify_.start(nowMs, kIdentifyMs);
        what = Command::Identify;
        break;
      default:
        break;
    }
    refreshOutputs(nowMs);
    return what;
  }

  // Whether a phone is connected. Only the status light depends on it:
  // packets are made either way, so the state and the latest packet stay true.
  void setConnected(bool connected) { connected_ = connected; }

  // The outputs as of the last update() or handleCommand().
  Led led() const { return led_; }
  bool rumble() const { return rumble_; }

  uint8_t state() const {
    return uint8_t((trigger_.reported() ? kTriggerBit : 0) | (reload_.reported() ? kReloadBit : 0));
  }
  uint32_t debounceMs() const { return debounceMs_; }

 private:
  const EventPacket& makePacket(uint8_t changed, uint32_t nowMs) {
    latest_ = encodeEvent(state(), changed, sequence_, nowMs);
    sequence_++;  // a uint8_t, so it wraps at 256 by itself
    return latest_;
  }

  void refreshOutputs(uint32_t nowMs) {
    bool pulsing = pulse_.running(nowMs);
    bool identifying = identify_.running(nowMs);

    rumble_ = pulsing;  // identify is a light only: it is for telling guns apart by eye

    if (identifying) {
      led_ = (identify_.elapsed(nowMs) / kIdentifyFlashMs) % 2 == 0 ? Led::Full : Led::Off;
    } else if (pulsing) {
      led_ = Led::Full;
    } else if (connected_) {
      led_ = Led::Dim;  // steady
    } else if (state() != 0) {
      led_ = Led::Full;  // sensor test: with no phone, the LED shows the magnets directly
    } else {
      led_ = nowMs % kWaitingPeriodMs < kWaitingLitMs ? Led::Dim : Led::Off;  // slow blink
    }
  }

  uint32_t debounceMs_;
  Input trigger_;
  Input reload_;
  uint8_t sequence_ = 1;  // the placeholder packet made by the constructor is number 0
  EventPacket latest_;

  bool connected_ = false;
  Countdown pulse_;
  Countdown identify_;
  Led led_ = Led::Off;
  bool rumble_ = false;
};

}  // namespace gun
