// Optional. Copy to config.h only to override something; the firmware builds without it.
// config.h is gitignored. The values shown are the defaults.
#pragma once

// Pins, as numbered on the ESP32-S3 Super Mini.
// #define PIN_TRIGGER 4   // output leg of the trigger's Hall switch. Low while the magnet is near.
// #define PIN_RELOAD  5   // output leg of the magazine's Hall switch. Low while the magazine is up.
// #define PIN_LED     6   // optional LED: pin -> resistor -> LED -> GND. Use -1 if there is none.
// #define PIN_RUMBLE  7   // optional rumble motor, through a transistor. Use -1 if there is none.

// How long an input is left alone after it changes, in ms (5 to 100).
// The app can change this until the gun is unplugged.
// #define DEBOUNCE_MS 25

// The advertised name is this, then the last two bytes of the board's
// Bluetooth address in hex, for example FortIRL-3FA2. At most 25 characters.
// The app finds guns by their service, not by this name.
// #define NAME_PREFIX "FortIRL-"

// How bright the LED is as a status light, 0 to 255. Feedback (a pulse,
// identify, the sensor test) is always full brightness, so it shows against
// the status light. 255 gives a plain on/off LED; a pulse while connected
// can then not be seen.
// #define LED_STATUS_BRIGHTNESS 40
