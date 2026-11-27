// Tests for include/gun_core.h. They run on a PC, with no board and no
// PlatformIO:  sh test/run_host_tests.sh
//
// Each test drives the core the way main.cpp does: raw input levels and a
// millisecond clock go in, packets and output levels come out.

#include <stdio.h>
#include <string.h>

#include "gun_core.h"

using namespace gun;

static int checksPassed = 0;
static int checksFailed = 0;

#define CHECK(condition)                                                    \
  do {                                                                      \
    if (condition) {                                                        \
      checksPassed++;                                                       \
    } else {                                                                \
      checksFailed++;                                                       \
      printf("    FAILED line %d: %s\n", __LINE__, #condition);             \
    }                                                                       \
  } while (0)

#define CHECK_EQ(actual, expected)                                          \
  do {                                                                      \
    unsigned long long a_ = (unsigned long long)(actual);                   \
    unsigned long long e_ = (unsigned long long)(expected);                 \
    if (a_ == e_) {                                                         \
      checksPassed++;                                                       \
    } else {                                                                \
      checksFailed++;                                                       \
      printf("    FAILED line %d: %s is %llu, expected %llu (%s)\n", __LINE__, #actual, a_, e_, #expected); \
    }                                                                       \
  } while (0)

// A gun that has been switched on at the given time with nothing pressed.
static GunCore idleGun(uint32_t nowMs = 0) {
  GunCore g;
  g.begin(false, false, nowMs);
  return g;
}

// ---- Debounce -------------------------------------------------------------------

static void firstEdgeIsSentAtOnce() {
  GunCore g = idleGun();
  CHECK(g.update(false, false, 999) == nullptr);

  const EventPacket* p = g.update(true, false, 1000);  // the very call that first sees the pull
  CHECK(p != nullptr);
  if (p == nullptr) return;
  CHECK_EQ(p->state(), kTriggerBit);
  CHECK_EQ(p->changed(), kTriggerBit);
  CHECK_EQ(p->timeMs(), 1000);

  CHECK(g.update(true, false, 1001) == nullptr);  // held: nothing more to say
  CHECK_EQ(g.state(), kTriggerBit);
}

static void bounceInsideTheWindowIsSwallowed() {
  GunCore g = idleGun();
  CHECK(g.update(true, false, 1000) != nullptr);

  // The contact chatters for 20 ms and ends up pulled.
  for (uint32_t t = 1001; t <= 1020; t++) CHECK(g.update(t % 2 == 0, false, t) == nullptr);
  for (uint32_t t = 1021; t <= 1200; t++) CHECK(g.update(true, false, t) == nullptr);
  CHECK_EQ(g.state(), kTriggerBit);
}

static void changeThatDoesNotStickIsCorrected() {
  GunCore g = idleGun();
  const EventPacket* first = g.update(true, false, 1000);  // a glitch: one sample says "pulled"
  CHECK(first != nullptr);
  if (first == nullptr) return;
  uint8_t firstSequence = first->sequence();

  // It is back to "released" a millisecond later and stays there. Nothing is
  // sent inside the window...
  for (uint32_t t = 1001; t < 1025; t++) CHECK(g.update(false, false, t) == nullptr);

  // ...and when the window ends, the gun sees that what it reported is no
  // longer true and says so.
  const EventPacket* fix = g.update(false, false, 1025);
  CHECK(fix != nullptr);
  if (fix == nullptr) return;
  CHECK_EQ(fix->state(), 0);
  CHECK_EQ(fix->changed(), kTriggerBit);
  CHECK_EQ(fix->sequence(), uint8_t(firstSequence + 1));
  CHECK_EQ(fix->timeMs(), 1025);

  // The correction is a change like any other, with its own quiet window.
  CHECK(g.update(true, false, 1030) == nullptr);
  CHECK(g.update(false, false, 1050) == nullptr);
}

static void windowIsExactlyTheDebounceTime() {
  GunCore g = idleGun();
  CHECK(g.update(true, false, 1000) != nullptr);
  CHECK(g.update(false, false, 1024) == nullptr);  // 24 ms after: still ignored
  CHECK(g.update(false, false, 1025) != nullptr);  // 25 ms after: looked at again
}

static void aRealChangeAfterTheWindowIsSentAtOnce() {
  GunCore g = idleGun();
  CHECK(g.update(true, false, 1000) != nullptr);
  CHECK(g.update(true, false, 1025) == nullptr);  // the pull stuck: no second packet
  const EventPacket* up = g.update(false, false, 1300);
  CHECK(up != nullptr);
  if (up == nullptr) return;
  CHECK_EQ(up->state(), 0);
  CHECK_EQ(up->changed(), kTriggerBit);
  CHECK_EQ(up->timeMs(), 1300);
}

static void triggerAndReloadAreIndependent() {
  GunCore g = idleGun();
  const EventPacket* p = g.update(true, false, 1000);
  CHECK(p != nullptr);

  // The trigger is inside its quiet window. That must not hold up the reload.
  p = g.update(true, true, 1003);
  CHECK(p != nullptr);
  if (p == nullptr) return;
  CHECK_EQ(p->state(), kTriggerBit | kReloadBit);
  CHECK_EQ(p->changed(), kReloadBit);
  CHECK_EQ(p->timeMs(), 1003);

  // Each has its own window: the trigger's ends at 1025, the reload's at 1028.
  p = g.update(false, false, 1025);
  CHECK(p != nullptr);
  if (p == nullptr) return;
  CHECK_EQ(p->state(), kReloadBit);
  CHECK_EQ(p->changed(), kTriggerBit);
  CHECK(g.update(false, false, 1027) == nullptr);
  p = g.update(false, false, 1028);
  CHECK(p != nullptr);
  if (p == nullptr) return;
  CHECK_EQ(p->state(), 0);
  CHECK_EQ(p->changed(), kReloadBit);
}

static void bothChangingTogetherShareOnePacket() {
  GunCore g = idleGun();
  const EventPacket* p = g.update(true, true, 500);
  CHECK(p != nullptr);
  if (p == nullptr) return;
  CHECK_EQ(p->state(), kTriggerBit | kReloadBit);
  CHECK_EQ(p->changed(), kTriggerBit | kReloadBit);
  CHECK(g.update(true, true, 501) == nullptr);
}

static void reloadRisingBit() {
  GunCore g = idleGun();

  const EventPacket* up = g.update(false, true, 2000);  // magazine slapped up
  CHECK(up != nullptr);
  if (up == nullptr) return;
  CHECK_EQ(up->state() & kReloadBit, kReloadBit);  // bit 1 is now set...
  CHECK_EQ(up->changed(), kReloadBit);             // ...and it is the bit that changed: one reload
  CHECK_EQ(up->state() & kTriggerBit, 0);

  // The fall is reported too, so the state stays true. The app ignores it.
  const EventPacket* down = g.update(false, false, 2200);
  CHECK(down != nullptr);
  if (down == nullptr) return;
  CHECK_EQ(down->state(), 0);
  CHECK_EQ(down->changed(), kReloadBit);
}

// ---- Packets ----------------------------------------------------------------------

static void sequenceCountsUpAndWrapsAt256() {
  GunCore g = idleGun();
  CHECK_EQ(g.latestPacket().sequence(), 0);  // the report made at power-on

  // 600 more packets: the numbers run 1, 2, ... 255, 0, 1, ... twice round.
  uint32_t t = 1000;
  bool pulled = false;
  int wraps = 0;
  for (int i = 1; i <= 600; i++) {
    pulled = !pulled;
    t += 30;  // longer than the debounce time, so every change is sent
    const EventPacket* p = g.update(pulled, false, t);
    CHECK(p != nullptr);
    if (p == nullptr) return;
    CHECK_EQ(p->sequence(), i % 256);
    if (i % 256 == 0) {
      CHECK_EQ(p->sequence(), 0);  // the packet after number 255
      wraps++;
    }
  }
  CHECK_EQ(wraps, 2);

  // A state report takes the next number like any other packet.
  CHECK_EQ(g.stateReport(t).sequence(), 601 % 256);
}

static void stateReportOnSubscribe() {
  GunCore g = idleGun();
  const EventPacket* pull = g.update(true, false, 1000);
  CHECK(pull != nullptr);
  if (pull == nullptr) return;
  uint8_t pullSequence = pull->sequence();

  // A phone subscribes while the trigger is held.
  const EventPacket& report = g.stateReport(1500);
  CHECK_EQ(report.version(), kProtocolVersion);
  CHECK_EQ(report.state(), kTriggerBit);
  CHECK_EQ(report.changed(), 0);  // a plain state report: nothing changed to cause it
  CHECK_EQ(report.sequence(), uint8_t(pullSequence + 1));
  CHECK_EQ(report.timeMs(), 1500);

  // Asking again gives another packet with the next number.
  CHECK_EQ(g.stateReport(1600).sequence(), uint8_t(pullSequence + 2));

  // A report does not disturb the debounce: the release is still sent.
  const EventPacket* release = g.update(false, false, 1700);
  CHECK(release != nullptr);
  if (release == nullptr) return;
  CHECK_EQ(release->changed(), kTriggerBit);
  CHECK_EQ(release->sequence(), uint8_t(pullSequence + 3));
}

static void packetLayoutAndLittleEndianTime() {
  CHECK_EQ(sizeof(EventPacket), 8);
  CHECK_EQ(kEventSize, 8);

  EventPacket p = encodeEvent(0x03, 0x02, 0xAB, 0x12345678u);
  const uint8_t expected[8] = {0x01, 0x03, 0x02, 0xAB, 0x78, 0x56, 0x34, 0x12};
  CHECK(memcmp(p.bytes, expected, 8) == 0);
  CHECK_EQ(p.timeMs(), 0x12345678u);

  // The same through the core: a pull at 0x01020304 ms.
  GunCore g = idleGun();
  const EventPacket* pull = g.update(true, false, 0x01020304u);
  CHECK(pull != nullptr);
  if (pull == nullptr) return;
  CHECK_EQ(pull->bytes[0], 1);            // protocol version
  CHECK_EQ(pull->bytes[1], kTriggerBit);  // state now
  CHECK_EQ(pull->bytes[2], kTriggerBit);  // what changed
  CHECK_EQ(pull->bytes[3], 1);            // sequence: number 0 was the power-on report
  CHECK_EQ(pull->bytes[4], 0x04);         // time, least significant byte first
  CHECK_EQ(pull->bytes[5], 0x03);
  CHECK_EQ(pull->bytes[6], 0x02);
  CHECK_EQ(pull->bytes[7], 0x01);
}

static void readReturnsTheLatestPacket() {
  // Before begin(): still a well-formed packet.
  GunCore fresh;
  CHECK_EQ(fresh.latestPacket().version(), kProtocolVersion);
  CHECK_EQ(fresh.latestPacket().changed(), 0);

  GunCore g = idleGun(40);
  CHECK_EQ(g.latestPacket().state(), 0);
  CHECK_EQ(g.latestPacket().changed(), 0);
  CHECK_EQ(g.latestPacket().timeMs(), 40);

  const EventPacket* pull = g.update(true, false, 1000);
  CHECK(pull != nullptr);
  if (pull == nullptr) return;
  const EventPacket sent = *pull;  // a copy: what went to the phone
  CHECK_EQ(sent.changed(), kTriggerBit);

  CHECK(g.update(true, false, 1100) == nullptr);  // nothing new: a read still returns what was sent
  CHECK(memcmp(g.latestPacket().bytes, sent.bytes, 8) == 0);

  g.stateReport(1200);
  CHECK_EQ(g.latestPacket().changed(), 0);
  CHECK_EQ(g.latestPacket().timeMs(), 1200);
}

static void beginStartsFromTheRealInputs() {
  // Switched on with the trigger already held: that is the state, not a shot.
  GunCore g;
  g.begin(true, false, 50);
  CHECK_EQ(g.state(), kTriggerBit);
  CHECK_EQ(g.latestPacket().state(), kTriggerBit);
  CHECK_EQ(g.latestPacket().changed(), 0);
  CHECK(g.update(true, false, 51) == nullptr);

  const EventPacket* release = g.update(false, false, 60);  // no window is running after begin()
  CHECK(release != nullptr);
  if (release == nullptr) return;
  CHECK_EQ(release->state(), 0);
  CHECK_EQ(release->changed(), kTriggerBit);
}

// ---- Commands -----------------------------------------------------------------------

static void pulseCommand() {
  GunCore g = idleGun();
  g.setConnected(true);
  g.update(false, false, 1000);
  CHECK(!g.rumble());
  CHECK(g.led() == Led::Dim);

  const uint8_t pulse[2] = {kCmdPulse, 5};  // 5 x 10 ms
  CHECK(g.handleCommand(pulse, 2, 1000) == Command::Pulse);
  CHECK(g.rumble());  // on at once, without waiting for the next update()
  CHECK(g.led() == Led::Full);

  g.update(false, false, 1049);
  CHECK(g.rumble());
  CHECK(g.led() == Led::Full);
  g.update(false, false, 1050);
  CHECK(!g.rumble());
  CHECK(g.led() == Led::Dim);

  // The longest pulse is 255 x 10 ms.
  const uint8_t longest[2] = {kCmdPulse, 255};
  g.handleCommand(longest, 2, 2000);
  g.update(false, false, 4549);
  CHECK(g.rumble());
  g.update(false, false, 4550);
  CHECK(!g.rumble());

  // A second pulse replaces the first, it does not add to it.
  const uint8_t shorter[2] = {kCmdPulse, 2};
  g.handleCommand(longest, 2, 5000);
  g.handleCommand(shorter, 2, 5100);
  g.update(false, false, 5119);
  CHECK(g.rumble());
  g.update(false, false, 5120);
  CHECK(!g.rumble());

  // A pulse of length zero ends the one that is running.
  const uint8_t none[2] = {kCmdPulse, 0};
  g.handleCommand(longest, 2, 6000);
  CHECK(g.rumble());
  CHECK(g.handleCommand(none, 2, 6010) == Command::Pulse);
  CHECK(!g.rumble());

  // A pulse makes no packet and does not touch the inputs.
  CHECK_EQ(g.state(), 0);
  CHECK_EQ(g.latestPacket().sequence(), 0);
}

static void setDebounceCommandIsClamped() {
  GunCore g = idleGun();
  CHECK_EQ(g.debounceMs(), 25);

  struct { uint8_t asked; uint32_t got; } cases[] = {
      {0, 5}, {1, 5}, {4, 5}, {5, 5}, {6, 6}, {25, 25}, {50, 50}, {99, 99}, {100, 100}, {101, 100}, {255, 100},
  };
  for (const auto& c : cases) {
    const uint8_t command[2] = {kCmdSetDebounce, c.asked};
    CHECK(g.handleCommand(command, 2, 100) == Command::SetDebounce);
    CHECK_EQ(g.debounceMs(), c.got);
  }

  // The start-up value goes through the same limits.
  CHECK_EQ(GunCore(0).debounceMs(), 5);
  CHECK_EQ(GunCore(12).debounceMs(), 12);
  CHECK_EQ(GunCore(5000).debounceMs(), 100);

  // And the new time is really the one used.
  const uint8_t five[2] = {kCmdSetDebounce, 5};
  g.handleCommand(five, 2, 900);
  CHECK(g.update(true, false, 1000) != nullptr);
  CHECK(g.update(false, false, 1004) == nullptr);
  CHECK(g.update(false, false, 1005) != nullptr);

  const uint8_t hundred[2] = {kCmdSetDebounce, 100};
  g.handleCommand(hundred, 2, 1900);
  CHECK(g.update(true, false, 2000) != nullptr);
  CHECK(g.update(false, false, 2099) == nullptr);
  CHECK(g.update(false, false, 2100) != nullptr);
}

static void identifyCommand() {
  GunCore g = idleGun();
  g.setConnected(true);
  g.update(false, false, 1000);

  const uint8_t identify[2] = {kCmdIdentify, 0x77};  // the second byte means nothing
  CHECK(g.handleCommand(identify, 2, 1000) == Command::Identify);
  CHECK(!g.rumble());  // identify is the LED only

  // 100 ms on, 100 ms off, for two seconds.
  int flashes = 0, wrong = 0, rumbled = 0;
  Led before = Led::Off;
  for (uint32_t t = 1000; t < 3000; t++) {
    g.update(false, false, t);
    Led expected = ((t - 1000) / 100) % 2 == 0 ? Led::Full : Led::Off;
    if (g.led() != expected) wrong++;
    if (g.led() == Led::Full && before != Led::Full) flashes++;
    if (g.rumble()) rumbled++;
    before = g.led();
  }
  CHECK_EQ(wrong, 0);
  CHECK_EQ(flashes, 10);
  CHECK_EQ(rumbled, 0);

  g.update(false, false, 3000);  // two seconds are up: back to the status light
  CHECK(g.led() == Led::Dim);

  // Identify wins over a pulse on the LED; the pulse still drives the motor.
  const uint8_t pulse[2] = {kCmdPulse, 100};
  g.handleCommand(identify, 2, 5000);
  g.handleCommand(pulse, 2, 5000);
  g.update(false, false, 5150);  // in an "off" part of the blink
  CHECK(g.led() == Led::Off);
  CHECK(g.rumble());
}

static void unknownCommandsAreIgnored() {
  GunCore g = idleGun();
  g.setConnected(true);
  g.update(false, false, 1000);
  const EventPacket before = g.latestPacket();

  for (int code = 0; code < 256; code++) {
    if (code == kCmdPulse || code == kCmdSetDebounce || code == kCmdIdentify) continue;
    const uint8_t command[2] = {uint8_t(code), 200};
    CHECK(g.handleCommand(command, 2, 1000) == Command::Ignored);
  }
  g.update(false, false, 1001);
  CHECK(!g.rumble());
  CHECK(g.led() == Led::Dim);
  CHECK_EQ(g.debounceMs(), 25);
  CHECK(memcmp(before.bytes, g.latestPacket().bytes, 8) == 0);
}

static void shortPacketsAreIgnored() {
  GunCore g = idleGun();
  g.setConnected(true);
  g.update(false, false, 1000);

  const uint8_t pulse[2] = {kCmdPulse, 50};
  const uint8_t debounce[2] = {kCmdSetDebounce, 50};
  const uint8_t identify[2] = {kCmdIdentify, 0};
  CHECK(g.handleCommand(pulse, 1, 1000) == Command::Ignored);
  CHECK(g.handleCommand(debounce, 1, 1000) == Command::Ignored);
  CHECK(g.handleCommand(identify, 1, 1000) == Command::Ignored);  // even though its second byte means nothing
  CHECK(g.handleCommand(pulse, 0, 1000) == Command::Ignored);
  CHECK(g.handleCommand(nullptr, 0, 1000) == Command::Ignored);
  CHECK(g.handleCommand(nullptr, 2, 1000) == Command::Ignored);

  g.update(false, false, 1001);
  CHECK(!g.rumble());
  CHECK(g.led() == Led::Dim);
  CHECK_EQ(g.debounceMs(), 25);
}

static void extraBytesAfterTheSecondAreIgnored() {
  GunCore g = idleGun();
  const uint8_t command[5] = {kCmdSetDebounce, 40, 0xFF, 0xFF, 0xFF};
  CHECK(g.handleCommand(command, 5, 1000) == Command::SetDebounce);
  CHECK_EQ(g.debounceMs(), 40);
}

// ---- The clock wrapping (every 49.7 days) ----------------------------------------------

static void debounceWindowAcrossTheClockWrap() {
  GunCore g;
  g.begin(false, false, 0xFFFFFF00u);

  const EventPacket* pull = g.update(true, false, 0xFFFFFFF0u);  // 16 ms before the wrap
  CHECK(pull != nullptr);
  if (pull == nullptr) return;
  CHECK_EQ(pull->timeMs(), 0xFFFFFFF0u);
  CHECK_EQ(pull->bytes[4], 0xF0);
  CHECK_EQ(pull->bytes[7], 0xFF);
  uint8_t pullSequence = pull->sequence();

  CHECK(g.update(false, false, 0xFFFFFFFFu) == nullptr);  // 15 ms in: ignored
  CHECK(g.update(false, false, 0x00000000u) == nullptr);  // 16 ms in, clock now at zero
  CHECK(g.update(false, false, 0x00000008u) == nullptr);  // 24 ms in

  const EventPacket* fix = g.update(false, false, 0x00000009u);  // 25 ms in: the window is over
  CHECK(fix != nullptr);
  if (fix == nullptr) return;
  CHECK_EQ(fix->state(), 0);
  CHECK_EQ(fix->changed(), kTriggerBit);
  CHECK_EQ(fix->timeMs(), 9);
  CHECK_EQ(fix->sequence(), uint8_t(pullSequence + 1));
}

static void heldAcrossTheClockWrap() {
  GunCore g;
  g.begin(false, false, 0xFFFFFF00u);
  CHECK(g.update(true, false, 0xFFFFFFF0u) != nullptr);
  for (uint32_t i = 1; i <= 200; i++) CHECK(g.update(true, false, 0xFFFFFFF0u + i) == nullptr);  // runs through zero
  const EventPacket* release = g.update(false, false, 0xFFFFFFF0u + 201);
  CHECK(release != nullptr);
  if (release == nullptr) return;
  CHECK_EQ(release->timeMs(), 185);
}

static void untouchedForAWholeTurnOfTheClock() {
  // The trigger is pulled at 10 ms and held. 49.7 days later the clock reads
  // 20 ms again. A release at that moment is only "10 ms after the pull" if
  // you compare the two numbers. It must still be sent at once.
  GunCore g = idleGun();
  CHECK(g.update(true, false, 10) != nullptr);
  CHECK(g.update(true, false, 40) == nullptr);  // the window is seen to end, as it would be within a millisecond

  const EventPacket* release = g.update(false, false, 20);
  CHECK(release != nullptr);
  if (release == nullptr) return;
  CHECK_EQ(release->state(), 0);
  CHECK_EQ(release->changed(), kTriggerBit);
  CHECK_EQ(release->timeMs(), 20);
}

static void pulseAndIdentifyAcrossTheClockWrap() {
  GunCore g;
  g.begin(false, false, 0xFFFFFF00u);
  g.setConnected(true);

  const uint8_t pulse[2] = {kCmdPulse, 10};  // 100 ms, starting 50 ms before the wrap
  g.handleCommand(pulse, 2, 0xFFFFFFCEu);
  g.update(false, false, 0xFFFFFFFFu);
  CHECK(g.rumble());
  g.update(false, false, 0x00000000u);
  CHECK(g.rumble());
  g.update(false, false, 0x00000031u);  // 99 ms in
  CHECK(g.rumble());
  g.update(false, false, 0x00000032u);  // 100 ms in
  CHECK(!g.rumble());

  // Long after, with the clock back near where the pulse started, it stays off.
  g.update(false, false, 0xFFFFFFD0u);
  CHECK(!g.rumble());

  const uint8_t identify[2] = {kCmdIdentify, 0};
  g.handleCommand(identify, 2, 0xFFFFFC18u);  // 1000 ms before the wrap
  g.update(false, false, 0xFFFFFFFFu);        // 999 ms in: tenth 100 ms slot, which is an "off" slot
  CHECK(g.led() == Led::Off);
  g.update(false, false, 0x00000000u);        // 1000 ms in: an "on" slot
  CHECK(g.led() == Led::Full);
  g.update(false, false, 0x000003E7u);        // 1999 ms in
  CHECK(g.led() == Led::Off);
  g.update(false, false, 0x000003E8u);        // 2000 ms in: done
  CHECK(g.led() == Led::Dim);
}

// ---- The status light --------------------------------------------------------------------

static void statusLightWhileWaitingForAPhone() {
  GunCore g = idleGun();

  // Lit (dim) for 512 ms in every 2048, and never at full brightness.
  int lit = 0, wrong = 0, rumbled = 0;
  for (uint32_t t = 0; t < 2 * kWaitingPeriodMs; t++) {
    g.update(false, false, t);
    Led expected = t % kWaitingPeriodMs < kWaitingLitMs ? Led::Dim : Led::Off;
    if (g.led() != expected) wrong++;
    if (g.led() == Led::Dim) lit++;
    if (g.rumble()) rumbled++;
  }
  CHECK_EQ(wrong, 0);
  CHECK_EQ(lit, 2 * kWaitingLitMs);
  CHECK_EQ(rumbled, 0);

  // The pattern has no hiccup where the clock wraps.
  g.update(false, false, 0xFFFFFFFFu);
  CHECK(g.led() == Led::Off);  // the end of a period
  g.update(false, false, 0x00000000u);
  CHECK(g.led() == Led::Dim);  // the start of the next
  CHECK_EQ(0x100000000ull % kWaitingPeriodMs, 0);
}

static void sensorTestLightsTheLedWithoutAPhone() {
  GunCore g = idleGun();

  g.update(false, false, 1000);  // a dark part of the slow blink
  CHECK(g.led() == Led::Off);

  g.update(true, false, 1001);  // trigger magnet at its sensor
  CHECK(g.led() == Led::Full);
  g.update(true, false, 1500);
  CHECK(g.led() == Led::Full);
  g.update(false, false, 1600);
  CHECK(g.led() == Led::Off);

  g.update(false, true, 1700);  // the magazine's sensor does the same
  CHECK(g.led() == Led::Full);
  g.update(false, false, 1800);
  CHECK(g.led() == Led::Off);

  // It also shows over the lit part of the blink, because it is brighter.
  g.update(false, false, 2100);
  CHECK(g.led() == Led::Dim);
  g.update(true, false, 2101);
  CHECK(g.led() == Led::Full);
}

static void statusLightWhileConnected() {
  GunCore g = idleGun();
  g.setConnected(true);

  // Steady, whatever the clock says.
  int notDim = 0;
  for (uint32_t t = 0; t < 2 * kWaitingPeriodMs; t++) {
    g.update(false, false, t);
    if (g.led() != Led::Dim) notDim++;
  }
  CHECK_EQ(notDim, 0);

  // No sensor test while a phone is connected: the phone shows the shots.
  CHECK(g.update(true, false, 5000) != nullptr);
  CHECK(g.led() == Led::Dim);
  CHECK(g.update(false, false, 5100) != nullptr);

  // Back to the slow blink when the phone goes away.
  g.setConnected(false);
  g.update(false, false, 3 * kWaitingPeriodMs + 100);  // 100 ms into a period: lit
  CHECK(g.led() == Led::Dim);
  g.update(false, false, 3 * kWaitingPeriodMs + 600);  // 600 ms into it: dark
  CHECK(g.led() == Led::Off);
}

static void packetsAreMadeWithNoPhoneConnected() {
  // The state and the latest packet stay true while nobody is listening, so
  // the report sent on subscribe, and a read, are right from the first moment.
  GunCore g = idleGun();
  CHECK(g.update(true, false, 1000) != nullptr);
  CHECK_EQ(g.latestPacket().state(), kTriggerBit);
  g.setConnected(true);
  CHECK_EQ(g.stateReport(1200).state(), kTriggerBit);
}

// ---- Names and numbers that the app also has to know ---------------------------------------

static void advertisedName() {
  char name[kNameSize];
  CHECK(formatName(name, sizeof name, "FortIRL-", 0x3F, 0xA2));
  CHECK(strcmp(name, "FortIRL-3FA2") == 0);

  CHECK(formatName(name, sizeof name, "FortIRL-", 0x00, 0x0B));  // leading zeros kept, letters upper-case
  CHECK(strcmp(name, "FortIRL-000B") == 0);

  CHECK(formatName(name, sizeof name, "FortIRL-", 0xFF, 0xFF));
  CHECK(strcmp(name, "FortIRL-FFFF") == 0);

  char exact[13];
  CHECK(formatName(exact, sizeof exact, "FortIRL-", 0xAB, 0xCD));
  CHECK(strcmp(exact, "FortIRL-ABCD") == 0);

  char tooSmall[12] = "untouched";
  CHECK(!formatName(tooSmall, sizeof tooSmall, "FortIRL-", 0xAB, 0xCD));
  CHECK(tooSmall[0] == '\0');
  CHECK(!formatName(nullptr, 0, "FortIRL-", 0, 0));

  // The longest name that can be advertised fits the buffer main.cpp uses; one more letter does not.
  CHECK_EQ(kNameMaxLength, 29);
  char longest[kNameSize];
  CHECK(formatName(longest, sizeof longest, "A-prefix-of-25-characters", 0x12, 0x34));
  CHECK_EQ(strlen(longest), 29);
  CHECK(!formatName(longest, sizeof longest, "A-prefix-of-26-characters-", 0x12, 0x34));
}

static void contractConstants() {
  // Copied by hand from docs/protocols.md, section 1.
  CHECK(strcmp(kServiceUuid, "7e1a0001-5c0f-4b6e-9a3d-f0271b1c0de0") == 0);
  CHECK(strcmp(kEventsUuid, "7e1a0002-5c0f-4b6e-9a3d-f0271b1c0de0") == 0);
  CHECK(strcmp(kCommandUuid, "7e1a0003-5c0f-4b6e-9a3d-f0271b1c0de0") == 0);
  CHECK_EQ(kProtocolVersion, 1);
  CHECK_EQ(kTriggerBit, 1 << 0);
  CHECK_EQ(kReloadBit, 1 << 1);
  CHECK_EQ(kCmdPulse, 0x01);
  CHECK_EQ(kCmdSetDebounce, 0x02);
  CHECK_EQ(kCmdIdentify, 0x03);
  CHECK_EQ(kCommandSize, 2);
  CHECK_EQ(kDebounceDefaultMs, 25);
  CHECK_EQ(kDebounceMinMs, 5);
  CHECK_EQ(kDebounceMaxMs, 100);
  CHECK_EQ(kPulseUnitMs, 10);
  CHECK_EQ(kIdentifyMs, 2000);
}

// ---- Runner ------------------------------------------------------------------------------------

struct Test {
  const char* name;
  void (*run)();
};

static const Test tests[] = {
    {"first edge is sent at once", firstEdgeIsSentAtOnce},
    {"bounce inside the window is swallowed", bounceInsideTheWindowIsSwallowed},
    {"a change that does not stick is corrected after the window", changeThatDoesNotStickIsCorrected},
    {"the window is exactly the debounce time", windowIsExactlyTheDebounceTime},
    {"a real change after the window is sent at once", aRealChangeAfterTheWindowIsSentAtOnce},
    {"trigger and reload are independent", triggerAndReloadAreIndependent},
    {"both changing together share one packet", bothChangingTogetherShareOnePacket},
    {"reload rising bit", reloadRisingBit},
    {"sequence counts up and wraps at 256", sequenceCountsUpAndWrapsAt256},
    {"state report on subscribe has changed = 0", stateReportOnSubscribe},
    {"packet byte layout and little-endian time", packetLayoutAndLittleEndianTime},
    {"read returns the latest packet", readReturnsTheLatestPacket},
    {"begin starts from the real inputs, without an event", beginStartsFromTheRealInputs},
    {"command: pulse", pulseCommand},
    {"command: set debounce, clamped to 5..100 ms", setDebounceCommandIsClamped},
    {"command: identify", identifyCommand},
    {"command: unknown ones are ignored", unknownCommandsAreIgnored},
    {"command: short packets are ignored", shortPacketsAreIgnored},
    {"command: bytes after the second are ignored", extraBytesAfterTheSecondAreIgnored},
    {"clock wrap: debounce window across it", debounceWindowAcrossTheClockWrap},
    {"clock wrap: trigger held across it", heldAcrossTheClockWrap},
    {"clock wrap: untouched for a whole turn of the clock", untouchedForAWholeTurnOfTheClock},
    {"clock wrap: pulse and identify across it", pulseAndIdentifyAcrossTheClockWrap},
    {"status light: slow blink while waiting for a phone", statusLightWhileWaitingForAPhone},
    {"status light: sensor test without a phone", sensorTestLightsTheLedWithoutAPhone},
    {"status light: steady while connected", statusLightWhileConnected},
    {"packets are made with no phone connected", packetsAreMadeWithNoPhoneConnected},
    {"advertised name", advertisedName},
    {"contract constants match docs/protocols.md", contractConstants},
};

int main() {
  int testsFailed = 0;
  int testCount = 0;
  for (const Test& test : tests) {
    int failedBefore = checksFailed;
    test.run();
    bool ok = checksFailed == failedBefore;
    printf("%s  %s\n", ok ? "ok  " : "FAIL", test.name);
    if (!ok) testsFailed++;
    testCount++;
  }
  printf("\n%d tests: %d passed, %d failed (%d checks passed, %d failed)\n", testCount, testCount - testsFailed,
         testsFailed, checksPassed, checksFailed);
  return testsFailed == 0 ? 0 : 1;
}
